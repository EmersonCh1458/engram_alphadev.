using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed partial class ProposalRow : ObservableObject
{
    public ProposalRow(
        string id,
        string kind,
        string kindLabel,
        string subject,
        string age,
        string status,
        string reviewText,
        bool isDraft,
        IBrush kindBrush,
        string decisionMeta = "")
    {
        Id = id;
        Kind = kind;
        KindLabel = kindLabel;
        Subject = subject;
        Age = age;
        Status = status;
        ReviewText = reviewText;
        IsDraft = isDraft;
        KindBrush = kindBrush;
        DecisionMeta = decisionMeta;
    }

    public string Id { get; }
    public string Kind { get; }
    public string KindLabel { get; }
    public string Subject { get; }
    public string Age { get; }
    public string Status { get; }
    public string ReviewText { get; }
    public bool IsDraft { get; }
    public IBrush KindBrush { get; }
    public string DecisionMeta { get; }

    [ObservableProperty] private bool _isChecked;

    public event Action<ProposalRow>? CheckedChanged;

    partial void OnIsCheckedChanged(bool value) => CheckedChanged?.Invoke(this);

    public override string ToString() => $"{KindLabel} · {Subject}";
}



public sealed record ReviewRow(
    string Rule,
    string Label,
    string Detail,
    bool Passed,
    string ResultText,
    IBrush Brush,
    bool HasDetail);

public sealed record ProposalEvidenceVm(
    string NodeId,
    string NodeShort,
    string EpisodeId,
    string ShortSrc,
    string Quote,
    string SideLabel)
{
    public bool HasQuote => !string.IsNullOrWhiteSpace(Quote);
}

public sealed class ProposalSideVm
{
    public ProposalSideVm(string nodeId, string label, string objectText, string updatedText, IBrush tone)
    {
        NodeId = nodeId;
        NodeShort = Display.ShortId(nodeId, 16);
        Label = label;
        ObjectText = objectText;
        UpdatedText = updatedText;
        Tone = tone;
    }

    public string NodeId { get; }
    public string NodeShort { get; }
    public string Label { get; }
    public string ObjectText { get; }
    public string UpdatedText { get; }
    public IBrush Tone { get; }
    public ObservableCollection<ProposalEvidenceVm> Evidence { get; } = [];
}

public sealed record FieldRow(string Label, string Value);

public partial class SleepViewModel : EngramViewModel, IPage
{
    private readonly INavigator? _navigator;
    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;
    private int _loadSeq;
    private int _detailSeq;
    private string? _pendingFocusId;

    public SleepViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _navigator = navigator;
        _statusSink = statusSink;
        KindFilter = KindFilters[0];
        EpisodeReader = new EpisodeReaderViewModel();
        EpisodeReader.Closed += () => IsEpisodeOpen = false;
    }

    public event Action<int>? PendingCountChanged;

    public ObservableCollection<ProposalRow> Proposals { get; } = [];
    public ObservableCollection<ProposalRow> QueueRows { get; } = [];
    public ObservableCollection<ProposalRow> History { get; } = [];
    public IReadOnlyList<FilterOption> KindFilters { get; } =
    [
        new("all", "全部类型"),
        new("contradiction", "矛盾"),
        new("duplicate_claim", "重复断言"),
        new("perception", "感知"),
        new("emergence", "涌现"),
        new("generalization", "归纳"),
    ];
    public ObservableCollection<ReviewRow> Rules { get; } = [];
    public ObservableCollection<ProposalSideVm> Sides { get; } = [];
    public ObservableCollection<FieldRow> Fields { get; } = [];
    public ObservableCollection<ProposalEvidenceVm> Evidence { get; } = [];
    public ObservableCollection<string> Problems { get; } = [];
    public EpisodeReaderViewModel EpisodeReader { get; }

    [ObservableProperty] private ProposalRow? _selected;
    [ObservableProperty] private bool _hasProposals;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string _countText = "";
    [ObservableProperty] private FilterOption _kindFilter = null!;
    [ObservableProperty] private bool _draftOnly;
    [ObservableProperty] private bool _hasQueueRows;
    [ObservableProperty] private string _filterSummary = "";
    [ObservableProperty] private string _queueEmptyText = "队列已清空";
    [ObservableProperty] private bool _isHistoryTab;
    [ObservableProperty] private string _historyStatus = "approved";
    [ObservableProperty] private bool _isHistoryLoading;
    [ObservableProperty] private string _historyError = "";
    [ObservableProperty] private bool _hasHistoryError;
    [ObservableProperty] private bool _hasHistory;
    [ObservableProperty] private string _historyCountText = "";
    [ObservableProperty] private string _historyEmptyText = "还没有已通过的裁决";
    [ObservableProperty] private bool _batchConfirmOpen;
    [ObservableProperty] private string _batchConfirmText = "";
    [ObservableProperty] private bool _batchApprove;
    [ObservableProperty] private bool _isBatchDeciding;
    [ObservableProperty] private int _checkedCount;
    [ObservableProperty] private bool _hasChecked;
    [ObservableProperty] private string _batchText = "";
    private List<string> _pendingBatch = [];
    [ObservableProperty] private string _listError = "";
    [ObservableProperty] private bool _hasListError;
    [ObservableProperty] private bool _hasRun;
    [ObservableProperty] private NightReportVm _night = NightReportBuilder.Build(null, null);
    [ObservableProperty] private string _runTitle = "还没有睡眠运行";
    [ObservableProperty] private string _runMeta = "在终端运行一次：";
    [ObservableProperty] private string _runCounts = "";
    [ObservableProperty] private bool _hasDetail;
    [ObservableProperty] private bool _isDetailLoading;
    [ObservableProperty] private string _detailError = "";
    [ObservableProperty] private bool _hasDetailError;
    [ObservableProperty] private string _detailSubject = "";
    [ObservableProperty] private string _detailId = "";
    [ObservableProperty] private string _detailKindLabel = "";
    [ObservableProperty] private string _detailStatus = "";
    [ObservableProperty] private IBrush _detailStatusBrush = Display.StatusBrush(null);
    [ObservableProperty] private IBrush _detailKindBrush = Display.KindBrush(null);

    /// <summary>Raw kind of the open proposal; the brush is rebuilt per theme.</summary>
    private string _detailKind = "";
    [ObservableProperty] private string _detailCreated = "—";
    [ObservableProperty] private string _detailRun = "—";
    [ObservableProperty] private string _detailConfidence = "—";
    [ObservableProperty] private bool _canDecide;
    [ObservableProperty] private bool _isDeciding;
    [ObservableProperty] private string _decisionResult = "";
    [ObservableProperty] private bool _hasDecisionResult;
    [ObservableProperty] private string _decisionError = "";
    [ObservableProperty] private bool _hasDecisionError;
    [ObservableProperty] private IBrush _decisionBannerBackground = Display.Token("OkSoft");
    [ObservableProperty] private IBrush _decisionBannerBorder = Display.Token("Ok");
    [ObservableProperty] private IBrush _decisionBannerForeground = Display.Token("OkText");

    /// <summary>Last decision polarity: the banner brushes are per-theme, so a
    /// palette flip has to re-resolve them from the same verdict.</summary>
    private bool _decisionApprove = true;
    [ObservableProperty] private string _reviewSummary = "";
    [ObservableProperty] private bool _hasReview;
    [ObservableProperty] private bool _hasProblems;
    [ObservableProperty] private bool _isContradiction;
    [ObservableProperty] private bool _isPerception;
    [ObservableProperty] private bool _isDraft;
    [ObservableProperty] private string _payloadSubject = "—";
    [ObservableProperty] private string _payloadPredicate = "—";
    [ObservableProperty] private string _rawPayload = "";
    [ObservableProperty] private bool _hasPayload;
    [ObservableProperty] private bool _hasSides;
    [ObservableProperty] private bool _hasEvidence;
    [ObservableProperty] private bool _evidenceAllMissingQuote;
    [ObservableProperty] private bool _hasFields;
    [ObservableProperty] private bool _isEpisodeOpen;

    partial void OnListErrorChanged(string value) => HasListError = !string.IsNullOrWhiteSpace(value);
    partial void OnDetailErrorChanged(string value) => HasDetailError = !string.IsNullOrWhiteSpace(value);
    partial void OnDecisionResultChanged(string value) =>
        HasDecisionResult = !string.IsNullOrWhiteSpace(value);
    partial void OnDecisionErrorChanged(string value) =>
        HasDecisionError = !string.IsNullOrWhiteSpace(value);
    partial void OnHistoryErrorChanged(string value) =>
        HasHistoryError = !string.IsNullOrWhiteSpace(value);

    partial void OnSelectedChanged(ProposalRow? value)
    {
        if (value is null) return;
        _ = LoadProposalAsync(value.Id);
    }

    partial void OnKindFilterChanged(FilterOption value) => ApplyQueueFilter();

    partial void OnDraftOnlyChanged(bool value) => ApplyQueueFilter();

    partial void OnIsHistoryTabChanged(bool value)
    {
        OnPropertyChanged(nameof(IsQueueTab));
        NotifyFooterState();
    }

    partial void OnHasCheckedChanged(bool value) => NotifyFooterState();
    partial void OnBatchConfirmOpenChanged(bool value) => NotifyFooterState();
    partial void OnIsBatchDecidingChanged(bool value) => NotifyFooterState();
    partial void OnCanDecideChanged(bool value) => NotifyFooterState();
    partial void OnHasDetailChanged(bool value) => NotifyFooterState();

    public bool IsQueueTab => !IsHistoryTab;

    public bool CanChangeSelection => !BatchConfirmOpen && !IsBatchDeciding;

    public bool CanDecideSingle =>
        CanDecide && !HasChecked && !BatchConfirmOpen && !IsBatchDeciding && !IsHistoryTab;

    public bool ShowSingleFooter => CanDecideSingle && HasDetail;
    public bool ShowBatchFooter => HasChecked && !BatchConfirmOpen && !IsHistoryTab;
    public bool ShowBatchConfirm => BatchConfirmOpen;
    public bool ShowHistoryFooter => IsHistoryTab;
    public bool ShowFooterEmpty => !IsHistoryTab && !HasChecked && !CanDecideSingle;

    private void NotifyFooterState()
    {
        OnPropertyChanged(nameof(CanChangeSelection));
        OnPropertyChanged(nameof(CanDecideSingle));
        OnPropertyChanged(nameof(ShowSingleFooter));
        OnPropertyChanged(nameof(ShowBatchFooter));
        OnPropertyChanged(nameof(ShowBatchConfirm));
        OnPropertyChanged(nameof(ShowHistoryFooter));
        OnPropertyChanged(nameof(ShowFooterEmpty));
    }

    public void Attach(CoreClient client)
    {
        _client = client;
        EpisodeReader.Attach(client);
    }

    public void SetStatus(string message) => _statusSink?.SetStatus(message);

    public async Task FocusAsync(string? id)
    {
        _pendingFocusId = id;
        await RefreshAsync();
        if (id is null) return;

        var visible = (IsHistoryTab ? History : QueueRows).FirstOrDefault(row => row.Id == id);
        if (visible is not null)
        {
            Selected = visible;
        }
        else if (!IsHistoryTab)
        {
            await LoadProposalAsync(id);
        }
    }

    [RelayCommand]
    public async Task RefreshAsync()
    {
        if (_client is null) return;
        if (IsBatchDeciding)
        {
            SetStatus("正在批量裁决，暂不能刷新");
            return;
        }
        if (BatchConfirmOpen)
        {
            // A refresh must never leave a frozen confirmation pointing at rows
            // that no longer exist. Cancel first, then reload from the server.
            BatchConfirmOpen = false;
            _pendingBatch.Clear();
            foreach (var row in Proposals) row.IsChecked = false;
            UpdateBatchState();
            SetStatus("队列已刷新，批量确认已取消");
        }
        if (string.IsNullOrWhiteSpace(_pendingFocusId))
        {
            _pendingFocusId = Environment.GetEnvironmentVariable("ENGRAM_FOCUS_PROPOSAL");
        }
        var seq = ++_loadSeq;
        IsLoading = true;
        ListError = "";
        try
        {
            var overviewTask = _client.GetOverviewAsync();
            var proposalsTask = _client.GetProposalsAsync("accepted");
            var allProposalsTask = _client.GetProposalsAsync();
            await Task.WhenAll(overviewTask, proposalsTask, allProposalsTask);
            if (seq != _loadSeq) return;

            var overview = await overviewTask;
            var proposals = await proposalsTask;
            var allProposals = await allProposalsTask;
            ApplyRun(overview.LastRun);
            Night = NightReportBuilder.Build(overview.LastRun, allProposals.Items);

            var previous = Selected?.Id;
            Proposals.Clear();
            foreach (var proposal in proposals.Items)
            {
                var row = new ProposalRow(
                    proposal.Id,
                    proposal.Kind,
                    Display.KindLabel(proposal.Kind),
                    Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id),
                    Display.RelativeTime(proposal.CreatedAt),
                    proposal.Status,
                    ReviewText(proposal.Reviewer),
                    proposal.IsDraft,
                    Display.KindBrush(proposal.Kind));
                row.CheckedChanged += OnRowCheckedChanged;
                Proposals.Add(row);
            }
            HasProposals = Proposals.Count > 0;
            CountText = $"{Proposals.Count} 条";
            PendingCountChanged?.Invoke(Proposals.Count);
            ApplyQueueFilter();

            var targetId = _pendingFocusId;
            _pendingFocusId = null;
            var candidate = targetId is not null
                ? Proposals.FirstOrDefault(row => row.Id == targetId)
                : previous is not null
                    ? Proposals.FirstOrDefault(row => row.Id == previous)
                    : null;
            var target = candidate is not null
                ? QueueRows.FirstOrDefault(row => row.Id == candidate.Id)
                : null;
            target ??= QueueRows.FirstOrDefault();
            if (target is not null)
            {
                if (Selected?.Id == target.Id) await LoadProposalAsync(target.Id);
                else Selected = target;
            }
            else
            {
                Selected = null;
                ClearDetail();
            }

            if (IsHistoryTab) await LoadHistoryAsync();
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

    private void OnRowCheckedChanged(ProposalRow row) => UpdateBatchState();

    private void UpdateBatchState()
    {
        CheckedCount = QueueRows.Count(row => row.IsChecked);
        HasChecked = CheckedCount > 0;
        BatchText = $"已选 {CheckedCount} 条 · 当前筛选内";
        if (!HasChecked)
        {
            BatchConfirmOpen = false;
            _pendingBatch.Clear();
        }
        NotifyFooterState();
    }

    private void ApplyQueueFilter()
    {
        var previous = Selected?.Id;
        QueueRows.Clear();
        foreach (var row in Proposals)
        {
            if (KindFilter is not null && KindFilter.Value != "all" && row.Kind != KindFilter.Value) continue;
            if (DraftOnly && !row.IsDraft) continue;
            QueueRows.Add(row);
        }

        HasQueueRows = QueueRows.Count > 0;
        FilterSummary = $"{QueueRows.Count} / {Proposals.Count} 条";
        QueueEmptyText = Proposals.Count == 0 ? "队列已清空" : "没有匹配的提案";
        if (IsHistoryTab)
        {
            UpdateBatchState();
            return;
        }

        if (Selected is null || QueueRows.All(row => row.Id != Selected.Id))
        {
            Selected = previous is not null
                ? QueueRows.FirstOrDefault(row => row.Id == previous) ?? QueueRows.FirstOrDefault()
                : QueueRows.FirstOrDefault();
        }
        if (QueueRows.Count == 0)
        {
            Selected = null;
            ClearDetail();
        }
        UpdateBatchState();
    }

    [RelayCommand]
    private void ShowQueue()
    {
        IsHistoryTab = false;
        BatchConfirmOpen = false;
        ApplyQueueFilter();
        Selected = QueueRows.FirstOrDefault();
        if (Selected is null) ClearDetail();
        SetStatus("已切换到待裁决队列");
    }

    [RelayCommand]
    private async Task ShowHistory()
    {
        IsHistoryTab = true;
        BatchConfirmOpen = false;
        foreach (var row in QueueRows) row.IsChecked = false;
        UpdateBatchState();
        await LoadHistoryAsync();
        SetStatus(HistoryStatus == "approved" ? "已切换到已通过历史" : "已切换到已拒绝历史");
    }

    [RelayCommand]
    private async Task SetHistoryStatusAsync(string? status)
    {
        if (status is not ("approved" or "denied")) return;
        HistoryStatus = status;
        HistoryEmptyText = status == "approved" ? "还没有已通过的裁决" : "还没有已拒绝的裁决";
        if (IsHistoryTab) await LoadHistoryAsync();
    }

    private async Task LoadHistoryAsync()
    {
        if (_client is null) return;
        IsHistoryLoading = true;
        HistoryError = "";
        try
        {
            var proposals = await _client.GetProposalsAsync(HistoryStatus);
            History.Clear();
            foreach (var proposal in proposals.Items)
            {
                History.Add(new ProposalRow(
                    proposal.Id,
                    proposal.Kind,
                    Display.KindLabel(proposal.Kind),
                    Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id),
                    Display.RelativeTime(proposal.CreatedAt),
                    proposal.Status,
                    ReviewText(proposal.Reviewer),
                    proposal.IsDraft,
                    Display.KindBrush(proposal.Kind),
                    proposal.DecidedAt is null
                        ? ""
                        : $"{proposal.DecidedBy ?? "—"} · {Display.RelativeTime(proposal.DecidedAt)}"));
            }
            HasHistory = History.Count > 0;
            HistoryCountText = $"{History.Count} 条";
            if (!IsHistoryTab) return;

            var previous = Selected?.Id;
            var target = previous is not null
                ? History.FirstOrDefault(row => row.Id == previous) ?? History.FirstOrDefault()
                : History.FirstOrDefault();
            Selected = target;
            if (target is null) ClearDetail();
        }
        catch (Exception ex)
        {
            HistoryError = ex.Message;
            HasHistory = false;
        }
        finally
        {
            IsHistoryLoading = false;
        }
    }

    [RelayCommand]
    private void SelectAllBatch()
    {
        foreach (var row in QueueRows) row.IsChecked = true;
        UpdateBatchState();
    }

    [RelayCommand]
    private void ClearBatch()
    {
        foreach (var row in QueueRows) row.IsChecked = false;
        UpdateBatchState();
    }

    private void RequestBatch(bool approve)
    {
        var targets = QueueRows.Where(row => row.IsChecked).Select(row => row.Id).ToList();
        if (targets.Count == 0) return;
        _pendingBatch = targets;
        BatchApprove = approve;
        BatchConfirmText = $"{(approve ? "通过" : "拒绝")}选中的 {targets.Count} 条提案？"
                           + "确认前零写，确认后立即生效，当前没有撤销。";
        BatchConfirmOpen = true;
        NotifyFooterState();
    }

    [RelayCommand]
    private void RequestApproveBatch() => RequestBatch(true);

    [RelayCommand]
    private void RequestDenyBatch() => RequestBatch(false);

    [RelayCommand]
    private void CancelBatch()
    {
        _pendingBatch.Clear();
        BatchConfirmOpen = false;
        NotifyFooterState();
    }

    [RelayCommand]
    private async Task ConfirmBatchAsync()
    {
        if (_client is null || _pendingBatch.Count == 0 || IsBatchDeciding) return;
        var targets = _pendingBatch.ToList();
        var approve = BatchApprove;
        var label = approve ? "通过" : "拒绝";
        IsBatchDeciding = true;
        BatchConfirmOpen = false;
        DecisionError = "";
        _statusSink?.SetStatus($"正在批量{label} {targets.Count} 条提案…");
        var ok = 0;
        var errors = new List<string>();
        try
        {
            foreach (var id in targets)
            {
                try
                {
                    await _client.DecideProposalAsync(id, approve);
                    ok++;
                }
                catch (Exception ex)
                {
                    errors.Add($"{Display.ShortId(id, 12)}: {ex.Message}");
                }
            }

            DecisionResult = $"已{label} {ok}/{targets.Count} 条 · 只记录裁决 · 队列已刷新";
            _decisionApprove = approve;
            ApplyDecisionBannerBrushes();
            DispatcherTimer.RunOnce(() => DecisionResult = "", TimeSpan.FromSeconds(8));
            if (errors.Count > 0)
            {
                DecisionError = $"部分失败（{errors.Count} 条）：" + string.Join(" · ", errors);
                _statusSink?.SetStatus($"批量{label}部分失败");
            }
            else
            {
                _statusSink?.SetStatus($"已批量{label} {ok} 条 · 只记录裁决");
            }
        }
        finally
        {
            _pendingBatch.Clear();
            IsBatchDeciding = false;
        }

        await RefreshAsync();
    }

    private void ApplyRun(SleepRunDto? run)
    {
        if (run is null)
        {
            HasRun = false;
            RunTitle = "还没有睡眠运行";
            RunMeta = "在终端运行一次：";
            RunCounts = "";
            return;
        }

        HasRun = true;
        RunTitle = $"{run.Status} · {Display.RelativeTime(run.StartedAt)}";
        RunMeta = $"run {Display.ShortId(run.Id)} · budget {run.Budget}";
        var applied = 0;
        var proposed = 0;
        var skipped = 0;
        if (run.Jobs is JsonElement jobs && jobs.ValueKind == JsonValueKind.Array)
        {
            foreach (var job in jobs.EnumerateArray())
            {
                var status = String(job, "status");
                if (status == "applied") applied++;
                else if (status == "proposal") proposed++;
                else if (status == "skipped") skipped++;
            }
        }
        RunCounts = $"{applied} 项已应用 · {proposed} 项转提案 · {skipped} 项跳过";
    }

    private async Task LoadProposalAsync(string id)
    {
        if (_client is null) return;
        var seq = ++_detailSeq;
        IsDetailLoading = true;
        DetailError = "";
        try
        {
            var proposal = await _client.GetProposalAsync(id);
            if (seq != _detailSeq) return;
            await ApplyProposalAsync(proposal, seq);
        }
        catch (Exception ex)
        {
            if (seq == _detailSeq) DetailError = ex.Message;
        }
        finally
        {
            if (seq == _detailSeq) IsDetailLoading = false;
        }
    }

    private async Task ApplyProposalAsync(ProposalDto proposal, int seq)
    {
        HasDetail = true;
        DetailId = proposal.Id;
        DetailSubject = Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id);
        DetailKindLabel = Display.KindLabel(proposal.Kind);
        DetailStatus = proposal.Status;
        _detailKind = proposal.Kind ?? "";
        DetailStatusBrush = Display.StatusBrush(proposal.Status);
        DetailKindBrush = Display.KindBrush(proposal.Kind);
        DetailCreated = Display.RelativeTime(proposal.CreatedAt);
        DetailRun = proposal.RunId ?? "—";
        DetailConfidence = proposal.Confidence?.ToString("0.##") ?? "—";
        CanDecide = proposal.Status == "accepted";
        IsDraft = proposal.IsDraft;

        Rules.Clear();
        Problems.Clear();
        if (proposal.Reviewer is JsonElement reviewer && reviewer.ValueKind == JsonValueKind.Object)
        {
            if (reviewer.TryGetProperty("rules", out var rules) && rules.ValueKind == JsonValueKind.Array)
            {
                var total = rules.GetArrayLength();
                var passed = 0;
                foreach (var rule in rules.EnumerateArray())
                {
                    var name = String(rule, "rule");
                    var ok = rule.TryGetProperty("passed", out var passedProp) &&
                             passedProp.ValueKind == JsonValueKind.True;
                    if (ok) passed++;
                    var detail = String(rule, "detail");
                    Rules.Add(new ReviewRow(
                        name,
                        Display.RuleLabel(name),
                        detail,
                        ok,
                        ok ? "通过" : "未通过",
                        Display.StatusBrush(ok ? "current" : "failed"),
                        !string.IsNullOrWhiteSpace(detail)));
                }
                ReviewSummary = $"{passed}/{total} 通过";
                HasReview = total > 0;
            }
            if (reviewer.TryGetProperty("problems", out var problems) &&
                problems.ValueKind == JsonValueKind.Array)
            {
                foreach (var problem in problems.EnumerateArray())
                {
                    Problems.Add(problem.ValueKind == JsonValueKind.String
                        ? problem.GetString() ?? ""
                        : problem.ToString());
                }
            }
        }
        else
        {
            ReviewSummary = "没有复核记录";
            HasReview = false;
        }
        HasProblems = Problems.Count > 0;

        Sides.Clear();
        Fields.Clear();
        Evidence.Clear();
        HasSides = false;
        HasFields = false;
        HasEvidence = false;
        EvidenceAllMissingQuote = false;

        var payload = proposal.Payload;
        RawPayload = Display.PrettyJson(payload);
        HasPayload = payload is JsonElement p && p.ValueKind != JsonValueKind.Undefined;

        var kind = proposal.Kind;
        IsContradiction = kind is "contradiction" or "duplicate_claim";
        IsPerception = kind is "perception" or "emergence" or "generalization";

        if (IsContradiction && payload is JsonElement contradiction)
        {
            PayloadSubject = Display.JsonText(contradiction, "subject");
            PayloadPredicate = Display.JsonText(contradiction, "predicate");
            if (contradiction.TryGetProperty("sides", out var sides) &&
                sides.ValueKind == JsonValueKind.Array)
            {
                var index = 0;
                foreach (var side in sides.EnumerateArray())
                {
                    var nodeId = String(side, "node");
                    var tone = index == 0
                        ? Display.Token("Accent")
                        : Display.Token("Warn");
                    var vm = new ProposalSideVm(
                        nodeId,
                        $"侧 {index + 1}",
                        String(side, "object"),
                        Display.RelativeTime(String(side, "updated_at")),
                        tone);
                    if (side.TryGetProperty("evidence", out var evidenceIds) &&
                        evidenceIds.ValueKind == JsonValueKind.Array)
                    {
                        foreach (var episode in evidenceIds.EnumerateArray())
                        {
                            var episodeId = episode.GetString() ?? "";
                            vm.Evidence.Add(new ProposalEvidenceVm(
                                nodeId,
                                Display.ShortId(nodeId, 16),
                                episodeId,
                                Display.ShortId(episodeId, 16),
                                "",
                                vm.Label));
                        }
                    }
                    Sides.Add(vm);
                    index++;
                }
            }
            HasSides = Sides.Count > 0;

            // Fill quotes from the side nodes so the review shows the actual
            // quote, not just an opaque episode id.
            foreach (var side in Sides)
            {
                try
                {
                    var node = await _client!.GetNodeAsync(side.NodeId);
                    if (seq != _detailSeq) return;
                    side.Evidence.Clear();
                    foreach (var item in node.Evidence)
                    {
                        side.Evidence.Add(new ProposalEvidenceVm(
                            side.NodeId,
                            side.NodeShort,
                            item.EpisodeId,
                            Display.ShortId(item.EpisodeId, 16),
                            item.Quote,
                            side.Label));
                    }
                }
                catch
                {
                    // Keep the payload's episode ids if the node cannot be read.
                }
            }
        }

        if (IsPerception && payload is JsonElement perception)
        {
            foreach (var key in new[] { "observation", "about", "kind", "perception" })
            {
                var value = Display.JsonText(perception, key, "");
                if (!string.IsNullOrWhiteSpace(value) && value != "—")
                {
                    Fields.Add(new FieldRow(FieldLabel(key), value));
                }
            }
            HasFields = Fields.Count > 0;

            var perceptionNode = Display.JsonText(perception, "perception", "");
            if (!string.IsNullOrWhiteSpace(perceptionNode) && perceptionNode != "—")
            {
                try
                {
                    var node = await _client!.GetNodeAsync(perceptionNode);
                    if (seq != _detailSeq) return;
                    foreach (var item in node.Evidence)
                    {
                        Evidence.Add(new ProposalEvidenceVm(
                            perceptionNode,
                            Display.ShortId(perceptionNode, 16),
                            item.EpisodeId,
                            Display.ShortId(item.EpisodeId, 16),
                            item.Quote,
                            "感知证据"));
                    }
                }
                catch
                {
                    // Fall through to the payload episode ids below.
                }
            }

            if (Evidence.Count == 0 &&
                perception.TryGetProperty("evidence", out var ids) &&
                ids.ValueKind == JsonValueKind.Array)
            {
                foreach (var episode in ids.EnumerateArray())
                {
                    var episodeId = episode.GetString() ?? "";
                    Evidence.Add(new ProposalEvidenceVm(
                        perceptionNode,
                        Display.ShortId(perceptionNode, 16),
                        episodeId,
                        Display.ShortId(episodeId, 16),
                        "",
                        "感知证据"));
                }
            }
            HasEvidence = Evidence.Count > 0;
            EvidenceAllMissingQuote = HasEvidence && Evidence.All(item => !item.HasQuote);
        }

        if (!IsContradiction && !IsPerception)
        {
            if (payload is JsonElement generic && generic.ValueKind == JsonValueKind.Object)
            {
                foreach (var property in generic.EnumerateObject())
                {
                    if (property.Value.ValueKind is JsonValueKind.String or JsonValueKind.Number)
                    {
                        Fields.Add(new FieldRow(property.Name, property.Value.ToString()));
                    }
                }
            }
            HasFields = Fields.Count > 0;
        }
    }

    private static string FieldLabel(string key) => key switch
    {
        "observation" => "观察",
        "about" => "对象",
        "kind" => "模式",
        "perception" => "感知节点",
        _ => key,
    };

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

    private static string String(JsonElement element, string name)
    {
        if (!element.TryGetProperty(name, out var value)) return "";
        return value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : value.ToString();
    }

    private async Task DecideAsync(bool approve)
    {
        // A single decision must never run while a batch selection exists.
        // Route every path (mouse, Enter, a/d) through the batch confirmation.
        if (HasChecked)
        {
            RequestBatch(approve);
            return;
        }
        if (BatchConfirmOpen || IsBatchDeciding) return;
        if (_client is null || !CanDecide || IsDeciding || string.IsNullOrWhiteSpace(DetailId)) return;
        var id = DetailId;
        var label = approve ? "通过" : "拒绝";
        IsDeciding = true;
        DetailError = "";
        DecisionError = "";
        _statusSink?.SetStatus($"正在{label}提案…");
        try
        {
            var result = await _client.DecideProposalAsync(id, approve);
            DecisionResult = $"已{label}（{result.Status}）· 只记录裁决 · 队列已刷新";
            _decisionApprove = approve;
            ApplyDecisionBannerBrushes();
            _statusSink?.SetStatus($"提案已{label} · 只记录裁决");
            DispatcherTimer.RunOnce(() => DecisionResult = "", TimeSpan.FromSeconds(6));

            // Re-read the queue from the server; a local Remove would make the
            // 3→2 count an unverified UI claim (and would miss a recheck change).
            await RefreshAsync();
        }
        catch (Exception ex)
        {
            DecisionError = "裁决失败：" + ex.Message;
            _statusSink?.SetStatus("裁决失败：" + ex.Message);
            // The Core may have changed the proposal during the recheck; reload
            // so a rejected/expired row is not left looking actionable.
            await RefreshAsync();
        }
        finally
        {
            IsDeciding = false;
        }
    }

    [RelayCommand]
    private async Task ApproveAsync() => await DecideAsync(true);

    [RelayCommand]
    private async Task DenyAsync() => await DecideAsync(false);

    [RelayCommand]
    private async Task OpenEvidenceAsync(ProposalEvidenceVm? item)
    {
        if (item is null) return;
        IsEpisodeOpen = true;
        await EpisodeReader.OpenAsync(item.EpisodeId, item.Quote);
    }

    [RelayCommand]
    private async Task OpenNodeAsync(ProposalSideVm? side)
    {
        if (side is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", side.NodeId);
    }

    [RelayCommand]
    private void DismissDecision() => DecisionResult = "";

    [RelayCommand]
    private void DismissDecisionError() => DecisionError = "";

    [RelayCommand]
    private async Task RetryAsync() => await RefreshAsync();

    [RelayCommand]
    private async Task RetryDetailAsync()
    {
        if (!string.IsNullOrWhiteSpace(DetailId)) await LoadProposalAsync(DetailId);
    }

    private void ClearDetail()
    {
        HasDetail = false;
        DetailSubject = "";
        DetailId = "";
        DetailRun = "—";
        DetailConfidence = "—";
        Rules.Clear();
        Problems.Clear();
        HasReview = false;
        HasProblems = false;
        Sides.Clear();
        Fields.Clear();
        Evidence.Clear();
        HasSides = false;
        HasFields = false;
        HasEvidence = false;
        EvidenceAllMissingQuote = false;
        RawPayload = "";
        HasPayload = false;
        CanDecide = false;
        IsDraft = false;
    }

    private void ApplyDecisionBannerBrushes()
    {
        var approve = _decisionApprove;
        DecisionBannerBackground = Display.Token(approve ? "OkSoft" : "WarnSoft", "#2E2717");
        DecisionBannerBorder = Display.Token(approve ? "Ok" : "Warn", "#D8A13A");
        DecisionBannerForeground = Display.Token(approve ? "OkText" : "WarnText", "#F0D29A");
    }

    /// <summary>A palette flip drops the token cache; every brush this page holds
    /// in a field was resolved from the old one and has to be re-resolved.</summary>
    protected override void OnThemeChanged()
    {
        DetailStatusBrush = Display.StatusBrush(DetailStatus);
        DetailKindBrush = Display.KindBrush(_detailKind);
        ApplyDecisionBannerBrushes();
    }
}
