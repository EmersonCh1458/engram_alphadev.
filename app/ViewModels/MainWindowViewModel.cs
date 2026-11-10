using System.Collections.ObjectModel;
using System.Diagnostics;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;
using FluentIcons.Common;

namespace Engram.App.ViewModels;

public partial class MainWindowViewModel : ObservableObject, IDisposable, INavigator, IStatusSink
{
    private readonly OverviewViewModel _overview;
    private readonly MemoryViewModel _memory;
    private readonly SettingsViewModel _settings;
    private readonly RecallViewModel _recall;
    private readonly SleepViewModel _sleep;
    private readonly PersonaViewModel _persona;
    private readonly HostsViewModel _hosts;
    private readonly ModelsViewModel _models;
    private readonly NavItem _sleepNav;

    private readonly CancellationTokenSource _lifetimeCts = new();
    private readonly NavigationHistory _history = new();
    private readonly SemaphoreSlim _initGate = new(1, 1);
    private readonly Func<CancellationToken, Task<ICoreClient>> _launchCore;
    private ICoreClient? _core;
    private CoreLinkMonitor? _linkMonitor;
    private CancellationTokenSource? _paletteCts;
    private bool _navigatingHistory;
    private int _paletteSeq;

    /// <summary>
    /// Raised when the selected page has finished its focus/scroll work, which
    /// happens after it has data. The shell fades on this signal instead of on
    /// `CurrentPage`, which fires while the page is still a skeleton.
    /// </summary>
    public event EventHandler? PageReady;

    public MainWindowViewModel() : this(LaunchCoreAsync)
    {
    }

    /// <summary>
    /// Test seam: the shell's lifecycle (single-flight initialize and the
    /// liveness monitor) can run against a double that never starts Python.
    /// Production keeps using the parameterless constructor above.
    /// </summary>
    internal MainWindowViewModel(Func<CancellationToken, Task<ICoreClient>> launchCore)
    {
        _launchCore = launchCore;
        _overview = new OverviewViewModel(this, this);
        _memory = new MemoryViewModel(this, this);
        _settings = new SettingsViewModel(this);

        _recall = new RecallViewModel(this, this);
        _settings.Saved += _recall.ApplySettings;
        _settings.Saved += saved => ThemeBootstrap.Remember(saved.Appearance?.Theme);
        _sleep = new SleepViewModel(this, this);
        // Authoring lives here: create draft -> activate -> publish, with the
        // render preview and the diff of what a publish would write beside it.
        _persona = new PersonaViewModel(this, this);
        // Read-only matrix + on-demand doctor: installing writes the host's own
        // global config, so the app hands over the command instead of running it.
        _hosts = new HostsViewModel(this, this);
        // Local model paths + migration: the page owns its own endpoints, so it
        // takes only the page plumbing, never the settings document.
        _models = new ModelsViewModel(this);

        var work = new[]
        {
            new NavItem("overview", "总览", Icon.Home),
            new NavItem("recall", "召回", Icon.Search),
            new NavItem("memory", "记忆", Icon.Library),
        };
        _sleepNav = new NavItem("sleep", "睡眠", Icon.WeatherMoon);
        var curate = new[]
        {
            _sleepNav,
            new NavItem("persona", "人格", Icon.People),
        };
        var system = new[]
        {
            new NavItem("hosts", "接入", Icon.Globe),
            new NavItem("models", "模型", Icon.Storage),
            new NavItem("settings", "设置", Icon.Settings),
        };

        NavGroups =
        [
            new NavGroup("工作台", work),
            new NavGroup("整理", curate),
            new NavGroup("系统", system),
        ];
        NavItems = work.Concat(curate).Concat(system).ToArray();

        var startPage = Environment.GetEnvironmentVariable("ENGRAM_START_PAGE");
        var initial = NavItems.FirstOrDefault(item => item.Key == startPage) ?? NavItems[0];
        SelectedNav = initial;
        CurrentPage = PageFor(initial.Key);
        _overview.PendingCountChanged += UpdatePendingCount;
        _sleep.PendingCountChanged += UpdatePendingCount;
    }

    private static async Task<ICoreClient> LaunchCoreAsync(CancellationToken ct) =>
        await CoreProcess.StartAsync(ct);

    public IReadOnlyList<NavGroup> NavGroups { get; }
    public IReadOnlyList<NavItem> NavItems { get; }

    [ObservableProperty]
    private NavItem? _selectedNav;

    [ObservableProperty]
    private object? _currentPage;

    [ObservableProperty]
    private bool _isConnected;

    [ObservableProperty]
    private string _connectionText = "正在连接 Core…";

    /// <summary>True while the liveness probe can reach the sidecar.</summary>
    [ObservableProperty]
    private bool _isCoreAlive;

    /// <summary>Transient link warning shown beside the connection fact.</summary>
    [ObservableProperty]
    private string _coreLinkText = "";

    [ObservableProperty]
    private string _coreSummary = "";

    [ObservableProperty]
    private string _shellError = "";

    [ObservableProperty]
    private string _statusMessage = "就绪";

    [ObservableProperty]
    private bool _hasPending;

    [ObservableProperty]
    private string _pendingText = "待裁决";

    [ObservableProperty]
    private bool _paletteOpen;

    [ObservableProperty]
    private string _paletteQuery = "";

    [ObservableProperty]
    private PaletteItem? _paletteSelected;

    [ObservableProperty]
    private string _paletteStatus = "";

    public string CoreVersion { get; private set; } = "";
    public string CoreApiVersion { get; private set; } = "";
    public int SchemaVersion { get; private set; }
    public string CoreHome { get; private set; } = "";
    public string CoreDb { get; private set; } = "";
    public string DbBytesText { get; private set; } = "";

    public bool HasShellError => !string.IsNullOrWhiteSpace(ShellError);
    public bool HasCoreLinkText => !string.IsNullOrWhiteSpace(CoreLinkText);
    public bool CanGoBack => _history.CanGoBack;
    public bool CanGoForward => _history.CanGoForward;
    public string PageTitle => SelectedNav?.Label ?? "Engram";
    public string WindowTitle => $"Engram — {PageTitle}";

    private NavigationEntry CurrentEntry =>
        new(SelectedNav?.Key ?? "overview", CurrentTargetId);

    private string? CurrentTargetId => CurrentPage switch
    {
        MemoryViewModel memory => memory.Selected?.Id,
        SleepViewModel sleep => sleep.Selected?.Id,
        _ => null,
    };

    public ObservableCollection<PaletteItem> PaletteResults { get; } = [];

    partial void OnSelectedNavChanged(NavItem? value)
    {
        foreach (var item in NavItems)
        {
            item.IsSelected = ReferenceEquals(item, value);
        }
        OnPropertyChanged(nameof(PageTitle));
        OnPropertyChanged(nameof(WindowTitle));
    }

    partial void OnShellErrorChanged(string value) => OnPropertyChanged(nameof(HasShellError));
    partial void OnCoreLinkTextChanged(string value) => OnPropertyChanged(nameof(HasCoreLinkText));

    partial void OnPaletteQueryChanged(string value) => QueuePaletteRefresh();

    public async Task InitializeAsync()
    {
        // Single-flight: double-clicking the banner or a nav-triggered
        // initialize must not start a second sidecar and let the older request
        // overwrite newer state. A concurrent caller returns immediately; the
        // winner owns the whole start/attach/focus sequence.
        if (!await _initGate.WaitAsync(0))
        {
            CoreProcess.Trace("viewmodel: init skipped (already running)");
            return;
        }

        try
        {
            await InitializeCoreAsync();
        }
        finally
        {
            _initGate.Release();
        }
    }

    private async Task InitializeCoreAsync()
    {
        CoreProcess.Trace("viewmodel: init enter");
        StopLinkMonitor();
        IsCoreAlive = false;
        CoreLinkText = "";
        SetStatus("正在连接 Core…");
        ShellError = "";
        var ct = _lifetimeCts.Token;
        try
        {
            _core?.Dispose();
            _core = null;

            _core = await _launchCore(ct);
            var core = await GetCoreWithRetryAsync(_core, ct);
            CoreVersion = core.Version;
            CoreApiVersion = core.ApiVersion;
            SchemaVersion = core.SchemaVersion ?? 0;
            CoreHome = core.Home;
            CoreDb = core.Db;
            DbBytesText = FormatBytes(core.DbBytes);
            CoreSummary = $"Core {core.Version} · api {core.ApiVersion} · schema {SchemaVersion} · {DbBytesText}";

            // Pages take the concrete client; a lifecycle test double has no
            // page wiring, so the shell only attaches when it owns the process.
            if (_core is CoreProcess process) AttachPages(process.Client);
            _settings.SetCoreInfo(core);
            // Read the saved motion preference before the first page is shown,
            // so a reduced-motion startup never paints one animated frame.
            await ApplySavedAppearanceAsync(_core);
            IsConnected = true;
            IsCoreAlive = true;
            ConnectionText = "本地 · 已连接";
            SetStatus("就绪");

            await FocusPageAsync(SelectedNav ?? NavItems[0], null);
            StartLinkMonitor();
        }
        catch (Exception ex)
        {
            // Read the sidecar's own words before the process is disposed: a
            // failed Core start is otherwise an opaque one-liner.
            var tail = _core?.LogTail() ?? "";
            _core?.Dispose();
            _core = null;
            IsConnected = false;
            IsCoreAlive = false;
            CoreLinkText = "";
            ConnectionText = "Core 未连接";
            ShellError = FriendlyCoreError(ex, tail);
            _overview.MarkUnavailable("Core 未连接 · 等待重试");
            SetStatus("Core 启动失败");
        }
    }

    /// <summary>
    /// A freshly started Core can answer 503 for a moment while its database
    /// migrates. Retrying briefly turns that startup race into "connecting"
    /// instead of a full-width failure banner on every cold launch.
    /// </summary>
    private static async Task<CoreInfo> GetCoreWithRetryAsync(ICoreClient core, CancellationToken ct)
    {
        for (var attempt = 1; ; attempt++)
        {
            try
            {
                return await core.GetCoreAsync(ct);
            }
            catch (Exception) when (attempt < 9 && !ct.IsCancellationRequested)
            {
                await Task.Delay(TimeSpan.FromMilliseconds(250), ct);
            }
        }
    }

    private static string FriendlyCoreError(Exception ex, string logTail = "")
    {
        var message = ex.Message.Trim().TrimEnd('。', '.');
        if (message.Length > 240) message = message[..240] + "…";
        if (!string.IsNullOrWhiteSpace(logTail)) message += " · Core 输出：" + logTail;
        if (message.Length > 520) message = message[..520] + "…";
        return "无法启动本地 Core：" + message +
               "。确认 Python 与 `python -m engram serve --print-endpoint` 可用，然后重试。";
    }

    private void StartLinkMonitor()
    {
        if (_linkMonitor is not null) return;
        var monitor = new CoreLinkMonitor(() => _core, ReconnectCoreAsync);
        monitor.StateChanged += OnCoreLinkStateChanged;
        _linkMonitor = monitor;
        monitor.Start();
    }

    private void StopLinkMonitor()
    {
        if (_linkMonitor is null) return;
        _linkMonitor.StateChanged -= OnCoreLinkStateChanged;
        _linkMonitor.Dispose();
        _linkMonitor = null;
    }

    private void OnCoreLinkStateChanged(CoreLinkState state)
    {
        switch (state)
        {
            case CoreLinkState.Connected:
                IsCoreAlive = true;
                IsConnected = true;
                CoreLinkText = "";
                ConnectionText = "本地 · 已连接";
                SetStatus("与 Core 的连接已恢复");
                break;
            case CoreLinkState.Disconnected:
            case CoreLinkState.Reconnecting:
                IsCoreAlive = false;
                IsConnected = false;
                CoreLinkText = "Core 连接中断 · 正在重连…";
                ConnectionText = "本地 · 重连中";
                SetStatus("正在重连 Core…");
                break;
        }
    }

    /// <summary>One bounded reconnect attempt run by the monitor; it shares the
    /// single-flight gate with the connection banner and nav triggers.</summary>
    private async Task<bool> ReconnectCoreAsync(CancellationToken ct)
    {
        if (ct.IsCancellationRequested || _lifetimeCts.IsCancellationRequested) return false;
        await InitializeAsync();
        return IsConnected && _core is not null;
    }

    private static async Task ApplySavedAppearanceAsync(ICoreClient client)
    {
        try
        {
            var envelope = await client.GetSettingsAsync();
            var appearance = envelope.Settings.Appearance;
            MotionSettings.Apply(appearance?.Motion);
            // The window already painted from the local seed; this is the
            // authoritative value, and re-seeds it for the next cold start.
            ThemeBootstrap.Remember(appearance?.Theme);
        }
        catch
        {
            // Motion/theme are preferences; failing to read them must not block.
        }
    }

    private void AttachPages(CoreClient client)
    {
        _overview.Attach(client);
        _recall.Attach(client);
        _memory.Attach(client);
        _sleep.Attach(client);
        _settings.Attach(client);
        _persona.Attach(client);
        _hosts.Attach(client);
        _models.Attach(client);
    }

    private object PageFor(string key) => key switch
    {
        "recall" => _recall,
        "memory" => _memory,
        "sleep" => _sleep,
        "persona" => _persona,
        "hosts" => _hosts,
        "models" => _models,
        "settings" => _settings,
        _ => _overview,
    };

    private async Task FocusPageAsync(NavItem nav, string? id)
    {
        if (SelectedNav != nav) SelectedNav = nav;
        var page = PageFor(nav.Key);
        if (!ReferenceEquals(CurrentPage, page))
        {
            // Theme/motion are previewed live on the settings page. Leaving
            // without saving discards the preview (DESIGN §6), exactly like the
            // other unsaved fields.
            if (CurrentPage is SettingsViewModel settingsLeaving) settingsLeaving.Revert();
            if (CurrentPage is ModelsViewModel modelsLeaving) modelsLeaving.Revert();
            CurrentPage = page;
        }
        if (page is IPage focusable)
        {
            await focusable.FocusAsync(id);
        }
        PageReady?.Invoke(this, EventArgs.Empty);
    }

    [RelayCommand]
    private async Task SelectNavAsync(NavItem? item)
    {
        if (item is null) return;
        await NavigateAsync(item.Key, null);
    }

    public async Task NavigateAsync(string pageKey, string? id = null)
    {
        var nav = NavItems.FirstOrDefault(item => item.Key == pageKey);
        if (nav is null) return;
        var target = new NavigationEntry(nav.Key, id);
        if (!_navigatingHistory)
        {
            var current = CurrentEntry;
            if (current != target) _history.Record(current);
        }
        await FocusPageAsync(nav, id);
        UpdateHistoryState();
    }

    [RelayCommand]
    private async Task GoBackAsync()
    {
        if (!_history.CanGoBack) return;
        var target = _history.GoBack(CurrentEntry);
        if (target is null) return;
        var nav = NavItems.FirstOrDefault(item => item.Key == target.PageKey);
        if (nav is null)
        {
            UpdateHistoryState();
            return;
        }
        _navigatingHistory = true;
        try
        {
            await FocusPageAsync(nav, target.TargetId);
            SetStatus($"已返回 · {nav.Label}");
        }
        finally
        {
            _navigatingHistory = false;
            UpdateHistoryState();
        }
    }

    [RelayCommand]
    private async Task GoForwardAsync()
    {
        if (!_history.CanGoForward) return;
        var target = _history.GoForward(CurrentEntry);
        if (target is null) return;
        var nav = NavItems.FirstOrDefault(item => item.Key == target.PageKey);
        if (nav is null)
        {
            UpdateHistoryState();
            return;
        }
        _navigatingHistory = true;
        try
        {
            await FocusPageAsync(nav, target.TargetId);
            SetStatus($"已前进 · {nav.Label}");
        }
        finally
        {
            _navigatingHistory = false;
            UpdateHistoryState();
        }
    }

    private void UpdateHistoryState()
    {
        OnPropertyChanged(nameof(CanGoBack));
        OnPropertyChanged(nameof(CanGoForward));
    }

    [RelayCommand]
    private async Task RefreshCurrentAsync()
    {
        if (CurrentPage is IPage page)
        {
            await page.RefreshAsync();
            SetStatus("已刷新 · " + PageTitle);
        }
    }

    [RelayCommand]
    private async Task RetryConnectAsync() => await InitializeAsync();

    [RelayCommand]
    private async Task OpenSleepAsync() => await NavigateAsync("sleep");

    public void SetStatus(string message) =>
        StatusMessage = string.IsNullOrWhiteSpace(message) ? "就绪" : message;

    private void UpdatePendingCount(int count)
    {
        _sleepNav.Badge = Math.Max(0, count);
        PendingText = count > 0 ? $"待裁决 {count}" : "待裁决";
        HasPending = count > 0;
    }

    // -- command palette ---------------------------------------------------

    [RelayCommand]
    private void TogglePalette()
    {
        if (PaletteOpen)
        {
            PaletteOpen = false;
            return;
        }
        PaletteQuery = "";
        QueuePaletteRefresh();
        PaletteOpen = true;
    }

    [RelayCommand]
    private void ClosePalette() => PaletteOpen = false;

    [RelayCommand]
    private async Task RunPaletteAsync()
    {
        var item = PaletteSelected ?? PaletteResults.FirstOrDefault();
        if (item is null) return;
        PaletteOpen = false;
        if (item.Action is not null)
        {
            await item.Action();
            return;
        }
        if (!string.IsNullOrWhiteSpace(item.Key))
        {
            await NavigateAsync(item.Key, item.Id);
        }
    }

    [RelayCommand]
    private void OpenDataFolder()
    {
        if (string.IsNullOrWhiteSpace(CoreHome) || !Directory.Exists(CoreHome))
        {
            SetStatus("数据目录尚未就绪");
            return;
        }
        try
        {
            Process.Start(new ProcessStartInfo("explorer.exe", CoreHome) { UseShellExecute = true });
            SetStatus("已打开数据目录");
        }
        catch (Exception ex)
        {
            SetStatus("打开数据目录失败：" + ex.Message);
        }
    }

    [RelayCommand]
    private void OpenWebConsole()
    {
        var url = _core?.BaseUrl;
        if (string.IsNullOrWhiteSpace(url))
        {
            SetStatus("Core 尚未连接");
            return;
        }
        try
        {
            Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            SetStatus("已在浏览器打开 Web 控制台");
        }
        catch (Exception ex)
        {
            SetStatus("打开 Web 控制台失败：" + ex.Message);
        }
    }

    [RelayCommand]
    private async Task OpenDiagnosticsAsync() => await NavigateAsync("settings");

    [RelayCommand]
    private void About() => SetStatus($"Engram {CoreVersion} · 本地优先的记忆库");

    public void MovePaletteSelection(int delta)
    {
        if (PaletteResults.Count == 0) return;
        var index = PaletteSelected is null ? -1 : PaletteResults.IndexOf(PaletteSelected);
        index = Math.Clamp(index + delta, 0, PaletteResults.Count - 1);
        PaletteSelected = PaletteResults[index];
    }

    private void QueuePaletteRefresh()
    {
        _paletteCts?.Cancel();
        var cts = new CancellationTokenSource();
        _paletteCts = cts;
        var seq = ++_paletteSeq;
        _ = RefreshPaletteAsync(seq, cts.Token);
    }

    private async Task RefreshPaletteAsync(int seq, CancellationToken token)
    {
        var query = PaletteQuery.Trim();
        List<PaletteItem> items;
        string status = "";
        try
        {
            if (query.Length > 0)
            {
                await Task.Delay(220, token);
            }

            items = BuildStaticPaletteItems(query);

            if (query.Length > 0 && _core is not null)
            {
                try
                {
                    var page = await _core.GetNodesAsync(query, limit: 6, ct: token);
                    foreach (var node in page.Items)
                    {
                        items.Add(new PaletteItem(
                            "记忆",
                            node.Title,
                            $"{node.Type} · {node.Status}",
                            Icon.Library,
                            "memory",
                            node.Id));
                    }
                }
                catch (OperationCanceledException)
                {
                    return;
                }
                catch (Exception ex)
                {
                    status = "记忆搜索失败：" + ex.Message;
                }
            }

            if (token.IsCancellationRequested || seq != _paletteSeq) return;

            PaletteResults.Clear();
            foreach (var item in items) PaletteResults.Add(item);
            PaletteSelected = PaletteResults.FirstOrDefault();
            PaletteStatus = status.Length > 0
                ? status
                : (PaletteResults.Count == 0 ? "没有匹配项" : "");
        }
        catch (OperationCanceledException)
        {
            // A newer keystroke owns the list.
        }
    }

    private List<PaletteItem> BuildStaticPaletteItems(string query)
    {
        var items = new List<PaletteItem>();
        foreach (var nav in NavItems)
        {
            if (Matches(nav.Label, query))
            {
                items.Add(new PaletteItem("页面", nav.Label, "跳转", nav.Icon, nav.Key));
            }
        }

        if (CanGoBack)
        {
            AddAction(items, "后退", "Alt+←", Icon.ArrowLeft, GoBackAsync, query);
        }
        if (CanGoForward)
        {
            AddAction(items, "前进", "Alt+→", Icon.ArrowRight, GoForwardAsync, query);
        }

        AddAction(items, "刷新当前页", "F5", Icon.ArrowClockwise, RefreshCurrentAsync, query);
        AddAction(items, "打开数据目录", "诊断", Icon.Folder, () =>
        {
            OpenDataFolder();
            return Task.CompletedTask;
        }, query);
        if (Matches("设置 诊断", query))
        {
            items.Add(new PaletteItem("动作", "设置 · 诊断", "Core 信息", Icon.Settings, "settings"));
        }
        return items;
    }

    private static void AddAction(
        List<PaletteItem> items,
        string label,
        string hint,
        Icon icon,
        Func<Task> action,
        string query)
    {
        if (Matches(label, query))
        {
            items.Add(new PaletteItem("动作", label, hint, icon, action: action));
        }
    }

    private static bool Matches(string text, string query) =>
        query.Length == 0 || text.Contains(query, StringComparison.OrdinalIgnoreCase);

    public static string FormatBytes(long bytes) =>
        bytes >= 1024 * 1024 ? $"{bytes / 1024.0 / 1024.0:0.0} MB" : $"{bytes / 1024.0:0} KB";

    /// <summary>The sidecar must die with the window; otherwise every launch
    /// leaves an `engram serve` process holding a port and a WAL lock.</summary>
    public void Dispose()
    {
        StopLinkMonitor();
        _lifetimeCts.Cancel();
        _paletteCts?.Cancel();
        _core?.Dispose();
        _core = null;
        IsCoreAlive = false;
        _lifetimeCts.Dispose();
    }
}
