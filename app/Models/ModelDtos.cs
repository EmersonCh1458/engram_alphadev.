using System.Text.Json.Serialization;

namespace Engram.App.Models;

/// <summary>
/// The models page wire contract. Every member is positional and relies on
/// <see cref="Services.CoreClient.WireOptions"/> (snake_case) exactly like the
/// rest of <c>Dtos.cs</c>; the page deliberately has its own endpoints instead
/// of riding along on the settings document.
/// </summary>
public sealed record ModelRoleDto(
    string Name,
    bool Required,
    string? Path,
    string? Mmproj,
    string Source,
    bool Exists,
    bool MmprojExists,
    long SizeBytes);

public sealed record ModelProblemDto(
    string Id,
    string Level,
    string Message,
    string? Role);

public sealed record ModelStateDto(
    string SettingsPath,
    string ConfigPath,
    bool Available,
    string Reason,
    string? Root,
    bool RootExists,
    string? CommonRoot,
    string? ServerExe,
    bool ServerExists,
    List<ModelRoleDto> Roles,
    List<ModelProblemDto> Problems,
    bool ReadOnly);

/// <summary>One `key / before / after` triple from a save. Values are free-form
/// JSON, so they stay an opaque element here; the page only counts them.</summary>
public sealed record ModelChangeDto(
    string Key,
    System.Text.Json.JsonElement? Before,
    System.Text.Json.JsonElement? After);

public sealed record ModelsSaveResultDto(
    ModelStateDto State,
    List<ModelChangeDto> Changes,
    bool ReadOnly);

public sealed record BrowseEntryDto(
    string Name,
    string Path,
    bool IsDir,
    long SizeBytes);

public sealed record BrowseResultDto(
    string Path,
    string Parent,
    List<string> Roots,
    List<BrowseEntryDto> Entries);

/// <summary>
/// One file under a scanned model root. <c>RelPath</c> is forward-slash and
/// relative to the scanned root, so saving it as a role path keeps the settings
/// document portable; <c>Path</c> is absolute and only for display.
/// </summary>
public sealed record ScannedModelDto(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("rel_path")] string RelPath,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("size_bytes")] long SizeBytes,
    [property: JsonPropertyName("is_mmproj")] bool IsMmproj);

public sealed record ModelsScanDto(
    [property: JsonPropertyName("root")] string Root,
    [property: JsonPropertyName("truncated")] bool Truncated,
    [property: JsonPropertyName("files")] List<ScannedModelDto> Files);

public sealed record MigrationFileDto(
    string Role,
    string Kind,
    string Source,
    string Target,
    string Tail,
    long Size,
    string Action);

public sealed record MigrationPlanDto(
    string DestRoot,
    string? CurrentRoot,
    List<MigrationFileDto> Files,
    List<string> Errors,
    List<string> Warnings,
    long TotalBytes,
    long SkipBytes,
    long? FreeBytes,
    bool Ok);

/// <summary>A migration job is the pollable half of a start response. The
/// report is plan-shaped JSON of what actually happened, kept opaque.</summary>
public sealed record MigrationJobDto(
    string JobId,
    string Status,
    bool Move,
    string DestRoot,
    string? CurrentRoot,
    int FilesTotal,
    int FilesDone,
    long BytesTotal,
    long BytesDone,
    string? Current,
    string? StartedAt,
    string? FinishedAt,
    string? Error,
    System.Text.Json.JsonElement? Report);

/// <summary>Dry run answers `{ok, dry_run, plan}`; a real start answers
/// `{ok, job, plan}`. Missing members deserialize to their defaults.</summary>
public sealed record MigrationStartDto(
    bool Ok,
    MigrationPlanDto? Plan = null,
    MigrationJobDto? Job = null,
    bool DryRun = false);

public sealed record MigrationStatusDto(
    bool Ok,
    MigrationJobDto? Job,
    ModelStateDto? State);
