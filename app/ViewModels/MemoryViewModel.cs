using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using CommunityToolkit.Mvvm.ComponentModel;
using Engram.App.Controls;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record MemoryRow(
    string Id,
    string Type,
    string Status,
    string TypeLabel,
    IBrush TypeBrush,
    IBrush StatusBrush,
    string Title,
    string Host,
    string UpdatedText)
{
    // 标题里带换行（用户消息里的表情占位行就是这样）会把网格行撑成两行：
    // TextWrapping=NoWrap 不会吃掉显式 \n，只在显示层折叠，数据本身不动。
    public string TitleText => Display.OneLine(Title);

    // 状态列说中文、ToolTip 留原始枚举（DESIGN §7 双标口径）。
    public string StatusLabel => Display.StatusLabel(Status);

    public override string ToString() => $"{TypeLabel} · {Title}";
}

public sealed record EvidenceItem(
    string Id,
    string EpisodeId,
    string Quote,
    string ShortSrc,
    string RefText);

public sealed record EdgeItem(
    string Relation,
    string OtherId,
    string OtherShort,
    string DirectionLabel);

public sealed record BodyField(string Label, string Value);

public partial class MemoryViewModel : EngramViewModel, IPage
{
    private readonly INavigator? _navigator;
    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;
    private int _loadSeq;
    private int _detailSeq;
    private CancellationTokenSource? _detailCts;
    private bool _facetsLoaded;
    private bool _suppressSearch;
    private bool _debugEvidenceOpened;
    private bool _loadingMore;
    private string? _pendingFocusId;
    private CancellationTokenSource? _searchCts;

    public MemoryViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _navigator = navigator;
        _statusSink = statusSink;
        EpisodeReader = new EpisodeReaderViewModel();
        EpisodeReader.Closed += () => IsEpisodeOpen = false;
        Types.Add(new FilterOption("", "全部类型"));
        Statuses.Add("全部状态");
        Hosts.Add("全部宿主");
        TypeFilter = Types[0];
    }

    public ObservableCollection<FilterOption> Types { get; } = [];
    public ObservableCollection<string> Statuses { get; } = [];
    public ObservableCollection<string> Hosts { get; } = [];
    public ObservableCollection<MemoryRow> Nodes { get; } = [];
    public ObservableCollection<EvidenceItem> Evidence { get; } = [];
    public ObservableCollection<EdgeItem> EdgesOut { get; } = [];
    public ObservableCollection<EdgeItem> EdgesIn { get; } = [];
    public ObservableCollection<TraceMapNode> TraceNodes { get; } = [];
    public ObservableCollection<TraceMapEdge> TraceEdges { get; } = [];
    public ObservableCollection<BodyField> BodyFields { get; } = [];
    public EpisodeReaderViewModel EpisodeReader { get; }

    [ObservableProperty] private string _query = "";
    [ObservableProperty] private FilterOption? _typeFilter;
    [ObservableProperty] private string _statusFilter = "全部状态";
    [ObservableProperty] private string _hostFilter = "全部宿主";
    [ObservableProperty] private bool _activeOnly;
    [ObservableProperty] private MemoryRow? _selected;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string _countText = "";
    [ObservableProperty] private string _listError = "";
    [ObservableProperty] private bool _hasListError;
    [ObservableProperty] private bool _hasNodes;
    [ObservableProperty] private bool _hasMore;
    [ObservableProperty] private string _loadMoreText = "加载更多";
    [ObservableProperty] private bool _detailOutsideList;
    [ObservableProperty] private bool _hasDetail;
    [ObservableProperty] private bool _isDetailLoading;
    [ObservableProperty] private string _detailError = "";
    [ObservableProperty] private bool _hasDetailError;
    [ObservableProperty] private string _detailTitle = "";
    [ObservableProperty] private string _detailId = "";
    [ObservableProperty] private string _detailTypeLabel = "";
    [ObservableProperty] private string _detailStatus = "";

    // 状态说中文、原始枚举进 ToolTip；DetailStatus 保留原值，主题切换要靠它重算色点。
    public string DetailStatusLabel => Display.StatusLabel(DetailStatus);

    partial void OnDetailStatusChanged(string value) =>
        OnPropertyChanged(nameof(DetailStatusLabel));

    [ObservableProperty] private IBrush _detailTypeBrush = Display.TypeBrush(null);
    [ObservableProperty] private IBrush _detailStatusBrush = Display.StatusBrush(null);

    /// <summary>Raw type of the open node; the tick brush is rebuilt per theme.</summary>
    private string _detailType = "";
    [ObservableProperty] private string _detailHost = "—";
    [ObservableProperty] private string _detailProject = "—";
    [ObservableProperty] private string _detailScope = "—";
    [ObservableProperty] private string _detailCreated = "—";
    [ObservableProperty] private string _detailUpdated = "—";
    [ObservableProperty] private string _detailHash = "";
    [ObservableProperty] private string _detailEvidenceCount = "0 条";
    [ObservableProperty] private string _bodyJson = "";
    [ObservableProperty] private bool _hasBody;
    [ObservableProperty] private bool _hasEvidence;
    [ObservableProperty] private bool _hasEdges;
    [ObservableProperty] private string _traceSummary = "";
    [ObservableProperty] private bool _hasTraceMap;
    [ObservableProperty] private bool _isEpisodeOpen;

    public bool HasEpisodeReaderError => EpisodeReader.HasError;

    partial void OnStatusFilterChanged(string value) => QueueSearch();
    partial void OnHostFilterChanged(string value) => QueueSearch();
    partial void OnActiveOnlyChanged(bool value) => QueueSearch();
    partial void OnTypeFilterChanged(FilterOption? value) => QueueSearch();
    partial void OnQueryChanged(string value) => QueueSearch();
    partial void OnListErrorChanged(string value) => HasListError = !string.IsNullOrWhiteSpace(value);
    partial void OnDetailErrorChanged(string value) => HasDetailError = !string.IsNullOrWhiteSpace(value);

    partial void OnSelectedChanged(MemoryRow? value)
    {
        if (value is null)
        {
            // Clearing the selection must also invalidate an in-flight detail
            // load, or its response would repopulate the cleared inspector.
            ClearDetail();
            return;
        }
        DetailOutsideList = false;
        _ = LoadDetailAsync(value.Id);
    }

    public void Attach(CoreClient client)
    {
        _client = client;
        EpisodeReader.Attach(client);
    }

    public void SetStatus(string message) => _statusSink?.SetStatus(message);

    public async Task FocusAsync(string? id)
    {
        id ??= Environment.GetEnvironmentVariable("ENGRAM_FOCUS_NODE");
        _pendingFocusId = id;
        await RefreshAsync();
        if (id is not null && Nodes.All(row => row.Id != id))
        {
            // The deep-link target is outside the current filtered page. Do not
            // leave the first row highlighted while showing another node.
            Selected = null;
            DetailOutsideList = true;
            await LoadDetailAsync(id);
        }
    }

    [RelayCommand]
    public async Task RefreshAsync()
    {
        if (_client is null) return;
        await EnsureFacetsAsync();
        var seq = ++_loadSeq;
        IsLoading = true;
        ListError = "";
        try
        {
            var type = TypeFilter?.Value;
            var status = StatusFilter == "全部状态" ? null : StatusFilter;
            var host = HostFilter == "全部宿主" ? null : HostFilter;
            var page = await _client.GetNodesAsync(
                query: Query,
                type: type,
                status: status,
                host: host,
                activeOnly: ActiveOnly,
                limit: 200);
            if (seq != _loadSeq) return;

            var previous = Selected?.Id;
            Nodes.Clear();
            foreach (var node in page.Items)
            {
                Nodes.Add(new MemoryRow(
                    node.Id,
                    node.Type,
                    node.Status,
                    Display.TypeLabel(node.Type),
                    Display.TypeBrush(node.Type),
                    Display.StatusBrush(node.Status),
                    node.Title,
                    node.Host ?? "—",
                    Display.RelativeTime(node.UpdatedAt)));
            }
            HasNodes = Nodes.Count > 0;
            HasMore = page.HasMore;
            UpdateCountText(page);

            var targetId = _pendingFocusId;
            _pendingFocusId = null;
            var target = targetId is not null
                ? Nodes.FirstOrDefault(row => row.Id == targetId)
                : previous is not null
                    ? Nodes.FirstOrDefault(row => row.Id == previous)
                    : null;
            target ??= Nodes.FirstOrDefault();
            if (target is not null)
            {
                if (Selected?.Id == target.Id)
                {
                    await LoadDetailAsync(target.Id);
                }
                else
                {
                    Selected = target;
                }
            }
            else
            {
                Selected = null;
                ClearDetail();
            }
        }
        catch (Exception ex)
        {
            if (seq == _loadSeq) ListError = ex.Message;
        }
        finally
        {
            if (seq == _loadSeq) IsLoading = false;
        }
    }

    private void UpdateCountText(NodesPage page)
    {
        var suffix = string.IsNullOrWhiteSpace(Query) ? "" : " · 搜索";
        CountText = page.Total is int total
            ? $"{total:N0} 条{suffix}"
            : page.HasMore
                ? $"前 {Nodes.Count:N0} 条{suffix}"
                : $"{Nodes.Count:N0} 条{suffix}";
        LoadMoreText = $"加载更多（已显示 {Nodes.Count:N0} 条）";
    }

    [RelayCommand]
    private async Task LoadMoreAsync()
    {
        if (_client is null || !HasMore || _loadingMore) return;
        var seq = _loadSeq;
        var query = Query;
        var type = TypeFilter?.Value;
        var status = StatusFilter == "全部状态" ? null : StatusFilter;
        var host = HostFilter == "全部宿主" ? null : HostFilter;
        var activeOnly = ActiveOnly;
        var offset = Nodes.Count;
        _loadingMore = true;
        try
        {
            var page = await _client.GetNodesAsync(
                query: query,
                type: type,
                status: status,
                host: host,
                activeOnly: activeOnly,
                limit: 200,
                offset: offset);
            if (seq != _loadSeq
                || query != Query
                || type != TypeFilter?.Value
                || status != (StatusFilter == "全部状态" ? null : StatusFilter)
                || host != (HostFilter == "全部宿主" ? null : HostFilter)
                || activeOnly != ActiveOnly)
            {
                return;
            }

            foreach (var node in page.Items)
            {
                if (Nodes.Any(row => row.Id == node.Id)) continue;
                Nodes.Add(new MemoryRow(
                    node.Id,
                    node.Type,
                    node.Status,
                    Display.TypeLabel(node.Type),
                    Display.TypeBrush(node.Type),
                    Display.StatusBrush(node.Status),
                    node.Title,
                    node.Host ?? "—",
                    Display.RelativeTime(node.UpdatedAt)));
            }
            HasNodes = Nodes.Count > 0;
            HasMore = page.HasMore;
            UpdateCountText(page);
        }
        catch (Exception ex)
        {
            ListError = ex.Message;
        }
        finally
        {
            _loadingMore = false;
        }
    }

    private async Task EnsureFacetsAsync()
    {
        if (_facetsLoaded || _client is null) return;
        try
        {
            var facets = await _client.GetFacetsAsync();
            var currentType = TypeFilter?.Value ?? "";
            var currentStatus = StatusFilter;
            var currentHost = HostFilter;
            _suppressSearch = true;

            Types.Clear();
            Types.Add(new FilterOption("", "全部类型"));
            foreach (var type in facets.Types.OrderBy(value => value))
            {
                Types.Add(new FilterOption(type, Display.TypeLabel(type)));
            }
            TypeFilter = Types.FirstOrDefault(option => option.Value == currentType) ?? Types[0];

            Statuses.Clear();
            Statuses.Add("全部状态");
            foreach (var status in facets.Statuses.OrderBy(value => value)) Statuses.Add(status);
            StatusFilter = Statuses.Contains(currentStatus) ? currentStatus : "全部状态";

            Hosts.Clear();
            Hosts.Add("全部宿主");
            foreach (var host in facets.Hosts.OrderBy(value => value)) Hosts.Add(host);
            HostFilter = Hosts.Contains(currentHost) ? currentHost : "全部宿主";
            _suppressSearch = false;

            _facetsLoaded = true;
        }
        catch (Exception ex)
        {
            _suppressSearch = false;
            _statusSink?.SetStatus("筛选值加载失败：" + ex.Message);
        }
    }

    private async Task LoadDetailAsync(string id)
    {
        if (_client is null) return;
        // A j/k run can queue several details; only the latest selection may
        // paint the inspector, so cancel the previous request and guard the
        // response with both the generation and the request's own source.
        _detailCts?.Cancel();
        var cts = new CancellationTokenSource();
        _detailCts = cts;
        var seq = ++_detailSeq;
        IsDetailLoading = true;
        DetailError = "";
        if (!string.Equals(DetailId, id, StringComparison.Ordinal))
        {
            // Never leave the previous node's body under a new list selection.
            HasDetail = false;
        }
        DetailId = id;
        try
        {
            var detail = await _client.GetNodeAsync(id, cts.Token);
            if (!IsCurrentDetail(seq, cts)) return;
            ApplyDetail(detail);
        }
        catch (OperationCanceledException) when (cts.IsCancellationRequested)
        {
            // A newer selection owns the inspector now.
        }
        catch (Exception ex)
        {
            if (!IsCurrentDetail(seq, cts)) return;
            HasDetail = false;
            DetailError = ex.Message;
        }
        finally
        {
            if (seq == _detailSeq)
            {
                IsDetailLoading = false;
                if (ReferenceEquals(_detailCts, cts))
                {
                    _detailCts = null;
                    cts.Dispose();
                }
            }
        }
    }

    private bool IsCurrentDetail(int seq, CancellationTokenSource cts) =>
        seq == _detailSeq
        && ReferenceEquals(_detailCts, cts)
        && !cts.IsCancellationRequested;

    private void ApplyDetail(NodeDetail detail)
    {
        var node = detail.Node;
        HasDetail = true;
        DetailTitle = node.Title;
        DetailId = node.Id;
        DetailTypeLabel = Display.TypeLabel(node.Type);
        _detailType = node.Type ?? "";
        DetailTypeBrush = Display.TypeBrush(node.Type);
        DetailStatus = node.Status;
        DetailStatusBrush = Display.StatusBrush(node.Status);
        DetailHost = node.Host ?? "—";
        DetailProject = node.Project ?? "—";
        DetailScope = node.Scope ?? "—";
        DetailCreated = Display.RelativeTime(node.CreatedAt);
        DetailUpdated = Display.RelativeTime(node.UpdatedAt);
        DetailHash = string.IsNullOrWhiteSpace(node.ContentHash) ? "—" : node.ContentHash;
        DetailEvidenceCount = $"{detail.Evidence.Count} 条";

        Evidence.Clear();
        foreach (var item in detail.Evidence)
        {
            Evidence.Add(new EvidenceItem(
                item.Id,
                item.EpisodeId,
                item.Quote,
                Display.ShortId(item.EpisodeId, 16),
                $"{item.EpisodeId}  {item.Quote}"));
        }
        HasEvidence = Evidence.Count > 0;

        EdgesOut.Clear();
        foreach (var edge in detail.EdgesOut)
        {
            var other = edge.Dst ?? "—";
            EdgesOut.Add(new EdgeItem(edge.Relation ?? "—", other, Display.ShortId(other), "出边"));
        }
        EdgesIn.Clear();
        foreach (var edge in detail.EdgesIn)
        {
            var other = edge.Src ?? "—";
            EdgesIn.Add(new EdgeItem(edge.Relation ?? "—", other, Display.ShortId(other), "入边"));
        }
        HasEdges = EdgesOut.Count > 0 || EdgesIn.Count > 0;
        BuildTraceMap(node.Id, node.Title);

        BodyFields.Clear();
        if (node.Body is JsonElement body && body.ValueKind == JsonValueKind.Object)
        {
            foreach (var property in body.EnumerateObject())
            {
                BodyFields.Add(new BodyField(property.Name, FieldValue(property.Value)));
            }
            BodyJson = Display.PrettyJson(body);
            HasBody = true;
        }
        else
        {
            BodyJson = "";
            HasBody = false;
        }

        // Screenshot/debug hook: open the first evidence so the reader view can
        // be captured without fragile pixel clicking. Never active by default.
        if (!_debugEvidenceOpened &&
            Environment.GetEnvironmentVariable("ENGRAM_OPEN_FIRST_EVIDENCE") == "1" &&
            Evidence.Count > 0)
        {
            _debugEvidenceOpened = true;
            IsEpisodeOpen = true;
            _ = EpisodeReader.OpenAsync(Evidence[0].EpisodeId, Evidence[0].Quote);
        }
    }

    private static string FieldValue(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.String => value.GetString() ?? "—",
        JsonValueKind.Number => value.ToString(),
        JsonValueKind.True => "true",
        JsonValueKind.False => "false",
        JsonValueKind.Array => $"{value.GetArrayLength()} 项",
        JsonValueKind.Object => "对象",
        _ => "—",
    };

    private void ClearDetail()
    {
        _detailCts?.Cancel();
        _detailCts = null;
        _detailSeq++;
        IsDetailLoading = false;
        HasDetail = false;
        DetailTitle = "";
        DetailId = "";
        DetailHash = "";
        DetailError = "";
        DetailOutsideList = false;
        BodyFields.Clear();
        BodyJson = "";
        HasBody = false;
        Evidence.Clear();
        EdgesOut.Clear();
        EdgesIn.Clear();
        HasEvidence = false;
        HasEdges = false;
        TraceNodes.Clear();
        TraceEdges.Clear();
        HasTraceMap = false;
        TraceSummary = "";
    }

    private void QueueSearch()
    {
        if (_suppressSearch) return;
        _searchCts?.Cancel();
        var cts = new CancellationTokenSource();
        _searchCts = cts;
        _ = DebouncedSearchAsync(cts.Token);
    }

    private async Task DebouncedSearchAsync(CancellationToken token)
    {
        try
        {
            await Task.Delay(240, token);
        }
        catch (TaskCanceledException)
        {
            return;
        }
        if (token.IsCancellationRequested) return;
        await RefreshAsync();
    }

    private void BuildTraceMap(string id, string title)
    {
        TraceNodes.Clear();
        TraceEdges.Clear();

        var accent = Display.Token("Accent");
        var gold = Display.Token("Gold");
        var moss = Display.Token("Moss");

        TraceNodes.Add(new TraceMapNode(
            id,
            "",
            0.5,
            0.5,
            accent,
            TraceNodeKind.Center));

        var evidence = Evidence.Take(5).ToList();
        for (var i = 0; i < evidence.Count; i++)
        {
            var angle = -Math.PI / 2 + i * 2 * Math.PI / Math.Max(1, evidence.Count);
            var x = 0.5 + 0.30 * Math.Cos(angle);
            var y = 0.5 + 0.30 * Math.Sin(angle);
            TraceNodes.Add(new TraceMapNode(
                evidence[i].EpisodeId,
                $"证据 {i + 1}",
                x,
                y,
                gold,
                TraceNodeKind.Evidence));
            TraceEdges.Add(new TraceMapEdge(0.5, 0.5, x, y, gold, true));
        }

        var neighbours = EdgesOut.Concat(EdgesIn).Take(6).ToList();
        for (var i = 0; i < neighbours.Count; i++)
        {
            var angle = -Math.PI / 2 + (i + 0.5) * 2 * Math.PI / Math.Max(1, neighbours.Count);
            var x = 0.5 + 0.44 * Math.Cos(angle);
            var y = 0.5 + 0.44 * Math.Sin(angle);
            TraceNodes.Add(new TraceMapNode(
                neighbours[i].OtherId,
                ShortLabel(neighbours[i].Relation, 12),
                x,
                y,
                moss,
                TraceNodeKind.Neighbor));
            TraceEdges.Add(new TraceMapEdge(0.5, 0.5, x, y, moss, false));
        }

        HasTraceMap = true;
        TraceSummary = neighbours.Count == 0
            ? $"0 stored connections · {evidence.Count} 条证据"
            : $"{neighbours.Count} 条存储关联 · {evidence.Count} 条证据";
    }

    public async Task OpenTraceNodeAsync(TraceMapNode node)
    {
        if (node.Kind == TraceNodeKind.Evidence)
        {
            var evidence = Evidence.FirstOrDefault(item => item.EpisodeId == node.Id);
            if (evidence is not null) await OpenEvidenceAsync(evidence);
            return;
        }

        if (node.Kind == TraceNodeKind.Neighbor)
        {
            var edge = EdgesOut.Concat(EdgesIn).FirstOrDefault(item => item.OtherId == node.Id);
            if (edge is not null) await OpenEdgeAsync(edge);
        }
    }

    private static string ShortLabel(string? value, int max)
    {
        var text = string.IsNullOrWhiteSpace(value) ? "—" : value.Replace('\n', ' ').Trim();
        return text.Length <= max ? text : text[..(max - 1)] + "…";
    }

    [RelayCommand]
    private async Task OpenEvidenceAsync(EvidenceItem? item)
    {
        if (item is null) return;
        IsEpisodeOpen = true;
        await EpisodeReader.OpenAsync(item.EpisodeId, item.Quote);
    }

    [RelayCommand]
    private async Task OpenEdgeAsync(EdgeItem? item)
    {
        if (item is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", item.OtherId);
    }

    [RelayCommand]
    private async Task RetryAsync() => await RefreshAsync();

    [RelayCommand]
    private async Task RetryDetailAsync()
    {
        var id = string.IsNullOrWhiteSpace(DetailId) ? Selected?.Id : DetailId;
        if (!string.IsNullOrWhiteSpace(id)) await LoadDetailAsync(id);
    }

    /// <summary>The detail ticks are token lookups resolved when the node was
    /// applied; a palette flip has to re-resolve them from the same node.</summary>
    protected override void OnThemeChanged()
    {
        DetailTypeBrush = Display.TypeBrush(_detailType);
        DetailStatusBrush = Display.StatusBrush(DetailStatus);
    }
}
