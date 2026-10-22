using System.Text.Json;
using System.Text.Json.Serialization;

namespace Engram.App.Models;

public sealed record CoreInfo(
    string Version,
    string ApiVersion,
    string Home,
    string Db,
    long DbBytes,
    int? SchemaVersion,
    Dictionary<string, int> Counts,
    bool ReadOnly,
    Dictionary<string, int>? ByType = null,
    Dictionary<string, int>? ByStatus = null,
    string? SettingsPath = null,
    int? Port = null);

public sealed record NodeSummary(
    string Id,
    string Type,
    string Status,
    string Title,
    string? Host,
    string? Project,
    string? Scope,
    string? CreatedAt,
    string? UpdatedAt);

public sealed record NodesPage(
    List<NodeSummary> Items,
    int? Total,
    bool HasMore,
    string? Mode,
    int Offset);

public sealed record NodeDto(
    string Id,
    string Type,
    string Status,
    string Title,
    string? Host,
    string? Project,
    string? Scope,
    string? CreatedAt,
    string? UpdatedAt,
    JsonElement? Body,
    string? PersonaMode,
    string? ContentHash = null);

public sealed record EvidenceDto(
    string Id,
    string EpisodeId,
    string Quote,
    string? CreatedAt);

public sealed record EdgeDto(
    [property: JsonPropertyName("rel")] string? Relation,
    string? Src,
    string? Dst,
    string? Note,
    string? Direction = null);

public sealed record NodeDetail(
    NodeDto Node,
    List<EvidenceDto> Evidence,
    List<EdgeDto> EdgesIn,
    List<EdgeDto> EdgesOut,
    List<string> AllowedStatuses);

public sealed record RecallCardDto(
    string Id,
    string Type,
    string Status,
    double Score,
    double Lexical,
    double Recency,
    JsonElement? Via,
    List<string>? Evidence);

public sealed record RecallPayloadDto(
    string Query,
    string? Host,
    string Text,
    int Tokens,
    int Budget,
    int Dropped,
    bool Anchor,
    int Candidates,
    bool CandidatesTruncated,
    int Neighbors,
    bool ExpansionCapped,
    List<RecallCardDto> Cards);

public sealed record ExplainPayloadDto(
    string Query,
    int CandidateCount,
    int Candidates,
    bool CandidatesTruncated,
    int Neighbors,
    bool ExpansionCapped,
    List<RecallCardDto> Items);

public sealed record EpisodeLineDto(int N, JsonElement Value);

public sealed record EpisodePayloadDto(
    string EpisodeId,
    string? Quote,
    bool Hit,
    List<EpisodeLineDto> Lines,
    int FirstLine,
    int TotalLines,
    bool Truncated);

public sealed record StatsDto(
    string Home,
    string Db,
    int SchemaVersion,
    Dictionary<string, int> Counts,
    Dictionary<string, int> ByType,
    Dictionary<string, int> ByStatus);

public sealed record SleepRunDto(
    string Id,
    string Status,
    string StartedAt,
    string? FinishedAt,
    int Budget = 0,
    JsonElement? Jobs = null,
    JsonElement? Cursor = null);

public sealed record ProposalDto(
    string Id,
    string Kind,
    string Status,
    string? Subject,
    string? RunId,
    double? Confidence,
    string? CreatedAt,
    string? DecidedAt,
    string? DecidedBy,
    JsonElement? Payload,
    JsonElement? Reviewer,
    bool IsDraft = false);

public sealed record ProposalsEnvelope(List<ProposalDto> Items);

public sealed record ProposalDecisionResult(
    string Proposal,
    string Status,
    string Kind,
    JsonElement? Rules);

public sealed record OverviewDto(
    StatsDto Stats,
    FacetsDto? Facets,
    SleepRunDto? LastRun,
    List<ProposalDto>? PendingProposals,
    int PendingProposalCount,
    int PendingPoolCount,
    long DbBytes,
    string Home,
    bool ReadOnly = false);

public sealed record FacetsDto(
    List<string> Types,
    List<string> Statuses,
    List<string> Hosts);

public sealed record FacetsEnvelope(FacetsDto Facets);

public sealed record SettingsDto(
    int Version,
    RecallSettings Recall,
    CaptureSettings Capture,
    SleepSettings Sleep,
    PublishSettings Publish,
    AppearanceSettings Appearance,
    AdvancedSettings Advanced);

public sealed record RecallSettings(int Budget, int Limit);
public sealed record CaptureSettings(bool Enabled, bool Hook);
public sealed record SleepSettings(string Schedule, int Budget);
public sealed record PublishSettings(string? DefaultTarget);
public sealed record AppearanceSettings(string Theme, string Density, string Motion);
public sealed record AdvancedSettings(bool ReadOnly);

public sealed record SettingsEnvelope(
    SettingsDto Settings,
    SettingsDto Defaults,
    string Path);

public sealed record SettingsSaveResult(
    SettingsDto Settings,
    List<SettingsChange> Changes,
    bool Saved);

public sealed record SettingsChange(string Key, object? Before, object? After);
