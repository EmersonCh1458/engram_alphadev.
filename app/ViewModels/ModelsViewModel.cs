using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>
/// Local model paths and the migration flow, with an explicit save like the
/// settings page. Two wire details shape the implementation: an absent key
/// means "inherit", and `mmproj: ""` means "clear the inherited projector".
/// The page therefore builds a partial payload by hand instead of posting a
/// whole DTO.
/// </summary>
public partial class ModelsViewModel : EngramViewModel, IPage
{

    private static readonly HashSet<string> FormProperties =
    [
        nameof(RootText),
        nameof(ServerExeText),
    ];

    private ICoreClient? _client;
    private ModelStateDto? _loaded;
    private bool _loading;
    private long _planTotalBytes;

    /// <summary>Serializes scans: a newer scan cancels the one in flight and
    /// bumps the generation so a late answer cannot overwrite fresher results.</summary>
    private CancellationTokenSource? _scanCts;
    private long _scanGeneration;

    /// <summary>Debounce generation for the auto-scan triggered by RootText.
    /// A plain counter (instead of a timer) keeps it testable: the headless
    /// pump never advances DispatcherTimer.</summary>
    private int _autoScanGeneration;

    /// <summary>The root the current dropdown contents came from; a relative
    /// pick only means something against that root, so another root drops it.</summary>
    private string _scannedRoot = "";

    public ModelsViewModel(IStatusSink? statusSink = null)
    {
        _statusSink = statusSink;
        PropertyChanged += OnPropertyChanged;
    }

    private readonly IStatusSink? _statusSink;

    /// <summary>The view assigns these; the view model never touches a
    /// StorageProvider itself, which keeps every browse path testable.</summary>
    public Func<string?, Task<string?>>? BrowseFolder { get; set; }

    public Func<string?, Task<string?>>? BrowseFile { get; set; }

    /// <summary>How often a running migration is polled. Tests shorten it.</summary>
    public TimeSpan PollInterval { get; set; } = TimeSpan.FromMilliseconds(700);

    /// <summary>How long typing in the root box waits before an auto-scan.
    /// Tests shorten it; the page's default is a normal "typing finished" beat.</summary>
    public TimeSpan ScanDebounce { get; set; } = TimeSpan.FromMilliseconds(400);

    public ObservableCollection<ModelRoleRow> Roles { get; } = [];

    /// <summary>Every file the last scan returned, in server order.</summary>
    public ObservableCollection<ScannedModelDto> ScanFiles { get; } = [];

    /// <summary>Weights only (<c>is_mmproj == false</c>); a role's model dropdown.</summary>
    public ObservableCollection<ScannedModelDto> ModelCandidates { get; } = [];

    /// <summary>Projectors only; `mmproj: ""` (no projector) stays reachable
    /// through the 清空 button rather than a fake list entry.</summary>
    public ObservableCollection<ScannedModelDto> MmprojCandidates { get; } = [];

    public ObservableCollection<ModelProblemRow> Problems { get; } = [];

    public ObservableCollection<MigrationFileRow> PlanFiles { get; } = [];

    public ObservableCollection<string> PlanErrors { get; } = [];

    public ObservableCollection<string> PlanWarnings { get; } = [];

    public ObservableCollection<BrowseEntryRow> RootEntries { get; } = [];

    [ObservableProperty] private string _settingsPath = "";
    [ObservableProperty] private string _configPath = "";
    [ObservableProperty] private string _rootText = "";
    [ObservableProperty] private string _serverExeText = "";
    [ObservableProperty] private string _commonRootText = "—";
    [ObservableProperty] private string _rootFact = "—";
    [ObservableProperty] private string _serverFact = "—";
    [ObservableProperty] private bool _available;
    [ObservableProperty] private string _reason = "";
    [ObservableProperty] private bool _coreReadOnly;
    [ObservableProperty] private bool _hasProblems;
    [ObservableProperty] private string _problemSummary = "";
    [ObservableProperty] private string _rootEntriesTitle = "";
    [ObservableProperty] private bool _hasRootEntries;
    [ObservableProperty] private string _scanSummaryText = "未扫描；填写根目录后点击扫描";

    [ObservableProperty] private string _statusText = "";
    [ObservableProperty] private string _validationError = "";
    [ObservableProperty] private bool _hasValidationError;
    [ObservableProperty] private bool _isDirty;
    [ObservableProperty] private int _dirtyCount;
    [ObservableProperty] private string _dirtyText = "没有未保存的更改";
    [ObservableProperty] private bool _canSave;
    [ObservableProperty] private bool _isSaving;

    [ObservableProperty] private string _migrationDestText = "";
    [ObservableProperty] private bool _migrationMove;
    [ObservableProperty] private bool _migrationOverwrite;
    [ObservableProperty] private bool _isPlanning;
    [ObservableProperty] private bool _canPlan;
    [ObservableProperty] private bool _hasPlan;
    [ObservableProperty] private bool _planOk;
    [ObservableProperty] private string _planSummary = "";
    [ObservableProperty] private bool _hasPlanErrors;
    [ObservableProperty] private bool _hasPlanWarnings;
    [ObservableProperty] private bool _canStartMigration;

    [ObservableProperty] private bool _hasJob;
    [ObservableProperty] private bool _isMigrating;
    [ObservableProperty] private string _jobStatusText = "";
    [ObservableProperty] private string _jobProgressText = "";
    [ObservableProperty] private string _jobCurrent = "";
    [ObservableProperty] private double _jobPercent;

    [ObservableProperty] private bool _migrationConfirmOpen;
    [ObservableProperty] private string _migrationConfirmText = "";

    public bool HasStatus => !string.IsNullOrWhiteSpace(StatusText);

    public bool ShowMigrationConfirm => MigrationConfirmOpen;

    public bool HasReason => !string.IsNullOrWhiteSpace(Reason);

    /// <summary>Which directory a scan would walk. An absolute RootText wins;
    /// otherwise the saved state root is used so a freshly loaded page can
    /// auto-scan before the user has typed anything.</summary>
    public string ResolvedScanRoot
    {
        get
        {
            var typed = RootText.Trim();
            if (Path.IsPathFullyQualified(typed)) return typed;
            var saved = _loaded?.Root?.Trim() ?? "";
            return Path.IsPathFullyQualified(saved) ? saved : "";
        }
    }

    public void Attach(ICoreClient client) => _client = client;

    public async Task FocusAsync(string? id)
    {
        if (_loaded is null) await LoadAsync();
    }

    public async Task RefreshAsync()
    {
        if (IsDirty)
        {
            StatusText = "";
            Error = "有未保存的更改；先保存或撤销，再刷新。";
            return;
        }
        await LoadAsync();
    }

    public static string FormatBytes(long bytes)
    {
        if (bytes < 1024) return $"{bytes} B";
        if (bytes < 1024 * 1024) return $"{bytes / 1024.0:0.0} KB";
        return $"{bytes / (1024.0 * 1024.0):0.0} MB";
    }
}
