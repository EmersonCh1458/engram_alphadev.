using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.Tests;

/// <summary>A socket-free <see cref="ICoreClient"/> for lifecycle and settings
/// tests. Unused calls throw so a test never silently exercises the wire.</summary>
internal sealed class FakeCoreClient : ICoreClient
{
    public static readonly CoreInfo DefaultCore = new(
        "test",
        "1",
        "C:\\tmp\\engram",
        "C:\\tmp\\engram\\engram.db",
        0,
        3,
        new Dictionary<string, int>(),
        ReadOnly: false);

    public static readonly SettingsDto DefaultSettings = new(
        1,
        new RecallSettings(800, 6),
        new CaptureSettings(true, true),
        new SleepSettings("manual", 500),
        new PublishSettings(null),
        new AppearanceSettings("dark", "compact", "full"),
        new AdvancedSettings(false));

    public static SettingsEnvelope DefaultEnvelope() =>
        new(DefaultSettings, DefaultSettings, "C:\\tmp\\engram\\settings.json");

    public Func<CancellationToken, Task<CoreInfo>>? GetCoreHandler { get; set; }

    public Func<CancellationToken, Task<SettingsEnvelope>>? GetSettingsHandler { get; set; }

    public int GetCoreCalls { get; private set; }

    public int GetSettingsCalls { get; private set; }

    public SettingsDto? SavedSettings { get; private set; }

    public bool Disposed { get; private set; }

    public string BaseUrl => "http://127.0.0.1:1";

    public Task<CoreInfo> GetCoreAsync(CancellationToken ct = default)
    {
        GetCoreCalls++;
        return GetCoreHandler?.Invoke(ct) ?? Task.FromResult(DefaultCore);
    }

    public Task<SettingsEnvelope> GetSettingsAsync(CancellationToken ct = default)
    {
        GetSettingsCalls++;
        return GetSettingsHandler?.Invoke(ct) ?? Task.FromResult(DefaultEnvelope());
    }

    public Task<SettingsSaveResult> SaveSettingsAsync(
        SettingsDto settings, CancellationToken ct = default)
    {
        SavedSettings = settings;
        return Task.FromResult(new SettingsSaveResult(settings, [], true));
    }

    public Task<NodesPage> GetNodesAsync(
        string? query = null, string? type = null, string? status = null,
        string? host = null, bool activeOnly = false, int limit = 100, int offset = 0,
        CancellationToken ct = default) =>
        throw new NotSupportedException("palette search is not part of this fake");

    public string LogTail(int lines = 4) => "";

    public void Dispose() => Disposed = true;
}
