namespace Engram.App.Services;

/// <summary>
/// The single table of motion timings the shell and its controls actually use.
/// DESIGN §8 pins every transition to 120–200ms, so the values live here rather
/// than as literals scattered through the views: the reduced plan is the same
/// table with every animation switched off (direct state, no shorter fade).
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

    public static MotionPlan For(bool enabled) => enabled ? Full : Reduced;
}
