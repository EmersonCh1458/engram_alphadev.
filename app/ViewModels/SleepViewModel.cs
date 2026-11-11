using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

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

    // 状态说中文、原始枚举进 ToolTip（§7 双标）；DetailStatus 保留原值，
    // 主题切换和复制都要靠它重算。
    public string DetailStatusLabel => Display.StatusLabel(DetailStatus);

    partial void OnDetailStatusChanged(string value) =>
        OnPropertyChanged(nameof(DetailStatusLabel));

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
            ShowPendingCount(Proposals.Count);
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
}
