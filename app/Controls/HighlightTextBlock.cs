using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Media;
using Engram.App.Models;

namespace Engram.App.Controls;

/// <summary>TextBlock that renders pre-split segments, with the exact quote
/// washed in the evidence highlight colour. Splitting happens in the view
/// model so the control has no idea what a quote is.</summary>
public sealed class HighlightTextBlock : TextBlock
{
    public static readonly StyledProperty<IReadOnlyList<HighlightSegment>?> SegmentsProperty =
        AvaloniaProperty.Register<HighlightTextBlock, IReadOnlyList<HighlightSegment>?>(nameof(Segments));

    static HighlightTextBlock()
    {
        SegmentsProperty.Changed.AddClassHandler<HighlightTextBlock>(
            (control, _) => control.Rebuild());
    }

    public IReadOnlyList<HighlightSegment>? Segments
    {
        get => GetValue(SegmentsProperty);
        set => SetValue(SegmentsProperty, value);
    }

    private void Rebuild()
    {
        if (Inlines is null) return;
        Inlines.Clear();
        if (Segments is null) return;

        var highlight = ResourceBrush("Highlight", "#2A3550");
        var hitText = ResourceBrush("AccentText", "#BCD6FB");
        var normal = ResourceBrush("Text", "#D6DBE5");
        foreach (var segment in Segments)
        {
            if (segment.Text.Length == 0) continue;
            var run = new Run { Text = segment.Text };
            if (segment.IsHit)
            {
                // Avalonia's inline background support varies by text backend;
                // the accent foreground keeps the exact quoted span visible
                // even if the wash is not painted.
                run.Background = highlight;
                run.Foreground = hitText;
                run.FontWeight = FontWeight.SemiBold;
            }
            else
            {
                run.Foreground = normal;
            }
            Inlines.Add(run);
        }
    }

    private static IBrush ResourceBrush(string key, string fallback)
    {
        if (Application.Current?.TryGetResource(key, null, out var value) == true && value is IBrush brush)
            return brush;
        return new SolidColorBrush(Color.Parse(fallback));
    }
}
