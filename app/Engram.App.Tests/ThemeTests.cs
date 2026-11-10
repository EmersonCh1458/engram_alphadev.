using Avalonia;
using Avalonia.Headless.XUnit;
using Avalonia.Media;
using Avalonia.Styling;
using Engram.App.Models;
using Engram.App.Services;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Theme contract (DESIGN §2): Dark (Nocturne) stays the default and must not
/// change; Light (Daylight) declares the same 33 brushes with the values pinned
/// here. ThemeService is process-global, so every test restores dark.
/// </summary>
[Collection("motion")]
public class ThemeTests
{
    private static readonly string[] TokenKeys =
    [
        "Bg", "Panel", "Panel2", "Panel3", "Hover", "Selected", "SelectedStrong",
        "Line", "Line2", "LineStrong", "Text", "TextDim", "TextFaint",
        "Accent", "AccentHover", "AccentSoft", "AccentBorder", "AccentText", "OnAccent",
        "Ok", "OkSoft", "OkBorder", "OkText", "Warn", "WarnSoft", "WarnBorder", "WarnText",
        "Bad", "BadSoft", "BadBorder", "BadText", "Info", "Highlight",
    ];

    private static Color ColorOf(string key, ThemeVariant variant)
    {
        Assert.True(
            Application.Current!.TryGetResource(key, variant, out var value),
            $"token {key} is missing from the {variant} dictionary");
        return Assert.IsType<SolidColorBrush>(value).Color;
    }

    private static void Restore() => ThemeService.Apply("dark");

    [AvaloniaFact]
    public void LightThemeResolvesTheDaylightPalette()
    {
        try
        {
            ThemeService.Apply("light");

            Assert.True(ThemeService.IsLight);
            Assert.Equal("light", ThemeService.Name);
            Assert.Equal(ThemeVariant.Light, Application.Current!.RequestedThemeVariant);
            Assert.Equal(Color.Parse("#F2EDE3"), ColorOf("Bg", ThemeVariant.Light));
            Assert.Equal(Color.Parse("#FAF7F0"), ColorOf("Panel", ThemeVariant.Light));
            Assert.Equal(Color.Parse("#FFFFFF"), ColorOf("Panel2", ThemeVariant.Light));
            // Panel3 flips role in the light palette: a recessed fill.
            Assert.Equal(Color.Parse("#E7E0D0"), ColorOf("Panel3", ThemeVariant.Light));
            Assert.Equal(Color.Parse("#221E18"), ColorOf("Text", ThemeVariant.Light));
            Assert.Equal(Color.Parse("#955226"), ColorOf("Accent", ThemeVariant.Light));
        }
        finally
        {
            Restore();
        }
    }

    [AvaloniaFact]
    public void UnknownOrMissingThemeStaysDark()
    {
        try
        {
            ThemeService.Apply("light");
            ThemeService.Apply("sepia");
            Assert.False(ThemeService.IsLight);
            Assert.Equal("dark", ThemeService.Name);

            ThemeService.Apply(null);
            Assert.False(ThemeService.IsLight);
            Assert.Equal(Color.Parse("#0A0C0F"), ColorOf("Bg", ThemeVariant.Dark));
        }
        finally
        {
            Restore();
        }
    }

    [AvaloniaFact]
    public void BothDictionariesCarryEveryToken()
    {
        foreach (var key in TokenKeys)
        {
            _ = ColorOf(key, ThemeVariant.Dark);
            _ = ColorOf(key, ThemeVariant.Light);
        }
    }

    [AvaloniaFact]
    public void DisplayBrushesFollowTheThemeSwitch()
    {
        try
        {
            ThemeService.Apply("light");
            Assert.Equal(Color.Parse("#F2EDE3"), ((SolidColorBrush)Display.Token("Bg", "#0A0C0F")).Color);

            ThemeService.Apply("dark");
            Assert.Equal(Color.Parse("#0A0C0F"), ((SolidColorBrush)Display.Token("Bg", "#0A0C0F")).Color);
        }
        finally
        {
            Restore();
        }
    }

    [AvaloniaFact]
    public void TypeTicksUseTheThemedStatusColors()
    {
        try
        {
            ThemeService.Apply("light");
            Assert.Equal(Color.Parse("#2E6A4C"), ((SolidColorBrush)Display.TypeBrush("experience")).Color);
            Assert.Equal(Color.Parse("#221E18"), ((SolidColorBrush)Display.TypeBrush("persona")).Color);

            ThemeService.Apply("dark");
            Assert.Equal(Color.Parse("#7FA88F"), ((SolidColorBrush)Display.TypeBrush("experience")).Color);
        }
        finally
        {
            Restore();
        }
    }

    [AvaloniaFact]
    public void BootstrapHonoursTheThemeOverride()
    {
        var previous = Environment.GetEnvironmentVariable("ENGRAM_THEME");
        try
        {
            Environment.SetEnvironmentVariable("ENGRAM_THEME", "light");
            ThemeBootstrap.Apply();
            Assert.True(ThemeService.IsLight);

            Environment.SetEnvironmentVariable("ENGRAM_THEME", "nonsense");
            ThemeBootstrap.Apply();
            Assert.False(ThemeService.IsLight);
        }
        finally
        {
            Environment.SetEnvironmentVariable("ENGRAM_THEME", previous);
            Restore();
        }
    }
}
