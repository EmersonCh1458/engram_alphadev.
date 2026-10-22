using System.Runtime.InteropServices;

namespace Engram.App.Services;

/// <summary>Fluent-style timings; Windows "show animations" is honored and the
/// in-app motion setting can reduce motion further (never override the OS gate
/// back to full).</summary>
public static class MotionSettings
{
    private const uint SpiGetClientAreaAnimation = 0x1042;

    public static bool Enabled { get; private set; } = Detect();

    public static MotionPlan Current => MotionPlan.For(Enabled);

    public static event Action? Changed;

    /// <summary>Forced override for tests and explicit previews: true hides all
    /// motion regardless of the OS; false opts back into the full plan.</summary>
    public static void SetReducedMotion(bool reduced) => SetEnabled(!reduced);

    /// <summary>
    /// Applies the saved appearance.motion value. Motion runs only when the OS
    /// "show animations" setting is on AND the app setting is not "reduced":
    /// a server default of "full" must not re-enable animation on a desktop
    /// where the user turned Windows animations off. Null/absent keeps the
    /// full app setting, and the OS gate still applies to it.
    /// </summary>
    public static void Apply(string? motion) =>
        SetEnabled(Detect() && !IsReduced(motion));

    /// <summary>Test seam: replaces the OS probe without touching the real
    /// SystemParametersInfo or the process environment.</summary>
    internal static Func<bool>? DetectionOverride { get; set; }

    public static bool Detect() => DetectionOverride?.Invoke() ?? DetectOs();

    private static bool DetectOs()
    {
        if (Environment.GetEnvironmentVariable("ENGRAM_REDUCED_MOTION") == "1") return false;
        if (!OperatingSystem.IsWindows()) return true;
        var enabled = 1;
        return !SystemParametersInfo(SpiGetClientAreaAnimation, 0, ref enabled, 0) || enabled != 0;
    }

    private static bool IsReduced(string? motion) =>
        string.Equals(motion, "reduced", StringComparison.OrdinalIgnoreCase);

    private static void SetEnabled(bool enabled)
    {
        if (Enabled == enabled) return;
        Enabled = enabled;
        Changed?.Invoke();
    }

    [DllImport("user32.dll")]
    private static extern bool SystemParametersInfo(uint action, uint param, ref int value, uint flags);
}
