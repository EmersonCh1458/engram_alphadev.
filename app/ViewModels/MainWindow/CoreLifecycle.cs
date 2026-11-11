using System.Collections.ObjectModel;
using System.Diagnostics;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;
using FluentIcons.Common;

namespace Engram.App.ViewModels;

/// <summary>Core lifecycle: startup handshake, link monitor, reconnect and shutdown.</summary>
public partial class MainWindowViewModel
{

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

    partial void OnShellErrorChanged(string value) => OnPropertyChanged(nameof(HasShellError));
    partial void OnCoreLinkTextChanged(string value) => OnPropertyChanged(nameof(HasCoreLinkText));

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

    [RelayCommand]
    private async Task RetryConnectAsync() => await InitializeAsync();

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
