using System.Text;
using System.Text.Json;
using Engram.App.Models;

namespace Engram.App.Services;

/// <summary>The console API is the app's only contract with the Python core.</summary>
public sealed class CoreClient : ICoreClient
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };

    /// <summary>The wire options, exposed so contract tests deserialize exactly
    /// the way the app does instead of guessing at a second policy.</summary>
    public static JsonSerializerOptions WireOptions => JsonOptions;

    private readonly HttpClient _http;

    public CoreClient(string baseUrl, string token)
        : this(baseUrl, token, new HttpClient { Timeout = TimeSpan.FromSeconds(30) })
    {
    }

    /// <summary>Test seam: a headless test can answer the wire without a socket
    /// while keeping the production serialization and error handling.</summary>
    internal CoreClient(string baseUrl, string token, HttpMessageHandler handler)
        : this(baseUrl, token, new HttpClient(handler, disposeHandler: false)
        {
            Timeout = TimeSpan.FromSeconds(30),
        })
    {
    }

    private CoreClient(string baseUrl, string token, HttpClient http)
    {
        BaseUrl = baseUrl.TrimEnd('/');
        _http = http;
        _http.BaseAddress = new Uri(BaseUrl + "/");
        _http.DefaultRequestHeaders.Add("X-Engram-Token", token);
        _http.DefaultRequestHeaders.Add("Accept", "application/json");
    }

    public string BaseUrl { get; }

    public async Task<CoreInfo> GetCoreAsync(CancellationToken ct = default) =>
        await GetAsync<CoreInfo>("/api/core", ct).ConfigureAwait(false);

    public async Task<OverviewDto> GetOverviewAsync(CancellationToken ct = default) =>
        await GetAsync<OverviewDto>("/api/overview", ct).ConfigureAwait(false);

    public async Task<NodesPage> GetNodesAsync(
        string? query = null, string? type = null, string? status = null,
        string? host = null, bool activeOnly = false, int limit = 100, int offset = 0,
        CancellationToken ct = default)
    {
        var parts = new List<string> { $"limit={limit}", $"offset={offset}" };
        if (!string.IsNullOrWhiteSpace(query)) parts.Add("q=" + Uri.EscapeDataString(query));
        if (!string.IsNullOrWhiteSpace(type)) parts.Add("type=" + Uri.EscapeDataString(type));
        if (!string.IsNullOrWhiteSpace(status)) parts.Add("status=" + Uri.EscapeDataString(status));
        if (!string.IsNullOrWhiteSpace(host)) parts.Add("host=" + Uri.EscapeDataString(host));
        if (activeOnly) parts.Add("active_only=1");
        return await GetAsync<NodesPage>("/api/nodes?" + string.Join("&", parts), ct).ConfigureAwait(false);
    }

    public async Task<FacetsDto> GetFacetsAsync(CancellationToken ct = default) =>
        (await GetAsync<FacetsEnvelope>("/api/facets", ct).ConfigureAwait(false)).Facets;

    public async Task<NodeDetail> GetNodeAsync(string id, CancellationToken ct = default) =>
        await GetAsync<NodeDetail>($"/api/node/{Uri.EscapeDataString(id)}", ct).ConfigureAwait(false);

    public async Task<RecallPayloadDto> GetRecallAsync(
        string query, int budget = 800, int limit = 6, string? host = null,
        CancellationToken ct = default)
    {
        var path = $"/api/recall?q={Uri.EscapeDataString(query)}&budget={budget}&limit={limit}";
        if (!string.IsNullOrWhiteSpace(host)) path += "&host=" + Uri.EscapeDataString(host);
        return await GetAsync<RecallPayloadDto>(path, ct).ConfigureAwait(false);
    }

    public async Task<ExplainPayloadDto> GetExplainAsync(
        string query, int limit = 20, CancellationToken ct = default) =>
        await GetAsync<ExplainPayloadDto>(
            $"/api/explain?q={Uri.EscapeDataString(query)}&limit={limit}", ct).ConfigureAwait(false);

    public async Task<EpisodePayloadDto> GetEpisodeAsync(
        string episodeId, string? quote = null, CancellationToken ct = default)
    {
        var path = $"/api/episode/{Uri.EscapeDataString(episodeId)}";
        if (!string.IsNullOrWhiteSpace(quote)) path += "?quote=" + Uri.EscapeDataString(quote);
        return await GetAsync<EpisodePayloadDto>(path, ct).ConfigureAwait(false);
    }

    public async Task<ProposalsEnvelope> GetProposalsAsync(
        string? status = null, int limit = 100, CancellationToken ct = default)
    {
        var path = $"/api/proposals?limit={limit}";
        if (!string.IsNullOrWhiteSpace(status)) path += "&status=" + Uri.EscapeDataString(status);
        return await GetAsync<ProposalsEnvelope>(path, ct).ConfigureAwait(false);
    }

    public async Task<ProposalDto> GetProposalAsync(string id, CancellationToken ct = default) =>
        await GetAsync<ProposalDto>($"/api/proposal/{Uri.EscapeDataString(id)}", ct).ConfigureAwait(false);

    public async Task<ProposalDecisionResult> DecideProposalAsync(
        string id, bool approve, CancellationToken ct = default) =>
        await PostAsync<ProposalDecisionResult>(
            $"/api/proposal/{Uri.EscapeDataString(id)}/decide", new { approve }, ct).ConfigureAwait(false);

    public async Task<SettingsEnvelope> GetSettingsAsync(CancellationToken ct = default) =>
        await GetAsync<SettingsEnvelope>("/api/settings", ct).ConfigureAwait(false);

    public async Task<SettingsSaveResult> SaveSettingsAsync(SettingsDto settings, CancellationToken ct = default) =>
        await PostAsync<SettingsSaveResult>("/api/settings", new { settings }, ct).ConfigureAwait(false);

    // -- local models ------------------------------------------------------
    public async Task<ModelStateDto> GetModelsAsync(CancellationToken ct = default) =>
        await GetAsync<ModelStateDto>("/api/models", ct).ConfigureAwait(false);

    /// <summary>Partial update: only the keys present in <paramref name="json"/>
    /// are written, so the page can send one changed role without restating
    /// every inherited path.</summary>
    public async Task<ModelsSaveResultDto> SaveModelsAsync(string json, CancellationToken ct = default)
    {
        using var document = await PostRawAsync<JsonDocument>("/api/models", json, ct).ConfigureAwait(false);
        return ParseSaveResult(document.RootElement);
    }

    /// <summary>`POST /api/models` answers one flat object: the effective state,
    /// `read_only`, and the changed keys. The page works with them split, so
    /// this is the single place that knows the flat wire shape.</summary>
    public static ModelsSaveResultDto ParseSaveResult(JsonElement root)
    {
        var state = JsonSerializer.Deserialize<ModelStateDto>(root.GetRawText(), JsonOptions)
                    ?? throw new InvalidOperationException("Core 返回的模型配置无法解析");
        var changes = root.TryGetProperty("changes", out var raw) && raw.ValueKind == JsonValueKind.Array
            ? raw.Deserialize<List<ModelChangeDto>>(JsonOptions) ?? []
            : [];
        var readOnly = root.TryGetProperty("read_only", out var flag) && flag.ValueKind == JsonValueKind.True;
        return new ModelsSaveResultDto(state, changes, readOnly);
    }

    public async Task<BrowseResultDto> BrowseModelsAsync(string path, CancellationToken ct = default) =>
        await GetAsync<BrowseResultDto>(
            "/api/models/browse?path=" + Uri.EscapeDataString(path), ct).ConfigureAwait(false);

    /// <summary>Lists the .gguf / mmproj files under one directory. The server
    /// walks the tree (bounded depth) so the page never has to enumerate the
    /// filesystem itself; answers are capped and flagged via `truncated`.</summary>
    public async Task<ModelsScanDto> ScanModelsAsync(string root, CancellationToken ct = default) =>
        await GetAsync<ModelsScanDto>(
            "/api/models/scan?root=" + Uri.EscapeDataString(root), ct).ConfigureAwait(false);

    public async Task<MigrationStartDto> PlanMigrationAsync(string json, CancellationToken ct = default) =>
        await PostRawAsync<MigrationStartDto>("/api/models/migrate", json, ct).ConfigureAwait(false);

    public async Task<MigrationStartDto> StartMigrationAsync(string json, CancellationToken ct = default) =>
        await PostRawAsync<MigrationStartDto>("/api/models/migrate", json, ct).ConfigureAwait(false);

    public async Task<MigrationStatusDto> GetMigrationAsync(
        string jobId, CancellationToken ct = default) =>
        await GetAsync<MigrationStatusDto>(
            "/api/models/migrate/" + Uri.EscapeDataString(jobId), ct).ConfigureAwait(false);

// -- persona authoring -------------------------------------------------
// -- hosts -------------------------------------------------------------
    public async Task<HostsDto> GetHostsAsync(CancellationToken ct = default) =>
        await GetAsync<HostsDto>("/api/hosts", ct).ConfigureAwait(false);

    /// <summary>Read-only integration check. Writes nothing; `deep` only adds a
    /// real MCP handshake to the probe.</summary>
    public async Task<DoctorDto> DoctorAsync(string host, bool deep = false, CancellationToken ct = default) =>
        await PostAsync<DoctorDto>("/api/doctor", new { host, deep }, ct).ConfigureAwait(false);

    public async Task<PersonaListDto> GetPersonaAsync(CancellationToken ct = default) =>
        await GetAsync<PersonaListDto>("/api/persona", ct).ConfigureAwait(false);

    public async Task<PersonaCreateResult> CreatePersonaAsync(
        string host, string name, string role, CancellationToken ct = default) =>
        await PostAsync<PersonaCreateResult>(
            "/api/persona", new { host, name, role }, ct).ConfigureAwait(false);

    public async Task<PersonaEditResult> SavePersonaAsync(
        string host, object body, string reason = "desktop edit", CancellationToken ct = default) =>
        await PostAsync<PersonaEditResult>(
            $"/api/persona/{Uri.EscapeDataString(host)}", new { body, reason }, ct).ConfigureAwait(false);

    /// <summary>Render a body without saving it. Same validators as a real save.</summary>
    public async Task<PersonaPreviewDto> PreviewPersonaAsync(
        string host, object body, string mode = "work", CancellationToken ct = default) =>
        await PostAsync<PersonaPreviewDto>(
            "/api/persona/preview", new { host, mode, body }, ct).ConfigureAwait(false);

    public async Task<PersonaActivateResult> ActivatePersonaAsync(
        string host, CancellationToken ct = default) =>
        await PostAsync<PersonaActivateResult>(
            $"/api/persona/{Uri.EscapeDataString(host)}/activate", new { }, ct).ConfigureAwait(false);

    public async Task<PersonaActivateResult> RetirePersonaAsync(
        string host, string reason = "desktop retire", CancellationToken ct = default) =>
        await PostAsync<PersonaActivateResult>(
            $"/api/persona/{Uri.EscapeDataString(host)}/retire", new { reason }, ct).ConfigureAwait(false);

    public async Task<PersonaActivateResult> RestorePersonaAsync(
        string host, CancellationToken ct = default) =>
        await PostAsync<PersonaActivateResult>(
            $"/api/persona/{Uri.EscapeDataString(host)}/restore", new { }, ct).ConfigureAwait(false);

    public async Task<PublishPlanEnvelope> GetPublishPlanAsync(
        string host, string? target = null, CancellationToken ct = default)
    {
        var path = $"/api/publish/plan?host={Uri.EscapeDataString(host)}";
        if (!string.IsNullOrWhiteSpace(target)) path += "&target=" + Uri.EscapeDataString(target);
        return await GetAsync<PublishPlanEnvelope>(path, ct).ConfigureAwait(false);
    }

    public async Task<PublishApplyDto> ApplyPublishAsync(
        string host, string? target = null, CancellationToken ct = default) =>
        await PostAsync<PublishApplyDto>(
            "/api/publish/apply",
            new { host, target = string.IsNullOrWhiteSpace(target) ? null : target }, ct).ConfigureAwait(false);

    public async Task<T> GetAsync<T>(string path, CancellationToken ct = default)
    {
        using var response = await _http.GetAsync(path, ct).ConfigureAwait(false);
        return await ReadAsync<T>(response).ConfigureAwait(false);
    }

    public async Task<T> PostAsync<T>(string path, object body, CancellationToken ct = default)
    {
        // `PostAsJsonAsync` may choose chunked transfer encoding, which the
        // local console deliberately does not support (it reads Content-Length
        // only). Serialize first so every write carries a known length.
        var json = JsonSerializer.Serialize(body, JsonOptions);
        return await PostRawAsync<T>(path, json, ct).ConfigureAwait(false);
    }

    private async Task<T> PostRawAsync<T>(string path, string json, CancellationToken ct = default)
    {
        using var content = new StringContent(json, Encoding.UTF8, "application/json");
        using var response = await _http.PostAsync(path, content, ct).ConfigureAwait(false);
        return await ReadAsync<T>(response).ConfigureAwait(false);
    }

    private static async Task<T> ReadAsync<T>(HttpResponseMessage response)
    {
        var raw = await response.Content.ReadAsStringAsync().ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
        {
            string message = raw;
            try
            {
                using var doc = JsonDocument.Parse(raw);
                if (doc.RootElement.TryGetProperty("error", out var error)) message = error.GetString() ?? raw;
            }
            catch (JsonException) { /* keep the raw body */ }
            throw new InvalidOperationException($"{(int)response.StatusCode} {message}".Trim());
        }
        var value = JsonSerializer.Deserialize<T>(raw, JsonOptions);
        return value ?? throw new InvalidOperationException("Core 返回了空响应");
    }

    /// <summary>A bare wire client owns no process, so it has no sidecar log.</summary>
    public string LogTail(int lines = 4) => "";

    public void Dispose() => _http.Dispose();
}
