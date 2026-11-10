using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Media;
using Avalonia.Threading;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.Controls;

/// <summary>TextBlock that renders pre-split segments, with the exact quote
/// washed in the evidence highlight colour. Splitting happens in the view
/// model so the control has no idea what a quote is.</summary>
public sealed class HighlightTextBlock : TextBlock
{
    public static readonly StyledProperty<IReadOnlyList<HighlightSegment>?> SegmentsProperty =
        AvaloniaProperty.Register<HighlightTextBlock, IReadOnlyList<HighlightSegment>?>(nameof(Segments));

    private bool _themeHooked;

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

    /// <summary>The brushes are token lookups, but the runs are built once: a
    /// palette flip has to rebuild the Inlines or the quote keeps the old wash.</summary>
    protected override void OnAttachedToVisualTree(VisualTreeAttachmentEventArgs e)
    {
        base.OnAttachedToVisualTree(e);
        if (_themeHooked) return;
        ThemeService.Changed += HandleThemeChanged;
        _themeHooked = true;
        Rebuild();
    }

    protected override void OnDetachedFromVisualTree(VisualTreeAttachmentEventArgs e)
    {
        if (_themeHooked)
        {
            ThemeService.Changed -= HandleThemeChanged;
            _themeHooked = false;
        }
        base.OnDetachedFromVisualTree(e);
    }

    private void HandleThemeChanged()
    {
        var dispatcher = Dispatcher.UIThread;
        if (dispatcher.CheckAccess()) Rebuild();
        else dispatcher.Post(Rebuild);
    }

    private void Rebuild()
    {
        if (Inlines is null) return;
        Inlines.Clear();
        if (Segments is null) return;

        // Resolved per rebuild, never cached in a field: the token cache is
        // dropped by ThemeService on every flip.
        var highlight = Display.Token("Highlight", "#2A241C");
        var hitText = Display.Token("AccentText", "#F0D3B6");
        var normal = Display.Token("Text", "#E9E3D7");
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
}
