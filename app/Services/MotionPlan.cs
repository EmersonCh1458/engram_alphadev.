using Avalonia.Animation.Easings;

namespace Engram.App.Services;

/// <summary>
/// The single table of motion timings the shell and its controls actually use.
/// DESIGN §8 (V3.0) budgets every transition at 80–240ms in three classes
/// (feedback / enter / signature), so the values live here rather than as
/// literals scattered through the views: the reduced plan is the same table
/// with every animation switched off (direct state, no shorter fade).
/// </summary>
public readonly record struct MotionPlan(
    bool Animatable,
    TimeSpan PageFade,
    TimeSpan PaletteFade,
    TimeSpan PaletteRise,
    TimeSpan HoverBrush,
    TimeSpan TraceFade)
{
    public static MotionPlan Full { get; } = new(
        true,
        TimeSpan.FromMilliseconds(120),
        TimeSpan.FromMilliseconds(160),
        TimeSpan.FromMilliseconds(180),
        TimeSpan.FromMilliseconds(120),
        TimeSpan.FromMilliseconds(180));

    public static MotionPlan Reduced { get; } = new(
        false,
        default,
        default,
        default,
        default,
        default);

    /// <summary>
    /// How long the palette stays fully transparent after its exit fade before
    /// it is hidden. The hold belongs to the plan, not to a view literal.
    /// </summary>
    public TimeSpan PaletteCloseGrace => Animatable ? TimeSpan.FromMilliseconds(80) : TimeSpan.Zero;

    // V3.0 additions (mirrors motion.css). Kept as plan-derived properties so
    // the record's positional shape — and every construction site — is stable.

    /// <summary>Feedback class: button press acknowledgment (scale 0.98).</summary>
    public TimeSpan Press => Animatable ? TimeSpan.FromMilliseconds(80) : TimeSpan.Zero;

    /// <summary>Enter class: page enter (rise 4px + fade).</summary>
    public TimeSpan Enter => Animatable ? TimeSpan.FromMilliseconds(140) : TimeSpan.Zero;

    /// <summary>Enter class: per-section stagger step, at most 3 beats.</summary>
    public TimeSpan Stagger => Animatable ? TimeSpan.FromMilliseconds(24) : TimeSpan.Zero;

    /// <summary>Signature class: trace ring draw-in / decision fly-out budget.</summary>
    public TimeSpan Signature => Animatable ? TimeSpan.FromMilliseconds(220) : TimeSpan.Zero;

    /// <summary>Theme switch: surface-only cross-fade.</summary>
    public TimeSpan ThemeCross => Animatable ? TimeSpan.FromMilliseconds(200) : TimeSpan.Zero;

    /// <summary>One curve for every fade the shell owns.</summary>
    public static Easing Easing { get; } = new CubicEaseOut();

    /// <summary>
    /// Overshoot curve cubic-bezier(0.34, 1.3, 0.64, 1). DESIGN §8 allows it on
    /// exactly two moments — the trace map draw-in and the decision fly-out.
    /// Implemented as the exact same Bézier function the web runs, so both
    /// surfaces share one curve rather than two approximations of it.
    /// </summary>
    public static Easing SignatureEasing { get; } = new CubicBezierEasing(0.34, 1.3, 0.64, 1.0);

    public static MotionPlan For(bool enabled) => enabled ? Full : Reduced;
}

/// <summary>
/// Exact CSS `cubic-bezier(x1, y1, x2, y2)` easing. Avalonia ships named
/// easings but no Bézier constructor, and approximating the signature curve
/// with a spring would make desktop and web drift apart; solving x(t)=p with
/// Newton–Raphson keeps the two ends on the identical function.
/// </summary>
public sealed class CubicBezierEasing : Easing
{
    private readonly double _x1, _y1, _x2, _y2;

    public CubicBezierEasing(double x1, double y1, double x2, double y2)
    {
        _x1 = x1;
        _y1 = y1;
        _x2 = x2;
        _y2 = y2;
    }

    public override double Ease(double progress)
    {
        if (progress <= 0)
            return 0;
        if (progress >= 1)
            return 1;

        double t = progress;
        for (int i = 0; i < 8; i++)
        {
            double error = Sample(t, _x1, _x2) - progress;
            if (Math.Abs(error) < 1e-6)
                break;
            double slope = SampleDerivative(t, _x1, _x2);
            if (Math.Abs(slope) < 1e-6)
                break;
            t -= error / slope;
        }

        t = Math.Clamp(t, 0, 1);
        return Sample(t, _y1, _y2);
    }

    private static double Sample(double t, double a, double b)
    {
        double u = 1 - t;
        return 3 * u * u * t * a + 3 * u * t * t * b + t * t * t;
    }

    private static double SampleDerivative(double t, double a, double b)
    {
        double u = 1 - t;
        return 3 * u * u * a + 6 * u * t * (b - a) + 3 * t * t * (1 - b);
    }
}
