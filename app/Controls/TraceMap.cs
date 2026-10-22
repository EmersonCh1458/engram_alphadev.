using System.Globalization;
using Avalonia;
using Avalonia.Animation;
using Avalonia.Animation.Easings;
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

    public TraceMap()
    {
        ClipToBounds = true;
    }

    private void OnNodesChanged()
    {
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
                Easing = new CubicEaseOut(),
            },
        };
        Dispatcher.UIThread.Post(() => Opacity = 1, DispatcherPriority.Render);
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

        foreach (var edge in Edges ?? [])
        {
            var pen = new Pen(
                edge.Brush,
                edge.Dashed ? 1.0 : 1.1,
                edge.Dashed ? new DashStyle([2, 3], 0) : null);
            context.DrawLine(pen, PointAt(edge.X1, edge.Y1), PointAt(edge.X2, edge.Y2));
        }

        var typeface = new Typeface(
            new FontFamily("Microsoft YaHei UI, Segoe UI"),
            FontStyle.Normal,
            FontWeight.Normal);
        foreach (var node in Nodes ?? [])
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
            var text = new FormattedText(
                node.Label,
                CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight,
                typeface,
                node.Kind == TraceNodeKind.Center ? 11.5 : 10.5,
                node.Brush);
            context.DrawText(
                text,
                new Point(center.X - text.Width / 2, center.Y + radius + 5));
        }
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
        NodeClicked?.Invoke(this, closest);
        e.Handled = true;
    }
}
