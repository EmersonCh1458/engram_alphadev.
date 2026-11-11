using Avalonia;
using Avalonia.Styling;
using Engram.App.Models;

namespace Engram.App.Services;

/// <summary>
/// The palette in force. Dark (Nocturne) is the default; light (Daylight) is the
/// second theme. Every brush comes from <c>Styles/Tokens.axaml</c>, so switching
/// is one variant flip — except the few theme-blind brushes listed in DESIGN.md,
/// which read <see cref="Display"/> and are invalidated here.
/// </summary>
public static class ThemeService
{
    public static ThemeVariant Current { get; private set; } = ThemeVariant.Dark;

    public static bool IsLight => Current == ThemeVariant.Light;

    public static string Name => IsLight ? "light" : "dark";

    public static event Action? Changed;

    /// <summary>
    /// Applies appearance.theme. A missing or unknown value stays on the
    /// default dark theme; the core already coerces the saved value, this is the
    /// belt to that suspenders.
    /// </summary>
    public static void Apply(string? theme) =>
        Set(string.Equals(theme, "light", StringComparison.OrdinalIgnoreCase)
            ? ThemeVariant.Light
            : ThemeVariant.Dark);

    internal static void Set(ThemeVariant theme)
    {
        if (Current == theme) return;
        Current = theme;
        Display.InvalidateTokenCache();
        var dispatcher = Avalonia.Threading.Dispatcher.UIThread;
        if (dispatcher.CheckAccess())
        {
            ApplyToApplication(theme);
            return;
        }
        // Off the UI thread (a service probe, a test harness) the variant can
        // only be flipped through the dispatcher; listeners still hear about it.
        dispatcher.Post(() => ApplyToApplication(theme));
    }

    private static void ApplyToApplication(ThemeVariant theme)
    {
        if (Application.Current is { } app)
        {
            app.RequestedThemeVariant = theme;
            // Re-entrant resource lookups must finish before listeners read new
            // colors; posting also lets the visual tree finish its style pass.
            Avalonia.Threading.Dispatcher.UIThread.Post(() => Changed?.Invoke());
            return;
        }
        Changed?.Invoke();
    }
}
