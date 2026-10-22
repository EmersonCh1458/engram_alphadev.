using System.Text.Json;

namespace Engram.App.Models;

// Persona authoring contract (three steps: create draft -> user activates ->
// publish to a host file). Mirrors engram/serve.py's /api/persona surface; the
// Python core owns the rules, this file only shapes what crosses the wire.

public sealed record PersonaVersionDto(
    int Version,
    string? Hash = null,
    string? Reason = null,
    string? CreatedAt = null);

public sealed record OverlayRowDto(
    string Id,
    string? Name = null,
    string? Status = null);

public sealed record PersonaRowDto(
    string Id,
    string? Host = null,
    string? Status = null,
    string? Mode = null,
    JsonElement? Body = null,
    List<PersonaVersionDto>? Versions = null,
    string? Rendered = null,
    string? EffectiveMode = null,
    int? Version = null,
    JsonElement? Overlay = null,
    string? Error = null);

public sealed record PersonaListDto(
    List<PersonaRowDto> Personas,
    List<OverlayRowDto> Overlays,
    List<string> Modes,
    List<string>? Hosts = null);

public sealed record PersonaPreviewDto(string Text, int Tokens, bool Preview = true);

public sealed record PersonaCreateResult(string Id, string Host, string Status);

public sealed record PersonaEditResult(string Id, string Host, int Version);

public sealed record PersonaActivateResult(string Id, string Host, string Status, int Version);

public sealed record PublishPlanDto(
    string Target,
    bool Changed,
    int Version,
    string Mode,
    string Newline,
    string BlockHash,
    string? BeforeHash = null);

public sealed record PublishPlanEnvelope(
    PublishPlanDto Plan,
    string Before,
    string After,
    bool Truncated = false);

public sealed record PublishApplyDto(
    PublishPlanDto Plan,
    JsonElement? Outcome = null);
