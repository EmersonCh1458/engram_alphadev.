using System.Collections.ObjectModel;
using Avalonia.Media;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record HostOption(string Value, string Label)
{
    public override string ToString() => Label;
}

public sealed record LimitOption(int Value, string Label)
{
    public override string ToString() => Label;
}

public sealed record RecallCardVm(
    string Id,
    string ShortId,
    string Title,
    string TypeLabel,
    IBrush TypeBrush,
    string Status,
    IBrush StatusBrush,
    string ViaLabel,
    string UpdatedText,
    string LexicalText,
    string RecencyText,
    string ScoreText,
    double LexicalWidth,
    double RecencyWidth,
    double ScoreWidth,
    string EvidenceText);

public sealed record ExplainRow(
    string Id,
    string ShortId,
    string TypeLabel,
    string ScoreText,
    string LexicalText,
    string RecencyText,
    string ViaLabel);

public partial class RecallViewModel : ObservableObject, IPage
{
    private readonly INavigator? _navigator;
    private readonly IStatusSink? _statusSink;
    private CoreClient? _client;
    private int _runSeq;
    private int _explainSeq;
    private CancellationTokenSource? _explainCts;
    private bool _hostsLoaded;
    private bool _settingsLoaded;
    private bool _debugRan;
    private string _lastQuery = "";

    public RecallViewModel(INavigator? navigator = null, IStatusSink? statusSink = null)
    {
        _navigator = navigator;
        _statusSink = statusSink;
        Hosts.Add(new HostOption("", "不注入 persona"));
        SelectedHost = Hosts[0];
        SelectedLimit = Limits.First(option => option.Value == 6);
    }

    public ObservableCollection<HostOption> Hosts { get; } = [];
    public ObservableCollection<LimitOption> Limits { get; } =
    [
        new(2, "2 张"),
        new(4, "4 张"),
        new(6, "6 张"),
        new(8, "8 张"),
    ];
    public ObservableCollection<RecallCardVm> Cards { get; } = [];
    public ObservableCollection<ExplainRow> ExplainRows { get; } = [];

    [ObservableProperty] private string _query = "";
    [ObservableProperty] private string _budgetText = "800";
    [ObservableProperty] private LimitOption? _selectedLimit;
    [ObservableProperty] private HostOption? _selectedHost;
    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;
    [ObservableProperty] private bool _hasResult;
    [ObservableProperty] private bool _hasCards;
    [ObservableProperty] private string _cardCountText = "";
    [ObservableProperty] private string _metaLine = "";
    [ObservableProperty] private string _previewText = "";
    [ObservableProperty] private string _previewMeta = "";
    [ObservableProperty] private string _anchorText = "";
    [ObservableProperty] private bool _hasExplain;
    [ObservableProperty] private bool _isExplaining;
    [ObservableProperty] private string _explainSummary = "";
    [ObservableProperty] private string _explainError = "";

    public bool HasExplainError => !string.IsNullOrWhiteSpace(ExplainError);

    partial void OnErrorChanged(string value) => HasError = !string.IsNullOrWhiteSpace(value);
    partial void OnExplainErrorChanged(string value) => OnPropertyChanged(nameof(HasExplainError));

    public void Attach(CoreClient client) => _client = client;

    public void SetStatus(string message) => _statusSink?.SetStatus(message);

    public void ApplySettings(SettingsDto settings)
    {
        BudgetText = settings.Recall.Budget.ToString();
        SelectedLimit = Limits.FirstOrDefault(option => option.Value == settings.Recall.Limit)
                        ?? SelectedLimit;
        _settingsLoaded = true;
    }

    private async Task EnsureSettingsAsync()
    {
        if (_settingsLoaded || _client is null) return;
        try
        {
            var envelope = await _client.GetSettingsAsync();
            ApplySettings(envelope.Settings);
        }
        catch (Exception ex)
        {
            _statusSink?.SetStatus("召回默认值读取失败：" + ex.Message);
        }
    }

    public async Task FocusAsync(string? id)
    {
        await EnsureHostsAsync();
        await EnsureSettingsAsync();
        var debug = Environment.GetEnvironmentVariable("ENGRAM_RECALL_QUERY");
        if (!_debugRan && !string.IsNullOrWhiteSpace(debug))
        {
            _debugRan = true;
            Query = debug;
            await RunAsync();
        }
    }

    public async Task RefreshAsync()
    {
        await EnsureHostsAsync();
        if (!string.IsNullOrWhiteSpace(_lastQuery)) await RunAsync();
    }

    private async Task EnsureHostsAsync()
    {
        if (_hostsLoaded || _client is null) return;
        _hostsLoaded = true;
        try
        {
            var facets = await _client.GetFacetsAsync();
            foreach (var host in facets.Hosts.OrderBy(value => value))
            {
                Hosts.Add(new HostOption(host, host));
            }
        }
        catch (Exception ex)
        {
            _statusSink?.SetStatus("宿主列表加载失败：" + ex.Message);
        }
    }

    [RelayCommand]
    public async Task RunAsync()
    {
        if (_client is null) return;
        var query = Query.Trim();
        if (query.Length == 0)
        {
            Error = "先输入一句要召回的话";
            return;
        }
        if (!int.TryParse(BudgetText, out var budget) || budget < 100 || budget > 4000)
        {
            Error = "预算需在 100–4000 之间";
            return;
        }

        var seq = ++_runSeq;
        CancelExplain();
        IsLoading = true;
        Error = "";
        HasExplain = false;
        ExplainRows.Clear();
        try
        {
            var payload = await _client.GetRecallAsync(
                query, budget, SelectedLimit?.Value ?? 6, SelectedHost?.Value);
            var details = await Task.WhenAll(payload.Cards.Select(async card =>
            {
                try { return await _client.GetNodeAsync(card.Id); }
                catch { return null; }
            }));
            if (seq != _runSeq) return;

            Cards.Clear();
            for (var index = 0; index < payload.Cards.Count; index++)
            {
                var card = payload.Cards[index];
                var detail = details[index];
                var node = detail?.Node;
                var evidenceCount = detail?.Evidence.Count ?? card.Evidence?.Count ?? 0;
                Cards.Add(new RecallCardVm(
                    card.Id,
                    Display.ShortId(card.Id, 14),
                    node?.Title ?? Display.ShortId(card.Id),
                    Display.TypeLabel(card.Type),
                    Display.TypeBrush(card.Type),
                    card.Status,
                    Display.StatusBrush(card.Status),
                    Display.ViaLabel(card.Via),
                    Display.RelativeTime(node?.UpdatedAt),
                    card.Lexical.ToString("0.00"),
                    card.Recency.ToString("0.00"),
                    card.Score.ToString("0.00"),
                    120 * Math.Clamp(card.Lexical, 0, 1),
                    120 * Math.Clamp(card.Recency, 0, 1),
                    120 * Math.Clamp(card.Score, 0, 1),
                    evidenceCount > 0
                        ? $"证据 {evidenceCount} 条 · {Display.ShortId(card.Evidence?.FirstOrDefault(), 18)}"
                        : "没有证据片段"));
            }

            PreviewText = payload.Text;
            HasResult = true;
            HasCards = Cards.Count > 0;
            CardCountText = $"{Cards.Count} 张";
            PreviewMeta = $"tokens {payload.Tokens}/{payload.Budget} · 丢弃 {payload.Dropped} 张";
            AnchorText = payload.Anchor ? "含 persona 锚块" : "无 persona 锚块";
            MetaLine = $"tokens {payload.Tokens}/{payload.Budget} · 丢弃 {payload.Dropped} · "
                       + $"候选 {payload.Candidates}{(payload.CandidatesTruncated ? "+" : "")} · "
                       + $"1 跳邻居 {payload.Neighbors}{(payload.ExpansionCapped ? "（已截断）" : "")} · {AnchorText}";
            _lastQuery = query;
            _statusSink?.SetStatus($"召回完成 · {Cards.Count} 张 / {payload.Tokens} token");

            // Ranking transparency is part of the proof, not a hidden debug
            // action: load it with the result.
            await ExplainCoreAsync(query);
        }
        catch (Exception ex)
        {
            if (seq == _runSeq) Error = ex.Message;
        }
        finally
        {
            if (seq == _runSeq) IsLoading = false;
        }
    }

    [RelayCommand]
    private async Task ExplainAsync() => await ExplainCoreAsync(_lastQuery);

    /// <summary>The explanation belongs to exactly one query and one run. A
    /// delayed response for an older query must never replace the rows of the
    /// query the user is actually looking at.</summary>
    private async Task ExplainCoreAsync(string query)
    {
        if (_client is null || string.IsNullOrWhiteSpace(query)) return;
        _explainCts?.Cancel();
        var cts = new CancellationTokenSource();
        _explainCts = cts;
        var seq = ++_explainSeq;
        IsExplaining = true;
        ExplainError = "";
        try
        {
            var data = await _client.GetExplainAsync(query, limit: 20, ct: cts.Token);
            if (!IsCurrentExplain(seq, cts)) return;
            ExplainRows.Clear();
            foreach (var item in data.Items)
            {
                ExplainRows.Add(new ExplainRow(
                    item.Id,
                    Display.ShortId(item.Id, 14),
                    Display.TypeLabel(item.Type),
                    item.Score.ToString("0.00"),
                    item.Lexical.ToString("0.00"),
                    item.Recency.ToString("0.00"),
                    Display.ViaLabel(item.Via)));
            }
            ExplainSummary = $"候选 {data.Candidates}{(data.CandidatesTruncated ? "+" : "")} · "
                             + $"1 跳邻居 {data.Neighbors}{(data.ExpansionCapped ? "（已截断）" : "")}";
            HasExplain = ExplainRows.Count > 0;
            if (!HasExplain) ExplainError = "没有可解释的排序项。";
        }
        catch (OperationCanceledException) when (cts.IsCancellationRequested)
        {
            // A newer run owns the explanation panel.
        }
        catch (Exception ex)
        {
            if (!IsCurrentExplain(seq, cts)) return;
            ExplainError = ex.Message;
        }
        finally
        {
            if (seq == _explainSeq)
            {
                IsExplaining = false;
                if (ReferenceEquals(_explainCts, cts))
                {
                    _explainCts = null;
                    cts.Dispose();
                }
            }
        }
    }

    private bool IsCurrentExplain(int seq, CancellationTokenSource cts) =>
        seq == _explainSeq
        && ReferenceEquals(_explainCts, cts)
        && !cts.IsCancellationRequested;

    private void CancelExplain()
    {
        _explainCts?.Cancel();
        _explainCts = null;
        _explainSeq++;
        // The cancelled run's own finally is now stale; this run owns the
        // spinner until its explanation (if any) starts.
        IsExplaining = false;
    }

    [RelayCommand]
    private async Task OpenCardAsync(RecallCardVm? card)
    {
        if (card is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", card.Id);
    }

    [RelayCommand]
    private async Task OpenExplainAsync(ExplainRow? row)
    {
        if (row is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", row.Id);
    }
}
