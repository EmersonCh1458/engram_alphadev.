using System.Collections.ObjectModel;
using System.Text.Encodings.Web;
using System.Text.Json;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

public sealed record EpisodeLine(
    int N,
    string Text,
    IReadOnlyList<HighlightSegment> Segments,
    bool IsHit);

/// <summary>The original episode, rendered inside the inspector (not a modal).
/// Only the window returned by `/api/episode` is shown; the header says so.</summary>
public partial class EpisodeReaderViewModel : ObservableObject
{
    private CoreClient? _client;
    private CancellationTokenSource? _loadCts;
    private int _seq;
    private string? _lastEpisodeId;
    private string? _lastQuote;

    public event Action? Closed;

    public ObservableCollection<EpisodeLine> Lines { get; } = [];

    [ObservableProperty] private bool _isLoading;
    [ObservableProperty] private string _episodeId = "";
    [ObservableProperty] private string _episodeIdShort = "";
    [ObservableProperty] private string _meta = "";
    [ObservableProperty] private string _warning = "";
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasLines;

    public bool HasWarning => !string.IsNullOrWhiteSpace(Warning);
    public bool HasError => !string.IsNullOrWhiteSpace(Error);

    partial void OnWarningChanged(string value) => OnPropertyChanged(nameof(HasWarning));
    partial void OnErrorChanged(string value) => OnPropertyChanged(nameof(HasError));

    public void Attach(CoreClient client)
    {
        if (ReferenceEquals(_client, client)) return;
        var hadContent = _client is not null && (HasLines || EpisodeId.Length > 0);
        _client = client;
        if (!hadContent) return;

        // The previous client belonged to a sidecar that has since gone away.
        // Stop any in-flight load and drop the content it painted so a reader
        // left open across a reconnect never shows the old episode as current.
        CancelLoad();
        _seq++;
        Lines.Clear();
        HasLines = false;
        IsLoading = false;
        Error = "";
        Warning = "Core 已重新连接，请重试载入原文。";
        Meta = "";
    }

    public async Task OpenAsync(string episodeId, string? quote)
    {
        var client = _client;
        var cts = BeginLoad();
        var seq = ++_seq;
        _lastEpisodeId = episodeId;
        _lastQuote = quote;
        BeginContent(episodeId);

        if (client is null)
        {
            if (!IsCurrent(seq, cts)) return;
            EndLoad(seq, cts);
            Error = "Core 未连接，无法载入原文。";
            Meta = "";
            return;
        }

        try
        {
            var data = await client.GetEpisodeAsync(episodeId, quote, cts.Token);
            if (!IsCurrent(seq, cts)) return;
            Build(data);
        }
        catch (OperationCanceledException) when (cts.IsCancellationRequested)
        {
            // A newer load (or Close) owns the reader now.
        }
        catch (Exception ex)
        {
            if (!IsCurrent(seq, cts)) return;
            // The content was cleared when this reload started, so a failure
            // cannot leave the previous episode's lines on screen.
            Error = ex.Message;
            Meta = "";
        }
        finally
        {
            EndLoad(seq, cts);
        }
    }

    private CancellationTokenSource BeginLoad()
    {
        _loadCts?.Cancel();
        var cts = new CancellationTokenSource();
        _loadCts = cts;
        return cts;
    }

    private void CancelLoad()
    {
        _loadCts?.Cancel();
        _loadCts = null;
    }

    private bool IsCurrent(int seq, CancellationTokenSource cts) =>
        seq == _seq && ReferenceEquals(_loadCts, cts) && !cts.IsCancellationRequested;

    private void BeginContent(string episodeId)
    {
        IsLoading = true;
        Error = "";
        Warning = "";
        Lines.Clear();
        HasLines = false;
        EpisodeId = episodeId;
        EpisodeIdShort = Display.ShortId(episodeId, 18);
        Meta = "载入中…";
    }

    private void EndLoad(int seq, CancellationTokenSource cts)
    {
        if (seq != _seq) return;
        IsLoading = false;
        if (ReferenceEquals(_loadCts, cts))
        {
            _loadCts = null;
            cts.Dispose();
        }
    }

    private void ResetContent()
    {
        IsLoading = false;
        Lines.Clear();
        HasLines = false;
        EpisodeId = "";
        EpisodeIdShort = "";
        Meta = "";
        Warning = "";
        Error = "";
    }

    private void Build(EpisodePayloadDto data)
    {
        var quote = data.Quote ?? _lastQuote ?? "";
        var located = false;
        foreach (var line in data.Lines)
        {
            var text = Display.PrettyJson(line.Value);
            var segments = Split(text, quote, out var hit);
            if (!hit && quote.Length > 0)
            {
                // The raw line can be compact or use different escaping. Try the
                // compact form before telling the reader we could not locate it.
                var compact = Compact(line.Value);
                var compactSegments = Split(compact, quote, out var compactHit);
                if (compactHit)
                {
                    text = compact;
                    segments = compactSegments;
                    hit = true;
                }
            }
            if (hit) located = true;
            Lines.Add(new EpisodeLine(line.N, text, segments, hit));
        }

        var first = data.FirstLine;
        var last = data.Lines.Count > 0 ? data.Lines[^1].N : 0;
        Meta = $"共 {data.TotalLines} 行 · 显示 {first}–{last}"
               + (data.Hit ? " · 命中引文" : "")
               + (data.Truncated ? " · 已截断" : "");
        if (data.Hit && !located)
        {
            Warning = "服务端命中了引文，但本地渲染没有定位到；原文可能使用了转义。";
        }
        else if (!data.Hit && quote.Length > 0)
        {
            Warning = "未在原文中命中这条引文。";
        }
        HasLines = Lines.Count > 0;
    }

    private static string Compact(JsonElement value) =>
        JsonSerializer.Serialize(value, new JsonSerializerOptions
        {
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
        });

    private static IReadOnlyList<HighlightSegment> Split(string text, string quote, out bool hit)
    {
        hit = false;
        if (string.IsNullOrEmpty(quote)) return [new HighlightSegment(text, false)];

        var segments = new List<HighlightSegment>();
        var cursor = 0;
        while (cursor < text.Length)
        {
            var index = text.IndexOf(quote, cursor, StringComparison.Ordinal);
            if (index < 0) break;
            hit = true;
            if (index > cursor) segments.Add(new HighlightSegment(text[cursor..index], false));
            segments.Add(new HighlightSegment(text.Substring(index, quote.Length), true));
            cursor = index + quote.Length;
        }
        if (!hit) return [new HighlightSegment(text, false)];
        if (cursor < text.Length) segments.Add(new HighlightSegment(text[cursor..], false));
        return segments;
    }

    [RelayCommand]
    private void Close()
    {
        CancelLoad();
        // Bump the generation before clearing: an in-flight response must not
        // write its lines back into a reader the user already dismissed.
        _seq++;
        _lastEpisodeId = null;
        _lastQuote = null;
        ResetContent();
        Closed?.Invoke();
    }

    [RelayCommand]
    private async Task RetryAsync()
    {
        if (_lastEpisodeId is not null) await OpenAsync(_lastEpisodeId, _lastQuote);
    }
}
