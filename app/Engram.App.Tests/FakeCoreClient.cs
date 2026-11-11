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

    public static readonly ModelStateDto DefaultModels = new(
        "C:\\tmp\\engram\\settings.json",
        "C:\\tmp\\engram\\config.json",
        true,
        "",
        "C:\\models",
        true,
        "C:\\models",
        "C:\\llama\\llama-server.exe",
        true,
        [
            new ModelRoleDto(
                "primary", true, "C:\\models\\primary.gguf",
                "C:\\models\\primary-mmproj.gguf", "template", true, true, 4_000_000_000),
            new ModelRoleDto("secondary", false, null, null, "default", false, false, 0),
        ],
        [],
        false);

    public static MigrationPlanDto EmptyPlan(bool ok = true) => new(
        "D:\\models", "C:\\models", [], [], [], 0, 0, 10_000_000_000, ok);

    public Func<CancellationToken, Task<CoreInfo>>? GetCoreHandler { get; set; }

    public Func<CancellationToken, Task<SettingsEnvelope>>? GetSettingsHandler { get; set; }

    // -- models ----------------------------------------------------------
    public Func<CancellationToken, Task<ModelStateDto>>? GetModelsHandler { get; set; }

    public Func<string, CancellationToken, Task<ModelsSaveResultDto>>? SaveModelsHandler { get; set; }

    public Func<string, CancellationToken, Task<BrowseResultDto>>? BrowseModelsHandler { get; set; }

    public Func<string, CancellationToken, Task<ModelsScanDto>>? ScanModelsHandler { get; set; }

    public Func<string, CancellationToken, Task<MigrationStartDto>>? PlanMigrationHandler { get; set; }

    public Func<string, CancellationToken, Task<MigrationStartDto>>? StartMigrationHandler { get; set; }

    public Func<string, CancellationToken, Task<MigrationStatusDto>>? GetMigrationHandler { get; set; }

    public int GetCoreCalls { get; private set; }

    public int GetSettingsCalls { get; private set; }

    public int GetModelsCalls { get; private set; }

    public int SaveModelsCalls { get; private set; }

    public int BrowseModelsCalls { get; private set; }

    public int ScanModelsCalls { get; private set; }

    public int PlanMigrationCalls { get; private set; }

    public int StartMigrationCalls { get; private set; }

    public int GetMigrationCalls { get; private set; }

    public string? SavedModelsJson { get; private set; }

    public string? PlannedMigrationJson { get; private set; }

    public string? StartedMigrationJson { get; private set; }

    public string? BrowsedPath { get; private set; }

    public string? ScannedRoot { get; private set; }

    public List<string> PolledJobIds { get; } = [];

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

    public Task<ModelStateDto> GetModelsAsync(CancellationToken ct = default)
    {
        GetModelsCalls++;
        return GetModelsHandler?.Invoke(ct) ?? Task.FromResult(DefaultModels);
    }

    public Task<ModelsSaveResultDto> SaveModelsAsync(string json, CancellationToken ct = default)
    {
        SaveModelsCalls++;
        SavedModelsJson = json;
        return SaveModelsHandler?.Invoke(json, ct)
               ?? Task.FromResult(new ModelsSaveResultDto(DefaultModels, [], true));
    }

    public Task<BrowseResultDto> BrowseModelsAsync(string path, CancellationToken ct = default)
    {
        BrowseModelsCalls++;
        BrowsedPath = path;
        return BrowseModelsHandler?.Invoke(path, ct)
               ?? Task.FromResult(new BrowseResultDto(path, "", ["C:\\"], []));
    }

    public Task<ModelsScanDto> ScanModelsAsync(string root, CancellationToken ct = default)
    {
        ScanModelsCalls++;
        ScannedRoot = root;
        return ScanModelsHandler?.Invoke(root, ct)
               ?? Task.FromResult(new ModelsScanDto(root, false, []));
    }

    /// <summary>A scan file whose absolute path is derived from the root, so a
    /// test only spells the portable part.</summary>
    public static ScannedModelDto ScannedFile(
        string root, string relPath, bool mmproj = false, long sizeBytes = 1_000_000)
    {
        var name = relPath[(relPath.LastIndexOf('/') + 1)..];
        var path = root.TrimEnd('\\', '/') + "\\" + relPath.Replace('/', '\\');
        return new ScannedModelDto(path, relPath, name, sizeBytes, mmproj);
    }

    /// <summary>A full scan answer built from `(rel_path, is_mmproj)` pairs.</summary>
    public static ModelsScanDto CannedScan(
        string root, params (string RelPath, bool Mmproj)[] files) =>
        new(root, false, files.Select(file => ScannedFile(root, file.RelPath, file.Mmproj)).ToList());

    public Task<MigrationStartDto> PlanMigrationAsync(string json, CancellationToken ct = default)
    {
        PlanMigrationCalls++;
        PlannedMigrationJson = json;
        return PlanMigrationHandler?.Invoke(json, ct)
               ?? Task.FromResult(new MigrationStartDto(true, EmptyPlan(), null, true));
    }

    public Task<MigrationStartDto> StartMigrationAsync(string json, CancellationToken ct = default)
    {
        StartMigrationCalls++;
        StartedMigrationJson = json;
        return StartMigrationHandler?.Invoke(json, ct)
               ?? Task.FromResult(new MigrationStartDto(true, EmptyPlan(), RunningJob("job-1"), false));
    }

    public Task<MigrationStatusDto> GetMigrationAsync(string jobId, CancellationToken ct = default)
    {
        GetMigrationCalls++;
        PolledJobIds.Add(jobId);
        return GetMigrationHandler?.Invoke(jobId, ct)
               ?? Task.FromResult(new MigrationStatusDto(true, DoneJob("job-1"), DefaultModels));
    }

    public static MigrationJobDto RunningJob(string jobId) => new(
        jobId, "running", false, "D:\\models", "C:\\models", 2, 1, 1000, 500, "primary.gguf",
        "2026-01-01T00:00:00Z", null, null, null);

    public static MigrationJobDto DoneJob(string jobId) => new(
        jobId, "done", false, "D:\\models", "C:\\models", 2, 2, 1000, 1000, null,
        "2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z", null, null);

    public string LogTail(int lines = 4) => "";

    public void Dispose() => Disposed = true;
}
