using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record ProposalBrief(
    string Id,
    string Kind,
    string KindLabel,
    string Subject,
    string Age,
    string ReviewText,
    bool IsDraft,
    IBrush KindBrush)
{
    public override string ToString() => $"{KindLabel} · {Subject}";
}

public sealed record JobRow(
    string Name,
    string Status,
    string Detail,
    IBrush Brush,
    bool IsSkipped);

public sealed record CompositionRow(
    string Label,
    string CountText,
    double Width,
    IBrush Brush);

public sealed record RecentRow(
    string Id,
    string TypeLabel,
    IBrush TypeBrush,
    string Status,
    IBrush StatusBrush,
    string Title,
    string Host,
    string UpdatedText);

public partial class OverviewViewModel : ObservableObject, IPage
{
    private readonly INavigator? _navigator;
    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;

    public OverviewViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _navigator = navigator;
        _statusSink = statusSink;
    }

    public event Action<int>? PendingCountChanged;

    public ObservableCollection<ProposalBrief> Pending { get; } = [];
    public ObservableCollection<RecentRow> Recent { get; } = [];
    public ObservableCollection<JobRow> LastRunJobs { get; } = [];
    public ObservableCollection<CompositionRow> TypeRows { get; } = [];
    public ObservableCollection<CompositionRow> StatusRows { get; } = [];

    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private string _updatedAtText = "";
    [ObservableProperty] private string _summaryLine = "正在读取记忆库…";
    [ObservableProperty] private string _nodeCountText = "0";
    [ObservableProperty] private string _evidenceCountText = "0";
    [ObservableProperty] private string _edgeCountText = "0";
    [ObservableProperty] private string _pendingCountText = "0";
    [ObservableProperty] private string _draftCountText = "0";
    [ObservableProperty] private string _dbText = "";
    [ObservableProperty] private string _home = "";
    [ObservableProperty] private bool _hasPending;
    [ObservableProperty] private bool _hasRecent;
    [ObservableProperty] private bool _hasLastRun;
    [ObservableProperty] private bool _hasComposition;
    [ObservableProperty] private bool _isAvailable = true;
    [ObservableProperty] private string _lastRunTitle = "还没有睡眠运行";
    [ObservableProperty] private string _lastRunMeta = "在终端运行一次：python -m engram sleep run --budget 200";
    [ObservableProperty] private string _lastRunCounts = "";
    [ObservableProperty] private string _lastRunMore = "";
    [ObservableProperty] private int _pendingCount;
    [ObservableProperty] private NightReportVm _night = NightReportBuilder.Build(null, null);

    partial void OnPendingCountChanged(int value) => PendingCountChanged?.Invoke(value);
    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);

    public void Attach(CoreClient client) => _client = client;

    public void MarkUnavailable(string summary)
    {
        IsLoading = false;
        IsAvailable = false;
        SummaryLine = summary;
    }

    public Task FocusAsync(string? id) => RefreshAsync();

    [RelayCommand]
    public async Task RefreshAsync()
    {
        if (_client is null) return;
        IsLoading = true;
        Error = "";
        try
        {
            var coreTask = _client.GetCoreAsync();
            var overviewTask = _client.GetOverviewAsync();
            var recentTask = _client.GetNodesAsync(limit: 16);
            var proposalsTask = _client.GetProposalsAsync();
            await Task.WhenAll(coreTask, overviewTask, recentTask, proposalsTask);

            var core = await coreTask;
            var overview = await overviewTask;
            var recent = await recentTask;
            var proposals = await proposalsTask;
            ApplyOverview(overview, core, recent, proposals.Items);
            _statusSink?.SetStatus("总览已更新");
        }
        catch (Exception ex)
        {
            Error = ex.Message;
        }
        finally
        {
            IsLoading = false;
        }
    }

    private void ApplyOverview(
        OverviewDto overview,
        CoreInfo core,
        NodesPage recentPage,
        IReadOnlyList<ProposalDto> allProposals)
    {
        IsAvailable = true;
        var stats = overview.Stats;
        NodeCountText = stats.Counts.GetValueOrDefault("node").ToString("N0");
        EvidenceCountText = stats.Counts.GetValueOrDefault("node_evidence").ToString("N0");
        EdgeCountText = stats.Counts.GetValueOrDefault("edge").ToString("N0");
        PendingCount = overview.PendingProposalCount;
        PendingCountText = PendingCount.ToString("N0");
        DraftCountText = stats.ByStatus.GetValueOrDefault("draft").ToString("N0");
        DbText = FormatBytes(core.DbBytes);
        Home = core.Home;
        SummaryLine = $"{NodeCountText} 条记忆 · {EvidenceCountText} 条证据 · {PendingCountText} 条待裁决";
        UpdatedAtText = $"更新于 {DateTime.Now:HH:mm:ss}";

        Pending.Clear();
        foreach (var proposal in (overview.PendingProposals ?? []).Take(3))
        {
            Pending.Add(new ProposalBrief(
                proposal.Id,
                proposal.Kind,
                Display.KindLabel(proposal.Kind),
                Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id),
                Display.RelativeTime(proposal.CreatedAt),
                ReviewText(proposal.Reviewer),
                proposal.IsDraft,
                Display.KindBrush(proposal.Kind)));
        }
        HasPending = Pending.Count > 0;

        Recent.Clear();
        foreach (var node in recentPage.Items
                     .OrderByDescending(node => ParseStamp(node.UpdatedAt))
                     .Take(12))
        {
            Recent.Add(new RecentRow(
                node.Id,
                Display.TypeLabel(node.Type),
                Display.TypeBrush(node.Type),
                node.Status,
                Display.StatusBrush(node.Status),
                node.Title,
                node.Host ?? "—",
                Display.RelativeTime(node.UpdatedAt)));
        }
        HasRecent = Recent.Count > 0;

        Night = NightReportBuilder.Build(overview.LastRun, allProposals);
        ApplyLastRun(overview.LastRun);
        ApplyComposition(stats);
    }

    private static DateTimeOffset ParseStamp(string? value) =>
        DateTimeOffset.TryParse(value, out var parsed) ? parsed : DateTimeOffset.MinValue;

    private static string ReviewText(JsonElement? reviewer)
    {
        if (reviewer is not JsonElement element ||
            !element.TryGetProperty("rules", out var rules) ||
            rules.ValueKind != JsonValueKind.Array)
        {
            return "无复核记录";
        }
        var total = rules.GetArrayLength();
        var passed = rules.EnumerateArray().Count(rule =>
            rule.TryGetProperty("passed", out var passedProp) &&
            passedProp.ValueKind == JsonValueKind.True);
        return $"复核 {passed}/{total}";
    }

    private void ApplyLastRun(SleepRunDto? run)
    {
        LastRunJobs.Clear();
        LastRunMore = "";
        LastRunCounts = "";
        if (run is null)
        {
            HasLastRun = false;
            LastRunTitle = "还没有睡眠运行";
            LastRunMeta = "在终端运行一次：";
            return;
        }

        HasLastRun = true;
        LastRunTitle = $"{run.Status} · {Display.RelativeTime(run.StartedAt)}";
        LastRunMeta = $"run {Display.ShortId(run.Id)} · budget {run.Budget}";

        var jobs = new List<JobRow>();
        if (run.Jobs is JsonElement jobArray && jobArray.ValueKind == JsonValueKind.Array)
        {
            foreach (var job in jobArray.EnumerateArray())
            {
                var name = String(job, "name");
                var status = String(job, "status");
                var reason = String(job, "reason");
                var scanned = Int(job, "scanned");
                var changed = Int(job, "changed");
                var proposals = Int(job, "proposals");
                var detail = status is "applied" or "proposal"
                    ? $"扫描 {scanned} · 变更 {changed} · 提案 {proposals}"
                    : reason;
                jobs.Add(new JobRow(
                    name,
                    status,
                    detail,
                    Display.StatusBrush(status),
                    status == "skipped"));
            }
        }

        var applied = jobs.Count(job => job.Status == "applied");
        var proposed = jobs.Count(job => job.Status == "proposal");
        var skipped = jobs.Count(job => job.IsSkipped);
        LastRunCounts = $"{applied} 项已应用 · {proposed} 项转提案 · {skipped} 项跳过";

        foreach (var job in jobs.Where(job => !job.IsSkipped).Take(4))
        {
            LastRunJobs.Add(job);
        }
        if (LastRunJobs.Count == 0)
        {
            foreach (var job in jobs.Take(4)) LastRunJobs.Add(job);
        }
        var remaining = jobs.Count - LastRunJobs.Count;
        LastRunMore = remaining > 0 ? $"另有 {remaining} 项 job 记录" : "";
    }

    private void ApplyComposition(StatsDto stats)
    {
        TypeRows.Clear();
        StatusRows.Clear();
        AddComposition(TypeRows, stats.ByType, isType: true);
        AddComposition(StatusRows, stats.ByStatus, isType: false);
        HasComposition = TypeRows.Count > 0 || StatusRows.Count > 0;
    }

    private static void AddComposition(
        ObservableCollection<CompositionRow> target,
        Dictionary<string, int> source,
        bool isType)
    {
        if (source.Count == 0) return;
        var max = Math.Max(1, source.Values.Max());
        foreach (var (key, count) in source.OrderByDescending(pair => pair.Value).ThenBy(pair => pair.Key))
        {
            target.Add(new CompositionRow(
                isType ? Display.TypeLabel(key) : key,
                count.ToString("N0"),
                140.0 * count / max,
                isType ? Display.TypeBrush(key) : Display.StatusBrush(key)));
        }
    }

    private static string String(JsonElement element, string name)
    {
        if (!element.TryGetProperty(name, out var value)) return "";
        return value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : value.ToString();
    }

    private static int Int(JsonElement element, string name)
    {
        if (!element.TryGetProperty(name, out var value)) return 0;
        return value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var number) ? number : 0;
    }

    [RelayCommand]
    private async Task OpenPendingAsync(ProposalBrief? item)
    {
        if (item is null || _navigator is null) return;
        await _navigator.NavigateAsync("sleep", item.Id);
    }

    [RelayCommand]
    private async Task OpenRecentAsync(RecentRow? item)
    {
        if (item is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", item.Id);
    }

    [RelayCommand]
    private async Task OpenAllPendingAsync()
    {
        if (_navigator is not null) await _navigator.NavigateAsync("sleep");
    }

    [RelayCommand]
    private async Task OpenAllMemoryAsync()
    {
        if (_navigator is not null) await _navigator.NavigateAsync("memory");
    }

    [RelayCommand]
    private async Task RetryAsync() => await RefreshAsync();

    private static string FormatBytes(long bytes) =>
        bytes >= 1024 * 1024 ? $"{bytes / 1024.0 / 1024.0:0.0} MB" : $"{bytes / 1024.0:0} KB";
}
