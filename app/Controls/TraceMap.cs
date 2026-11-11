using System.Collections.Specialized;
using System.Globalization;
using Avalonia;
using Avalonia.Animation;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Threading;
using Engram.App.Services;

namespace Engram.App.Controls;

public enum TraceNodeKind
{
    Center,
    Evidence,
    Neighbor,
}

public sealed record TraceMapNode(
    string Id,
    string Label,
    double X,
    double Y,
    IBrush Brush,
    TraceNodeKind Kind);

public sealed record TraceMapEdge(
    double X1,
    double Y1,
    double X2,
    double Y2,
    IBrush Brush,
    bool Dashed);

/// <summary>
/// A deliberately small, honest constellation: the selected trace at the
/// centre, its evidence episodes around it, and (when they exist) one-hop
/// semantic neighbours. It never invents edges; at zero edges it is a
/// provenance map rather than a fake network.
/// </summary>
public sealed class TraceMap : Control
{
    public static readonly StyledProperty<IReadOnlyList<TraceMapNode>?> NodesProperty =
        AvaloniaProperty.Register<TraceMap, IReadOnlyList<TraceMapNode>?>(nameof(Nodes));

    public static readonly StyledProperty<IReadOnlyList<TraceMapEdge>?> EdgesProperty =
        AvaloniaProperty.Register<TraceMap, IReadOnlyList<TraceMapEdge>?>(nameof(Edges));

    static TraceMap()
    {
        AffectsRender<TraceMap>(NodesProperty, EdgesProperty);
        // A new constellation fades in as one whole map; reduced motion paints
        // it at full opacity with no transition left attached.
        NodesProperty.Changed.AddClassHandler<TraceMap>((map, _) => map.OnNodesChanged());
        EdgesProperty.Changed.AddClassHandler<TraceMap>((map, _) => map.OnEdgesChanged());
    }

    public IReadOnlyList<TraceMapNode>? Nodes
    {
        get => GetValue(NodesProperty);
        set => SetValue(NodesProperty, value);
    }

    public IReadOnlyList<TraceMapEdge>? Edges
    {
        get => GetValue(EdgesProperty);
        set => SetValue(EdgesProperty, value);
    }

    public event EventHandler<TraceMapNode>? NodeClicked;

    private int _selected;

    public TraceMap()
    {
        ClipToBounds = true;
        // The map is a real provenance control, not decoration: it has to be
        // reachable and operable from the keyboard (arrows + Enter).
        Focusable = true;
        FocusAdorner = null;
        AutomationProperties.SetName(this, "凭据地图：方向键切换节点，回车打开");
        AutomationProperties.SetHelpText(this, "展示所选记忆的证据链与一步语义邻居");
    }

    private void OnNodesChanged()
    {
        // The VM appends evidence as nodes to the same observable list; watching
        // only the property would leave the map stale after the first render.
        UnobserveNodes();
        if (Nodes is INotifyCollectionChanged changes)
        {
            changes.CollectionChanged += OnNodesCollectionChanged;
            _observedNodes = changes;
        }

        // A new map may be shorter; keep the keyboard cursor inside it.
        _selected = Math.Clamp(_selected, 0, Math.Max(0, (Nodes?.Count ?? 0) - 1));
        // Labels and pens are cached per render; a new node list invalidates
        // them once instead of rebuilding every frame.
        _labelCache?.Clear();
        _cachedNodes = Nodes;
        var plan = MotionSettings.Current;
        if (!plan.Animatable)
        {
            Transitions = null;
            Opacity = 1;
            return;
        }

        // Start dark, then let the transition carry it to full opacity on the
        // next render pass; the property value itself is 1 either way.
        Opacity = 0;
        Transitions = new Transitions
        {
            new DoubleTransition
            {
                Property = OpacityProperty,
                Duration = plan.TraceFade,
                Easing = MotionPlan.Easing,
            },
        };
        Dispatcher.UIThread.Post(() => Opacity = 1, DispatcherPriority.Render);
    }

    private INotifyCollectionChanged? _observedNodes;
    private bool _replayScheduled;
    private IReadOnlyList<TraceMapNode>? _cachedNodes;
    private IReadOnlyList<TraceMapEdge>? _cachedEdges;
    private Dictionary<TraceMapNode, (FormattedText Text, double Limit)>? _labelCache;
    private Dictionary<TraceMapEdge, Pen>? _penCache;
    private static readonly Typeface LabelTypeface = new(
        new FontFamily("Microsoft YaHei UI, Segoe UI"),
        FontStyle.Normal,
        FontWeight.Normal);

    // Label type never shrinks below the 12px floor the design asks for; a long
    // label is ellipsised instead. Keep a floor so the ellipsis still fits when
    // the node sits flush against the edge of the map.
    private const double LabelFontSize = 12;
    private const double MinLabelWidth = 24;

    private static FormattedText MeasureLabel(string value, IBrush brush) =>
        new(
            value,
            CultureInfo.CurrentCulture,
            FlowDirection.LeftToRight,
            LabelTypeface,
            LabelFontSize,
            brush);

    /// <summary>
    /// Returns the label measured for the room it actually has, ellipsised when
    /// it does not fit. Cached per node and only re-measured when the available
    /// width changes (a resize, not every frame).
    /// </summary>
    private FormattedText LabelFor(TraceMapNode node, double limit)
    {
        if (_labelCache!.TryGetValue(node, out var cached) &&
            Math.Abs(cached.Limit - limit) <= 0.5)
        {
            return cached.Text;
        }

        var text = MeasureLabel(node.Label, node.Brush);
        if (text.Width > limit)
        {
            var ellipsisWidth = MeasureLabel("…", node.Brush).Width;
            var low = 0;
            var high = node.Label.Length;
            while (low < high)
            {
                var mid = (low + high + 1) / 2;
                if (MeasureLabel(node.Label[..mid], node.Brush).Width + ellipsisWidth <= limit)
                {
                    low = mid;
                }
                else
                {
                    high = mid - 1;
                }
            }

            // Never leave half a surrogate pair at the cut.
            if (low > 0 && low < node.Label.Length && char.IsLowSurrogate(node.Label[low])) low--;
            var shown = low <= 0 ? "…" : node.Label[..low].TrimEnd() + "…";
            text = MeasureLabel(shown, node.Brush);
        }

        _labelCache[node] = (text, limit);
        return text;
    }

    private void OnNodesCollectionChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        _selected = Math.Clamp(_selected, 0, Math.Max(0, (Nodes?.Count ?? 0) - 1));
        // §8: an in-place collection change is a new map too, so it replays the
        // same 180ms fade. Coalesce bursts (a VM appending several evidence
        // nodes) into one replay: repeated fades would read as a flicker.
        InvalidateVisual();
        ScheduleReplay();
    }

    private void ScheduleReplay()
    {
        if (_replayScheduled) return;
        _replayScheduled = true;
        Dispatcher.UIThread.Post(() =>
        {
            _replayScheduled = false;
            var plan = MotionSettings.Current;
            if (!plan.Animatable || !IsVisible)
            {
                Transitions = null;
                Opacity = 1;
                return;
            }
            Transitions = null;
            Opacity = 0;
            Transitions = new Transitions
            {
                new DoubleTransition
                {
                    Property = OpacityProperty,
                    Duration = plan.TraceFade,
                    Easing = MotionPlan.Easing,
                },
            };
            Dispatcher.UIThread.Post(() => Opacity = 1, DispatcherPriority.Render);
        }, DispatcherPriority.Render);
    }

    private void OnEdgesChanged()
    {
        _penCache?.Clear();
        _cachedEdges = null;
        InvalidateVisual();
    }

    private void UnobserveNodes()
    {
        if (_observedNodes is null) return;
        _observedNodes.CollectionChanged -= OnNodesCollectionChanged;
        _observedNodes = null;
    }

    protected override void OnDetachedFromVisualTree(VisualTreeAttachmentEventArgs e)
    {
        UnobserveNodes();
        base.OnDetachedFromVisualTree(e);
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        var width = Bounds.Width;
        var height = Bounds.Height;
        if (width <= 0 || height <= 0) return;

        var pad = 18.0;
        var usableWidth = Math.Max(1, width - pad * 2);
        var usableHeight = Math.Max(1, height - pad * 2);
        Point PointAt(double x, double y) =>
            new(pad + x * usableWidth, pad + y * usableHeight);

        var edges = Edges ?? [];
        if (!ReferenceEquals(edges, _cachedEdges) || _penCache is null)
        {
            _cachedEdges = edges;
            _penCache = new Dictionary<TraceMapEdge, Pen>();
        }
        foreach (var edge in edges)
        {
            if (!_penCache.TryGetValue(edge, out var pen))
            {
                pen = new Pen(
                    edge.Brush,
                    edge.Dashed ? 1.0 : 1.1,
                    edge.Dashed ? new DashStyle([2, 3], 0) : null);
                _penCache[edge] = pen;
            }
            context.DrawLine(pen, PointAt(edge.X1, edge.Y1), PointAt(edge.X2, edge.Y2));
        }

        if (!ReferenceEquals(Nodes, _cachedNodes) || _labelCache is null)
        {
            _cachedNodes = Nodes;
            _labelCache = new Dictionary<TraceMapNode, (FormattedText Text, double Limit)>();
        }
        var nodes = Nodes ?? [];
        foreach (var node in nodes)
        {
            var center = PointAt(node.X, node.Y);
            var radius = node.Kind == TraceNodeKind.Center ? 6.5 : 4.5;
            context.DrawEllipse(node.Brush, null, center, radius, radius);

            if (node.Kind == TraceNodeKind.Center)
            {
                context.DrawEllipse(
                    null,
                    new Pen(node.Brush, 1, new DashStyle([2, 3], 0)),
                    center,
                    radius + 5,
                    radius + 5);
            }

            if (string.IsNullOrWhiteSpace(node.Label)) continue;
            // Labels are centred under their node and the control clips at its
            // own bounds, so the room on either side is whatever the nearer edge
            // leaves. Measure the real text instead of counting characters: at
            // 12px twelve CJK glyphs are roughly 72px, and a character-count cut
            // still let them run into ClipToBounds and lose a whole glyph.
            var labelRoom = Math.Min(center.X, width - center.X) - 2;
            var labelLimit = Math.Max(labelRoom * 2, MinLabelWidth);
            var text = LabelFor(node, labelLimit);
            context.DrawText(
                text,
                new Point(center.X - text.Width / 2, center.Y + radius + 5));
        }

        if (IsFocused && nodes.Count > 0)
        {
            var accent = TryGetResource("Accent", null, out var brush) && brush is IBrush found
                ? found
                : TryGetResource("Text", null, out var textBrush) && textBrush is IBrush textFound
                    ? textFound
                    : Brushes.White;
            var selected = nodes[Math.Clamp(_selected, 0, nodes.Count - 1)];
            var center = PointAt(selected.X, selected.Y);
            context.DrawEllipse(null, new Pen(accent, 2), center, 11, 11);
        }
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        base.OnKeyDown(e);
        var nodes = Nodes;
        if (nodes is null || nodes.Count == 0) return;
        switch (e.Key)
        {
            case Key.Right:
            case Key.Down:
                _selected = (_selected + 1) % nodes.Count;
                break;
            case Key.Left:
            case Key.Up:
                _selected = (_selected - 1 + nodes.Count) % nodes.Count;
                break;
            case Key.Home:
                _selected = 0;
                break;
            case Key.End:
                _selected = nodes.Count - 1;
                break;
            case Key.Enter:
            case Key.Space:
                NodeClicked?.Invoke(this, nodes[Math.Clamp(_selected, 0, nodes.Count - 1)]);
                e.Handled = true;
                return;
            default:
                return;
        }

        e.Handled = true;
        InvalidateVisual();
    }

    protected override void OnGotFocus(FocusChangedEventArgs e)
    {
        base.OnGotFocus(e);
        InvalidateVisual();
    }

    protected override void OnLostFocus(FocusChangedEventArgs e)
    {
        base.OnLostFocus(e);
        InvalidateVisual();
    }

    protected override void OnPointerPressed(PointerPressedEventArgs e)
    {
        base.OnPointerPressed(e);
        var width = Bounds.Width;
        var height = Bounds.Height;
        if (width <= 0 || height <= 0) return;

        var point = e.GetPosition(this);
        var pad = 18.0;
        var usableWidth = Math.Max(1, width - pad * 2);
        var usableHeight = Math.Max(1, height - pad * 2);
        TraceMapNode? closest = null;
        var closestDistance = 14.0;
        foreach (var node in Nodes ?? [])
        {
            var x = pad + node.X * usableWidth;
            var y = pad + node.Y * usableHeight;
            var distance = Math.Sqrt((point.X - x) * (point.X - x) + (point.Y - y) * (point.Y - y));
            if (distance >= closestDistance) continue;
            closest = node;
            closestDistance = distance;
        }

        if (closest is null) return;
        var nodes = Nodes;
        if (nodes is not null)
        {
            var index = 0;
            foreach (var node in nodes)
            {
                if (ReferenceEquals(node, closest)) break;
                index++;
            }
            _selected = Math.Clamp(index, 0, nodes.Count - 1);
        }
        Focus();
        NodeClicked?.Invoke(this, closest);
        e.Handled = true;
    }
}
