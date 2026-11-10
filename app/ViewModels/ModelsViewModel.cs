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
/// One model role. The server treats a missing `path` as "inherit the
/// config.json template" and `mmproj: ""` as "clear the inherited projector",
/// so the row keeps the effective values it showed at load time and only sends
/// the fields the user actually touched.
/// </summary>
public sealed partial class ModelRoleRow : ObservableObject
{
    private readonly ModelRoleDto _role;
    private readonly Action _changed;
    private readonly ObservableCollection<ScannedModelDto> _modelCandidates;
    private readonly ObservableCollection<ScannedModelDto> _mmprojCandidates;
    private bool _loading = true;
    private bool _syncingSelection;

    public ModelRoleRow(
        ModelRoleDto role,
        Action changed,
        ObservableCollection<ScannedModelDto> modelCandidates,
        ObservableCollection<ScannedModelDto> mmprojCandidates)
    {
        _role = role;
        _changed = changed;
        _modelCandidates = modelCandidates;
        _mmprojCandidates = mmprojCandidates;
        LoadedPath = role.Path ?? "";
        LoadedMmproj = role.Mmproj ?? "";
        _pathText = LoadedPath;
        _mmprojText = LoadedMmproj;
        _loading = false;
        RefreshSelection();
    }

    /// <summary>Scan results shared by every role card: a ComboBox per role
    /// points at the same two observable lists, so one scan feeds all of them.</summary>
    public ObservableCollection<ScannedModelDto> ModelCandidates => _modelCandidates;

    public ObservableCollection<ScannedModelDto> MmprojCandidates => _mmprojCandidates;

    public string Name => _role.Name;

    public bool Required => _role.Required;

    /// <summary>The value the page loaded: an edited row sends `null` for an
    /// emptied path, so "cleared" and "was already empty" must stay apart.</summary>
    public string LoadedPath { get; }

    public string LoadedMmproj { get; }

    public string SourceText => _role.Source switch
    {
        "settings" => "自定义",
        "template" => "模板",
        "default" => "默认",
        _ => _role.Source,
    };

    public string RoleFact => Required ? $"必需 · {SourceText}" : SourceText;

    public string SizeText => ModelsViewModel.FormatBytes(_role.SizeBytes);

    public string PathStateText => LoadedPath.Length == 0
        ? "未设置"
        : _role.Exists ? "存在" : "缺失";

    public IBrush PathStateBrush => LoadedPath.Length == 0
        ? Display.Token("TextFaint", "#6E6A62")
        : _role.Exists ? Display.Token("Ok", "#7FA88F") : Display.Token("Bad", "#D96C5F");

    public string MmprojStateText => LoadedMmproj.Length == 0
        ? "未设置"
        : _role.MmprojExists ? "存在" : "缺失";

    public IBrush MmprojStateBrush => LoadedMmproj.Length == 0
        ? Display.Token("TextFaint", "#6E6A62")
        : _role.MmprojExists ? Display.Token("Ok", "#7FA88F") : Display.Token("Bad", "#D96C5F");

    [ObservableProperty] private string _pathText = "";
    [ObservableProperty] private string _mmprojText = "";

    /// <summary>The picked scan result, or null when the text is empty or names
    /// a file outside the scanned root; the TextBox stays editable, so an
    /// absolute path is still a first-class way to set a role.</summary>
    [ObservableProperty] private ScannedModelDto? _selectedModel;

    /// <summary>Same idea for the projector; `null` means "nothing picked",
    /// while an empty MmprojText keeps its `mmproj: ""` wire meaning.</summary>
    [ObservableProperty] private ScannedModelDto? _selectedMmproj;

    partial void OnPathTextChanged(string value)
    {
        if (_loading) return;
        RefreshSelection();
        _changed();
    }

    partial void OnMmprojTextChanged(string value)
    {
        if (_loading) return;
        RefreshSelection();
        _changed();
    }

    /// <summary>Picking writes the portable `rel_path`; the text change then
    /// runs the normal dirty-tracking path, so a pick is one edit, not a
    /// separate state.</summary>
    partial void OnSelectedModelChanged(ScannedModelDto? value)
    {
        if (_loading || _syncingSelection || value is null) return;
        PathText = value.RelPath;
    }

    partial void OnSelectedMmprojChanged(ScannedModelDto? value)
    {
        if (_loading || _syncingSelection || value is null) return;
        MmprojText = value.RelPath;
    }

    /// <summary>Re-derives both ComboBox selections from the current text.
    /// Never writes the text itself, so it is safe after a scan, a revert or a
    /// reload where the user's input must survive untouched.</summary>
    public void RefreshSelection()
    {
        var model = FindCandidate(_modelCandidates, PathText);
        var projector = FindCandidate(_mmprojCandidates, MmprojText);
        _syncingSelection = true;
        try
        {
            SelectedModel = model;
            SelectedMmproj = projector;
        }
        finally
        {
            _syncingSelection = false;
        }
    }

    private static ScannedModelDto? FindCandidate(
        IEnumerable<ScannedModelDto> candidates, string text)
    {
        var wanted = text.Trim();
        if (wanted.Length == 0) return null;
        foreach (var candidate in candidates)
        {
            // A saved relative path matches RelPath; a manually typed absolute
            // path matches Path, so both stay reflected in the dropdown.
            if (candidate.RelPath == wanted || candidate.Path == wanted) return candidate;
        }
        return null;
    }

    /// <summary>`null` removes this role's override, so the config.json
    /// template (or the default) applies again.</summary>
    [RelayCommand]
    private void ResetPath() => PathText = "";

    /// <summary>`""` is not "unset" on the wire: it explicitly drops a
    /// projector that the template provides.</summary>
    [RelayCommand]
    private void ClearMmproj() => MmprojText = "";
}

/// <summary>A problem reported by the Core for the whole page or one role.</summary>
public sealed class ModelProblemRow
{
    public ModelProblemRow(ModelProblemDto problem)
    {
        Id = problem.Id;
        Level = problem.Level;
        Message = problem.Message;
        Role = problem.Role ?? "";
        IsError = problem.Level == "error";
        IsWarning = !IsError;
        LevelText = IsError ? "错误" : "警告";
        DisplayText = string.IsNullOrWhiteSpace(Role) ? Message : $"{Message}（{Role}）";
        Brush = IsError
            ? Display.Token("Bad", "#D96C5F")
            : Display.Token("Warn", "#D9B26A");
    }

    public string Id { get; }
    public string Level { get; }
    public string Message { get; }
    public string Role { get; }
    public bool IsError { get; }
    public bool IsWarning { get; }
    public string LevelText { get; }
    public string DisplayText { get; }
    public IBrush Brush { get; }
}

/// <summary>One planned file move, flattened for the dry-run list.</summary>
public sealed class MigrationFileRow
{
    public MigrationFileRow(MigrationFileDto file)
    {
        Role = file.Role;
        KindText = file.Kind == "mmproj" ? "投影" : "模型";
        Action = file.Action;
        ActionText = file.Action switch
        {
            "copy" => "复制",
            "skip" => "跳过",
            "conflict" => "冲突",
            _ => file.Action,
        };
        Source = file.Source;
        Target = file.Target;
        SizeText = ModelsViewModel.FormatBytes(file.Size);
        Brush = file.Action switch
        {
            "conflict" => Display.Token("Bad", "#D96C5F"),
            "skip" => Display.Token("Warn", "#D9B26A"),
            _ => Display.Token("Ok", "#7FA88F"),
        };
    }

    public string Role { get; }
    public string KindText { get; }
    public string Action { get; }
    public string ActionText { get; }
    public string Source { get; }
    public string Target { get; }
    public string SizeText { get; }
    public IBrush Brush { get; }

    public string Detail => $"{Role} · {KindText} · {SizeText}";
}

/// <summary>A `.gguf` listed under the current root via /api/models/browse.</summary>
public sealed record BrowseEntryRow(string Name, string SizeText, string Path);

/// <summary>
/// Local model paths and the migration flow, with an explicit save like the
/// settings page. Two wire details shape the implementation: an absent key
/// means "inherit", and `mmproj: ""` means "clear the inherited projector".
/// The page therefore builds a partial payload by hand instead of posting a
/// whole DTO.
/// </summary>
public partial class ModelsViewModel : ObservableObject, IPage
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
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private string _validationError = "";
    [ObservableProperty] private bool _hasValidationError;
    [ObservableProperty] private bool _isDirty;
    [ObservableProperty] private int _dirtyCount;
    [ObservableProperty] private string _dirtyText = "没有未保存的更改";
    [ObservableProperty] private bool _canSave;
    [ObservableProperty] private bool _isSaving;
    [ObservableProperty] private bool _isBusy;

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

    partial void OnRootTextChanged(string value)
    {
        OnPropertyChanged(nameof(ResolvedScanRoot));
        RefreshRootFact();
        ScheduleAutoScan();
    }

    /// <summary>The hint under the root box describes what was *saved*, so a
    /// half-typed directory must not keep claiming the old state.</summary>
    private void RefreshRootFact()
    {
        var typed = RootText.Trim();
        if (typed.Length == 0)
        {
            RootFact = "未设置（继承 config.json 模板）";
            return;
        }
        if (_loaded is null || !typed.Equals((_loaded.Root ?? "").Trim(), StringComparison.OrdinalIgnoreCase))
        {
            RootFact = "保存后按此目录解析相对路径";
            return;
        }
        RootFact = _loaded.RootExists ? "目录存在" : "目录不存在";
    }

    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);

    partial void OnStatusTextChanged(string value) => OnPropertyChanged(nameof(HasStatus));

    partial void OnReasonChanged(string value) => OnPropertyChanged(nameof(HasReason));

    partial void OnMigrationConfirmOpenChanged(bool value)
    {
        OnPropertyChanged(nameof(ShowMigrationConfirm));
        RecomputeActions();
    }

    partial void OnValidationErrorChanged(string value)
    {
        HasValidationError = !string.IsNullOrWhiteSpace(value);
        RecomputeActions();
    }

    partial void OnIsSavingChanged(bool value) => RecomputeActions();

    partial void OnIsBusyChanged(bool value) => RecomputeActions();

    partial void OnIsPlanningChanged(bool value) => RecomputeActions();

    partial void OnPlanOkChanged(bool value) => RecomputeActions();

    partial void OnIsMigratingChanged(bool value) => RecomputeActions();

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

    [RelayCommand]
    public async Task LoadAsync()
    {
        if (_client is null) return;
        try
        {
            var state = await _client.GetModelsAsync();
            ResetPlan();
            ResetJob();
            Apply(state);
            Error = "";
            StatusText = "已加载";
            _statusSink?.SetStatus("模型配置已加载");
            // The dropdowns are useless before the first scan, so seed them
            // from the effective root as soon as the page loads.
            if (ResolvedScanRoot.Length > 0) await ScanAsync();
        }
        catch (Exception ex)
        {
            Error = "加载失败：" + ex.Message;
        }
    }

    [RelayCommand]
    public async Task ReloadAsync() => await LoadAsync();

    /// <summary>Same rule as settings: leaving without saving discards the
    /// edits, and the next visit re-reads the Core.</summary>
    public void Revert()
    {
        if (_loaded is null || !IsDirty) return;
        Apply(_loaded);
        // The dropdowns may still list the root the user typed and then
        // reverted; refill them for the root that is effective again.
        if (ResolvedScanRoot.Length > 0 && !SameRoot(ResolvedScanRoot, _scannedRoot))
        {
            _ = ScanAsync();
        }
    }

    private void Apply(ModelStateDto state)
    {
        _loading = true;
        SettingsPath = state.SettingsPath ?? "";
        ConfigPath = state.ConfigPath ?? "";
        CoreReadOnly = state.ReadOnly;
        Available = state.Available;
        Reason = state.Reason ?? "";
        RootText = state.Root ?? "";
        ServerExeText = state.ServerExe ?? "";
        CommonRootText = string.IsNullOrWhiteSpace(state.CommonRoot) ? "—" : state.CommonRoot;
        RootFact = state.Root is null
            ? "未设置（继承 config.json 模板）"
            : state.RootExists ? "目录存在" : "目录不存在";
        ServerFact = state.ServerExe is null
            ? "未设置（继承 config.json 模板）"
            : state.ServerExists ? "程序存在" : "程序不存在";

        Roles.Clear();
        foreach (var role in state.Roles ?? [])
        {
            Roles.Add(new ModelRoleRow(role, OnRoleChanged, ModelCandidates, MmprojCandidates));
        }

        Problems.Clear();
        foreach (var problem in state.Problems ?? [])
        {
            Problems.Add(new ModelProblemRow(problem));
        }
        HasProblems = Problems.Count > 0;
        ProblemSummary = BuildProblemSummary();

        RootEntries.Clear();
        HasRootEntries = false;
        RootEntriesTitle = "";

        _loaded = state;
        _loading = false;
        Validate();
        UpdateDirty();
    }

    private string BuildProblemSummary()
    {
        var errors = Problems.Count(problem => problem.IsError);
        var warnings = Problems.Count(problem => problem.IsWarning);
        if (errors == 0 && warnings == 0) return "没有发现问题";
        var parts = new List<string>();
        if (errors > 0) parts.Add($"{errors} 个错误");
        if (warnings > 0) parts.Add($"{warnings} 个警告");
        return string.Join(" · ", parts);
    }

    private void OnRoleChanged()
    {
        if (_loading) return;
        Validate();
        UpdateDirty();
    }

    private void OnPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (_loading || e.PropertyName is null) return;
        if (e.PropertyName is nameof(MigrationDestText) or nameof(MigrationMove) or nameof(MigrationOverwrite))
        {
            // A plan belongs to one destination/flags combination; editing any
            // of them makes the dry run stale rather than dirty.
            ResetPlan();
            return;
        }
        if (!FormProperties.Contains(e.PropertyName)) return;
        Validate();
        UpdateDirty();
    }

    private void Validate()
    {
        string? error = null;
        var root = RootText.Trim();
        var server = ServerExeText.Trim();

        if (root.Length > 0 && !Path.IsPathFullyQualified(root))
        {
            error = "模型根目录必须写成绝对路径，例如 C:\\models。";
        }
        else if (server.Length > 0 && !Path.IsPathFullyQualified(server))
        {
            error = "llama-server 程序必须写成绝对路径，例如 C:\\llama\\llama-server.exe。";
        }
        else
        {
            foreach (var row in Roles)
            {
                var path = row.PathText.Trim();
                if (path.Length > 0 && !Path.IsPathFullyQualified(path) && root.Length == 0)
                {
                    error = $"「{row.Name}」的模型路径是相对路径，但没有设置模型根目录。";
                    break;
                }
                var mmproj = row.MmprojText.Trim();
                if (mmproj.Length > 0 && !Path.IsPathFullyQualified(mmproj) && root.Length == 0)
                {
                    error = $"「{row.Name}」的投影文件是相对路径，但没有设置模型根目录。";
                    break;
                }
            }
        }

        ValidationError = error ?? "";
    }

    private void UpdateDirty()
    {
        if (_loaded is null)
        {
            IsDirty = false;
            DirtyCount = 0;
            DirtyText = "没有未保存的更改";
            RecomputeActions();
            return;
        }

        var changes = 0;
        if (RootText.Trim() != (_loaded.Root ?? "")) changes++;
        if (ServerExeText.Trim() != (_loaded.ServerExe ?? "")) changes++;
        foreach (var row in Roles)
        {
            if (row.PathText.Trim() != row.LoadedPath) changes++;
            if (row.MmprojText.Trim() != row.LoadedMmproj) changes++;
        }

        IsDirty = changes > 0;
        DirtyCount = changes;
        DirtyText = changes == 0 ? "没有未保存的更改" : $"未保存的更改 · {changes} 项";
        RecomputeActions();
    }

    private void RecomputeActions()
    {
        CanSave = _loaded is not null && !CoreReadOnly && IsDirty &&
                  !HasValidationError && !IsSaving && !IsBusy;
        CanPlan = _loaded is not null && !CoreReadOnly && !IsBusy && !IsPlanning &&
                  !IsMigrating && Path.IsPathFullyQualified(MigrationDestText.Trim());
        CanStartMigration = CanPlan && HasPlan && PlanOk && !MigrationConfirmOpen &&
                            !IsSaving;
    }

    // -- save ----------------------------------------------------------

    /// <summary>Only touched keys are present. `root`/`server_exe` become
    /// `null` when emptied (inherit), while a cleared role path is sent as
    /// `null` and a cleared projector as `""` (the server distinguishes them).</summary>
    internal Dictionary<string, object?> BuildPayload()
    {
        var payload = new Dictionary<string, object?>();
        if (_loaded is null) return payload;

        var root = RootText.Trim();
        if (root != (_loaded.Root ?? ""))
        {
            payload["root"] = root.Length == 0 ? null : root;
        }
        var server = ServerExeText.Trim();
        if (server != (_loaded.ServerExe ?? ""))
        {
            payload["server_exe"] = server.Length == 0 ? null : server;
        }

        var paths = new Dictionary<string, object?>();
        foreach (var row in Roles)
        {
            var entry = new Dictionary<string, object?>();
            var path = row.PathText.Trim();
            if (path != row.LoadedPath)
            {
                entry["path"] = path.Length == 0 ? null : path;
            }
            var mmproj = row.MmprojText.Trim();
            if (mmproj != row.LoadedMmproj)
            {
                entry["mmproj"] = mmproj;
            }
            if (entry.Count > 0) paths[row.Name] = entry;
        }
        if (paths.Count > 0) payload["paths"] = paths;
        return payload;
    }

    [RelayCommand]
    public async Task SaveAsync()
    {
        if (_client is null || _loaded is null) return;
        if (CoreReadOnly)
        {
            Error = "Core 处于只读模式，模型配置不可写。";
            return;
        }

        Validate();
        if (HasValidationError)
        {
            StatusText = "";
            return;
        }

        var payload = BuildPayload();
        if (payload.Count == 0)
        {
            StatusText = "没有变化";
            return;
        }

        var json = JsonSerializer.Serialize(payload, CoreClient.WireOptions);
        IsSaving = true;
        Error = "";
        try
        {
            var result = await _client.SaveModelsAsync(json);
            if (result.State is { } saved) Apply(saved);
            StatusText = result.Changes is { Count: > 0 }
                ? $"已保存 · {result.Changes.Count} 项更改"
                : "已保存";
            _statusSink?.SetStatus(StatusText);
        }
        catch (Exception ex)
        {
            // Keep the edits: a rejected save must not look like a successful
            // one, and the user needs to fix the field the Core complained about.
            Error = "保存失败：" + ex.Message;
            _statusSink?.SetStatus("模型配置保存失败");
        }
        finally
        {
            IsSaving = false;
        }
    }

    // -- browse --------------------------------------------------------

    private async Task PickFolderIntoAsync(Action<string> assign, string? start)
    {
        if (BrowseFolder is null) return;
        try
        {
            var picked = await BrowseFolder(start);
            if (!string.IsNullOrWhiteSpace(picked)) assign(picked);
        }
        catch (Exception ex)
        {
            Error = "浏览目录失败：" + ex.Message;
        }
    }

    private async Task PickFileIntoAsync(Action<string> assign, string? start)
    {
        if (BrowseFile is null) return;
        try
        {
            var picked = await BrowseFile(start);
            if (!string.IsNullOrWhiteSpace(picked)) assign(picked);
        }
        catch (Exception ex)
        {
            Error = "浏览文件失败：" + ex.Message;
        }
    }

    [RelayCommand]
    private async Task BrowseRootAsync() =>
        await PickFolderIntoAsync(picked => RootText = picked, RootText.Trim());

    [RelayCommand]
    private async Task BrowseServerExeAsync() =>
        await PickFileIntoAsync(picked => ServerExeText = picked, ServerExeText.Trim());

    [RelayCommand]
    private async Task BrowseMigrationDestAsync() =>
        await PickFolderIntoAsync(picked => MigrationDestText = picked, MigrationDestText.Trim());

    [RelayCommand]
    private async Task BrowseRolePathAsync(ModelRoleRow? row)
    {
        if (row is null) return;
        await PickFileIntoAsync(picked => row.PathText = picked, row.PathText.Trim());
    }

    [RelayCommand]
    private async Task BrowseRoleMmprojAsync(ModelRoleRow? row)
    {
        if (row is null) return;
        await PickFileIntoAsync(picked => row.MmprojText = picked, row.MmprojText.Trim());
    }

    /// <summary>Lists the `.gguf` files under the current root. The browse
    /// endpoint is read-only, so it stays available in read-only mode.</summary>
    [RelayCommand]
    private async Task RefreshRootEntriesAsync()
    {
        if (_client is null) return;
        var root = RootText.Trim();
        if (root.Length == 0 || !Path.IsPathFullyQualified(root))
        {
            Error = "先填写绝对模型根目录，再查看其中的 .gguf。";
            return;
        }
        try
        {
            var result = await _client.BrowseModelsAsync(root);
            RootEntries.Clear();
            foreach (var entry in result.Entries ?? [])
            {
                if (entry.IsDir) continue;
                RootEntries.Add(new BrowseEntryRow(entry.Name, FormatBytes(entry.SizeBytes), entry.Path));
            }
            RootEntriesTitle = RootEntries.Count == 0
                ? $"{result.Path} · 没有 .gguf 文件"
                : $"{result.Path} · {RootEntries.Count} 个 .gguf";
            HasRootEntries = RootEntries.Count > 0;
            Error = "";
        }
        catch (Exception ex)
        {
            Error = "读取目录失败：" + ex.Message;
        }
    }

    // -- scan ----------------------------------------------------------

    /// <summary>Walks the resolved root on the Core and feeds the role
    /// dropdowns. It only reads, so it stays available in read-only mode; a
    /// newer scan cancels the one in flight and stale answers are dropped.</summary>
    [RelayCommand]
    public async Task ScanAsync()
    {
        if (_client is null || _loading || IsBusy) return;
        var root = ResolvedScanRoot;
        if (root.Length == 0)
        {
            Error = "先填写或选择模型根目录。";
            return;
        }

        var generation = ++_scanGeneration;
        _scanCts?.Cancel();
        var cts = new CancellationTokenSource();
        _scanCts = cts;
        // Stale survivors from another root would resolve relative paths under
        // the wrong directory, so drop them before asking for fresh ones.
        if (!SameRoot(root, _scannedRoot)) ClearScanResults();
        try
        {
            var result = await _client.ScanModelsAsync(root, cts.Token);
            if (generation != _scanGeneration || cts.IsCancellationRequested) return;
            ApplyScan(result);
            Error = "";
        }
        catch (OperationCanceledException)
        {
            // Superseded by a newer scan; that one owns the dropdowns.
        }
        catch (Exception ex)
        {
            // A same-root failure keeps the previous candidates, so a transient
            // error does not wipe what the user was about to pick; a scan of a
            // different root already dropped the stale ones above.
            if (generation == _scanGeneration) Error = "扫描失败：" + ex.Message;
        }
        finally
        {
            if (ReferenceEquals(_scanCts, cts)) _scanCts = null;
            cts.Dispose();
        }
    }

    private void ApplyScan(ModelsScanDto result)
    {
        _scannedRoot = (result.Root ?? "").Trim();
        ScanFiles.Clear();
        ModelCandidates.Clear();
        MmprojCandidates.Clear();
        foreach (var file in result.Files ?? [])
        {
            ScanFiles.Add(file);
            if (file.IsMmproj) MmprojCandidates.Add(file);
            else ModelCandidates.Add(file);
        }
        foreach (var row in Roles) row.RefreshSelection();
        var summary = $"扫描到 {ModelCandidates.Count} 个模型 · {MmprojCandidates.Count} 个投影";
        ScanSummaryText = result.Truncated ? summary + "（结果已截断）" : summary;
    }

    /// <summary>Drops results that belong to a different root. The role text is
    /// untouched, so a manual absolute path survives a scan of another root.</summary>
    private void ClearScanResults()
    {
        ScanFiles.Clear();
        ModelCandidates.Clear();
        MmprojCandidates.Clear();
        _scannedRoot = "";
        ScanSummaryText = "未扫描；填写根目录后点击扫描";
        foreach (var row in Roles) row.RefreshSelection();
    }

    private static bool SameRoot(string left, string right) =>
        string.Equals(
            left.Trim().TrimEnd('\\', '/'),
            right.Trim().TrimEnd('\\', '/'),
            StringComparison.OrdinalIgnoreCase);

    /// <summary>Reacting to every keystroke would scan `C:\`, `C:\m`, …; wait
    /// one beat and only scan something that can be an absolute directory. A
    /// bad path still comes back as a soft Error — RootText is never rewritten.</summary>
    private void ScheduleAutoScan()
    {
        if (_client is null || _loading || IsSaving || IsBusy) return;
        var generation = ++_autoScanGeneration;
        if (!Path.IsPathFullyQualified(RootText.Trim())) return;
        _ = DebounceAutoScanAsync(generation);
    }

    private async Task DebounceAutoScanAsync(int generation)
    {
        // DispatcherTimer never ticks under the headless test pump (same reason
        // the palette hide uses a task delay), so the beat is a plain delay
        // marshalled back to the UI thread.
        await Task.Delay(ScanDebounce).ConfigureAwait(false);
        Dispatcher.UIThread.Post(() =>
        {
            if (generation != _autoScanGeneration) return;
            if (_client is null || _loading || IsSaving || IsBusy) return;
            if (!Path.IsPathFullyQualified(RootText.Trim())) return;
            _ = ScanAsync();
        });
    }

    // -- migration -----------------------------------------------------

    private Dictionary<string, object?> MigrationPayload(bool dryRun) => new()
    {
        ["to"] = MigrationDestText.Trim(),
        ["move"] = MigrationMove,
        ["overwrite"] = MigrationOverwrite,
        ["dry_run"] = dryRun,
    };

    [RelayCommand]
    public async Task PreviewMigrationAsync()
    {
        if (_client is null) return;
        var dest = MigrationDestText.Trim();
        if (dest.Length == 0 || !Path.IsPathFullyQualified(dest))
        {
            Error = "迁移目标必须是绝对路径。";
            return;
        }

        IsPlanning = true;
        Error = "";
        try
        {
            var json = JsonSerializer.Serialize(MigrationPayload(dryRun: true), CoreClient.WireOptions);
            var result = await _client.PlanMigrationAsync(json);
            ApplyPlan(result.Plan);
            if (result.Plan is null)
            {
                Error = "Core 没有返回迁移计划。";
            }
            else if (!result.Plan.Ok)
            {
                StatusText = "计划有问题，修正后再迁移";
            }
            else
            {
                StatusText = "计划已生成";
            }
        }
        catch (Exception ex)
        {
            ApplyPlan(null);
            Error = "预览失败：" + ex.Message;
        }
        finally
        {
            IsPlanning = false;
        }
    }

    private void ApplyPlan(MigrationPlanDto? plan)
    {
        PlanFiles.Clear();
        PlanErrors.Clear();
        PlanWarnings.Clear();
        if (plan is null)
        {
            HasPlan = false;
            PlanOk = false;
            PlanSummary = "";
            HasPlanErrors = false;
            HasPlanWarnings = false;
            RecomputeActions();
            return;
        }

        foreach (var file in plan.Files ?? [])
        {
            PlanFiles.Add(new MigrationFileRow(file));
        }
        foreach (var error in plan.Errors ?? []) PlanErrors.Add(error);
        foreach (var warning in plan.Warnings ?? []) PlanWarnings.Add(warning);

        HasPlan = true;
        _planTotalBytes = plan.TotalBytes;
        PlanOk = plan.Ok && PlanErrors.Count == 0;
        HasPlanErrors = PlanErrors.Count > 0;
        HasPlanWarnings = PlanWarnings.Count > 0;
        PlanSummary = $"{PlanFiles.Count} 个文件 · 合计 {FormatBytes(plan.TotalBytes)}" +
                      $" · 可跳过 {FormatBytes(plan.SkipBytes)}" +
                      $" · 目标剩余 {(plan.FreeBytes is null ? "未知" : FormatBytes(plan.FreeBytes.Value))}";
        RecomputeActions();
    }

    private void ResetPlan()
    {
        PlanFiles.Clear();
        PlanErrors.Clear();
        PlanWarnings.Clear();
        HasPlan = false;
        _planTotalBytes = 0;
        PlanOk = false;
        PlanSummary = "";
        HasPlanErrors = false;
        HasPlanWarnings = false;
        RecomputeActions();
    }

    private void ResetJob()
    {
        HasJob = false;
        IsMigrating = false;
        JobStatusText = "";
        JobProgressText = "";
        JobCurrent = "";
        JobPercent = 0;
        RecomputeActions();
    }

    /// <summary>Inline confirmation, matching the sleep page: the app has no
    /// modal dialog vocabulary.</summary>
    [RelayCommand]
    public void RequestMigration()
    {
        if (!CanStartMigration) return;
        var dest = MigrationDestText.Trim();
        var move = MigrationMove ? "源文件会被移动（删除源）。" : "源文件保留，只复制。";
        MigrationConfirmText =
            $"把 {PlanFiles.Count} 个文件（{FormatBytes(_planTotalBytes)}）迁移到 {dest}？{move}";
        MigrationConfirmOpen = true;
    }

    [RelayCommand]
    public async Task ConfirmMigrationAsync()
    {
        if (_client is null || !MigrationConfirmOpen) return;
        var payload = MigrationPayload(dryRun: false);
        IsBusy = true;
        Error = "";
        try
        {
            var result = await _client.StartMigrationAsync(
                JsonSerializer.Serialize(payload, CoreClient.WireOptions));
            if (result.Job is null)
            {
                Error = "Core 没有返回迁移任务。";
                return;
            }
            MigrationConfirmOpen = false;
            ApplyJob(result.Job);
            await PollMigrationAsync(result.Job.JobId);
        }
        catch (Exception ex)
        {
            Error = "迁移失败：" + ex.Message;
            IsMigrating = false;
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private void CancelMigration() => MigrationConfirmOpen = false;

    private async Task PollMigrationAsync(string jobId)
    {
        if (_client is null) return;
        while (true)
        {
            await Task.Delay(PollInterval);
            MigrationStatusDto status;
            try
            {
                status = await _client.GetMigrationAsync(jobId);
            }
            catch (Exception ex)
            {
                Error = "查询迁移进度失败：" + ex.Message;
                IsMigrating = false;
                return;
            }

            if (status.Job is not null) ApplyJob(status.Job);
            var jobStatus = status.Job?.Status ?? "";

            if (jobStatus == "done")
            {
                if (status.State is not null) Apply(status.State);
                IsMigrating = false;
                StatusText = "迁移完成";
                _statusSink?.SetStatus("模型迁移完成");
                return;
            }
            if (jobStatus == "failed")
            {
                Error = "迁移失败：" + (status.Job?.Error ?? "未知原因");
                IsMigrating = false;
                return;
            }
        }
    }

    private void ApplyJob(MigrationJobDto job)
    {
        HasJob = true;
        IsMigrating = job.Status == "running";
        JobStatusText = job.Status switch
        {
            "running" => "迁移中",
            "done" => "已完成",
            "failed" => "失败",
            _ => job.Status,
        };
        JobProgressText =
            $"{job.FilesDone}/{job.FilesTotal} 个文件 · {FormatBytes(job.BytesDone)} / {FormatBytes(job.BytesTotal)}" +
            (job.Move ? " · 移动" : " · 复制");
        JobCurrent = job.Current ?? "";
        JobPercent = job.BytesTotal > 0
            ? Math.Clamp(job.BytesDone * 100.0 / job.BytesTotal, 0, 100)
            : job.FilesTotal > 0
                ? Math.Clamp(job.FilesDone * 100.0 / job.FilesTotal, 0, 100)
                : 0;
        RecomputeActions();
    }

    public static string FormatBytes(long bytes)
    {
        if (bytes < 1024) return $"{bytes} B";
        if (bytes < 1024 * 1024) return $"{bytes / 1024.0:0.0} KB";
        return $"{bytes / (1024.0 * 1024.0):0.0} MB";
    }
}
