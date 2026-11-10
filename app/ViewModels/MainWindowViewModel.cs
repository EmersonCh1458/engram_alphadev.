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

    [ObservableProperty]
    private object? _currentPage;

    [ObservableProperty]
    private string _shellError = "";

    [ObservableProperty]
    private string _statusMessage = "就绪";

    public void SetStatus(string message) =>
        StatusMessage = string.IsNullOrWhiteSpace(message) ? "就绪" : message;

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

    public static string FormatBytes(long bytes) =>
        bytes >= 1024 * 1024 ? $"{bytes / 1024.0 / 1024.0:0.0} MB" : $"{bytes / 1024.0:0} KB";
}
