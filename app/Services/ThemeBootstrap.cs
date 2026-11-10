using System.Text.Json;

namespace Engram.App.Services;

/// <summary>
/// Applies the last theme before the first window paints. The authoritative
/// value is appearance.theme in settings.json, but the core process answers
/// asynchronously after startup — reading the small seed file keeps a cold start
/// from flashing the wrong palette. The seed is rewritten whenever the app
/// applies a theme it loaded or saved.
/// </summary>
public static class ThemeBootstrap
{
    private const string EnvOverride = "ENGRAM_THEME";
    private static readonly string Dir = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Engram");

    internal static string SeedPath => Path.Combine(Dir, "appearance.json");

    public static void Apply()
    {
        var theme = Environment.GetEnvironmentVariable(EnvOverride);
        if (string.IsNullOrWhiteSpace(theme)) theme = ReadSeed();
        ThemeService.Apply(theme);
    }

    /// <summary>Applies a theme loaded from settings and remembers it for the
    /// next cold start. Invalid values fall back to dark inside ThemeService.</summary>
    public static void Remember(string? theme)
    {
        ThemeService.Apply(theme);
        WriteSeed(ThemeService.Name);
    }

    private static string? ReadSeed()
    {
        try
        {
            if (!File.Exists(SeedPath)) return null;
            using var document = JsonDocument.Parse(File.ReadAllText(SeedPath));
            return document.RootElement.TryGetProperty("theme", out var value)
                ? value.GetString()
                : null;
        }
        catch
        {
            return null; // a corrupt seed is cosmetic: fall back to dark
        }
    }

    private static void WriteSeed(string theme)
    {
        try
        {
            Directory.CreateDirectory(Dir);
            File.WriteAllText(SeedPath, JsonSerializer.Serialize(new { theme }));
        }
        catch
        {
            // Losing the seed only costs a one-frame flash on the next start.
        }
    }
}
