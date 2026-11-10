using Engram.App.Models;

namespace Engram.App.Services;

/// <summary>
/// The slice of the Core wire contract the shell itself needs: startup state,
/// saved motion preferences, palette search, and a way to read the sidecar's
/// last words when a start fails.
///
/// The page view models still take the concrete <see cref="CoreClient"/>; this
/// interface exists so the shell's lifecycle (single-flight initialize and the
/// liveness monitor) can be driven by a test double that never opens a socket.
/// </summary>
public interface ICoreClient : IDisposable
{
    /// <summary>The loopback root the Core is listening on (never a remote URL).</summary>
    string BaseUrl { get; }

    Task<CoreInfo> GetCoreAsync(CancellationToken ct = default);

    Task<SettingsEnvelope> GetSettingsAsync(CancellationToken ct = default);

    Task<SettingsSaveResult> SaveSettingsAsync(SettingsDto settings, CancellationToken ct = default);

    Task<NodesPage> GetNodesAsync(
        string? query = null, string? type = null, string? status = null,
        string? host = null, bool activeOnly = false, int limit = 100, int offset = 0,
        CancellationToken ct = default);

    // -- local models ----------------------------------------------------
    // Saves take pre-serialized JSON: the page sends only the keys it changed
    // (`paths` is partial per role), so a DTO round-trip would lose the
    // "absent means inherit" distinction the server relies on.
    Task<ModelStateDto> GetModelsAsync(CancellationToken ct = default);

    Task<ModelsSaveResultDto> SaveModelsAsync(string json, CancellationToken ct = default);

    Task<BrowseResultDto> BrowseModelsAsync(string path, CancellationToken ct = default);

    Task<ModelsScanDto> ScanModelsAsync(string root, CancellationToken ct = default);

    Task<MigrationStartDto> PlanMigrationAsync(string json, CancellationToken ct = default);

    Task<MigrationStartDto> StartMigrationAsync(string json, CancellationToken ct = default);

    Task<MigrationStatusDto> GetMigrationAsync(string jobId, CancellationToken ct = default);

    string LogTail(int lines = 4);
}
