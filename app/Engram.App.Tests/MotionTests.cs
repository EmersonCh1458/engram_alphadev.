using System.Collections.ObjectModel;
using System.Text.RegularExpressions;
using Avalonia;
using Avalonia.Animation;
using Avalonia.Animation.Easings;
using Avalonia.Controls;
using Avalonia.Controls.Presenters;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Controls;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Motion contract (DESIGN §8): the plan table is the single source of truth.
/// These tests pin the exact numbers, prove reduced motion is a direct state
/// (no transitions left attached, including mid-flight), and keep durations
/// out of XAML. Every test restores the ambient setting.
/// </summary>
[Collection("motion")]
public class MotionTests
{
    private static void RunJobs() => Dispatcher.UIThread.RunJobs();

    /// <summary>Drains the dispatcher and pumps the headless render timer (the
    /// only thing that advances transition clocks) until the condition holds.</summary>
    private static bool PumpUntil(Func<bool> condition, int timeoutMs = 900)
    {
        var deadline = Environment.TickCount64 + timeoutMs;
        while (Environment.TickCount64 < deadline)
        {
            Dispatcher.UIThread.RunJobs();
            AvaloniaHeadlessPlatform.ForceRenderTimerTick();
            if (condition()) return true;
            Thread.Sleep(20);
        }
        Dispatcher.UIThread.RunJobs();
        return condition();
    }

    private static bool IsSilent(Transitions? transitions) =>
        transitions is null || transitions.Count == 0;

    private static DoubleTransition? OpacityFade(Transitions? transitions) =>
        transitions?.OfType<DoubleTransition>()
            .FirstOrDefault(transition => transition.Property == Visual.OpacityProperty);

    [Fact]
    public void FullPlanHasTheExactContractDurations()
    {
        var plan = MotionPlan.Full;

        Assert.True(plan.Animatable);
        Assert.Equal(TimeSpan.FromMilliseconds(120), plan.PageFade);
        Assert.Equal(TimeSpan.FromMilliseconds(160), plan.PaletteFade);
        Assert.Equal(TimeSpan.FromMilliseconds(180), plan.PaletteRise);
        Assert.Equal(TimeSpan.FromMilliseconds(120), plan.HoverBrush);
        Assert.Equal(TimeSpan.FromMilliseconds(180), plan.TraceFade);
        Assert.Equal(TimeSpan.FromMilliseconds(80), plan.PaletteCloseGrace);
    }

    [Fact]
    public void PaletteCloseGraceAndEasingLiveInThePlan()
    {
        // Both used to be literals in the window: the 80ms hold and one
        // `new CubicEaseOut()` per call site.
        Assert.Equal(TimeSpan.FromMilliseconds(80), MotionPlan.Full.PaletteCloseGrace);
        Assert.Equal(TimeSpan.Zero, MotionPlan.Reduced.PaletteCloseGrace);
        Assert.IsType<CubicEaseOut>(MotionPlan.Easing);
    }

    [Fact]
    public void ReducedPlanDisablesEveryAnimation()
    {
        var plan = MotionPlan.Reduced;

        Assert.False(plan.Animatable);
        Assert.Equal(TimeSpan.Zero, plan.PageFade);
        Assert.Equal(TimeSpan.Zero, plan.PaletteFade);
        Assert.Equal(TimeSpan.Zero, plan.PaletteRise);
        Assert.Equal(TimeSpan.Zero, plan.HoverBrush);
        Assert.Equal(TimeSpan.Zero, plan.TraceFade);

        Assert.Equal(MotionPlan.Full, MotionPlan.For(true));
        Assert.Equal(MotionPlan.Reduced, MotionPlan.For(false));
    }

    // Colours live in Styles/Tokens.axaml. App.axaml is the one place that has
    // to hand the accent literal to FluentAvalonia's theme.
    private static readonly HashSet<string> ColourSources =
        new(StringComparer.OrdinalIgnoreCase) { "Tokens.axaml", "App.axaml" };

    // Classes that already pin 12px (Styles/Tokens.axaml); an inline
    // FontSize="12" next to one of them is dead weight.
    private static readonly string[] TwelvePixelClasses =
        ["label", "meta", "mono", "num", "crumb", "eyebrow"];

    // The inline sizes that must stay: they override the 13px TextBlock base
    // (compact buttons, wrapped error text a class does not size). A ratchet:
    // it may shrink, never grow, and a new view starts at zero.
    private static readonly Dictionary<string, int> InlineFontSizeBudget =
        new(StringComparer.OrdinalIgnoreCase)
        {
            ["EpisodeReaderView.axaml"] = 8,
            ["HostsView.axaml"] = 2,
            ["MainWindow.axaml"] = 5,
            ["MemoryView.axaml"] = 16,
            ["ModelsView.axaml"] = 32,
            ["OverviewView.axaml"] = 8,
            ["PersonaView.axaml"] = 3,
            ["RecallView.axaml"] = 9,
            ["SettingsView.axaml"] = 11,
            ["SleepView.axaml"] = 43,
        };

    // A 6-digit literal; the lookahead keeps 8-digit ARGB shadows (#66000000)
    // out of the colour rule.
    private static readonly Regex HexColour =
        new("#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])", RegexOptions.Compiled);

    // One XAML element open tag, quote-aware so a '>' inside an attribute value
    // does not end the tag early.
    private static readonly Regex XamlTag = new(
        "<(?<tag>[A-Za-z][\\w:.]*)(?<attrs>(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*)>",
        RegexOptions.Compiled);

    [Fact]
    public void AppXamlKeepsDurationsColoursAndTypeInSharedStyles()
    {
        // §8: XAML files never repeat a duration; MotionPlan owns every number.
        // The same rule covers colour and type: a literal #RRGGBB or a repeated
        // 12px belongs to Styles/Tokens.axaml. Views keep the inline sizes that
        // genuinely override the 13px TextBlock base, so each file carries a
        // budget; the redundancy check below pins the regression that actually
        // happened here — 12px re-added next to a class that already sets 12px.
        var root = RepoRoot();
        var files = Directory.GetFiles(Path.Combine(root, "app"), "*.axaml", SearchOption.AllDirectories);
        Assert.NotEmpty(files);
        foreach (var file in files)
        {
            var name = Path.GetFileName(file);
            var text = File.ReadAllText(file);
            Assert.False(
                text.Contains("Duration=\"", StringComparison.Ordinal),
                $"{name} declares a transition duration; use MotionPlan instead.");

            if (!ColourSources.Contains(name))
            {
                var hex = HexColour.Match(text);
                Assert.False(
                    hex.Success,
                    $"{name}:{LineOf(text, hex.Index)} writes the literal colour {hex.Value}; " +
                    "add a token to Styles/Tokens.axaml.");
            }

            var matches = XamlTag.Matches(text);
            foreach (Match match in matches)
            {
                var attrs = match.Groups["attrs"].Value;
                if (!attrs.Contains("FontSize=\"12\"", StringComparison.Ordinal)) continue;
                var classesMatch = Regex.Match(attrs, "(?<![\\w.])Classes=\"(?<list>[^\"]*)\"");
                if (!classesMatch.Success) continue;
                var classes = classesMatch.Groups["list"].Value
                    .Split(' ', StringSplitOptions.RemoveEmptyEntries);
                var redundant = match.Groups["tag"].Value switch
                {
                    "TextBlock" => classes.Any(TwelvePixelClasses.Contains),
                    "TextBox" => classes.Contains("mono"),
                    "Button" => classes.Contains("tab"),
                    _ => false,
                };
                Assert.False(
                    redundant,
                    $"{name}:{LineOf(text, match.Index)} sets FontSize=\"12\" on an element whose " +
                    "class already sets 12px; delete the attribute.");
            }

            // The redundancy check above only catches the 12px case; every other
            // inline size is legal but ratcheted, so a view cannot quietly grow
            // another twenty overrides.
            var inline = matches.Count(
                match => match.Groups["attrs"].Value.Contains("FontSize=\"", StringComparison.Ordinal));
            Assert.True(
                inline <= InlineFontSizeBudget.GetValueOrDefault(name),
                $"{name} has {inline} inline FontSize values; the budget is " +
                $"{InlineFontSizeBudget.GetValueOrDefault(name)}. Use a style class first.");
        }
    }

    private static int LineOf(string text, int index)
    {
        var line = 1;
        for (var i = 0; i < index && i < text.Length; i++)
        {
            if (text[i] == '\n') line++;
        }

        return line;
    }

    private static string RepoRoot()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null)
        {
            if (File.Exists(Path.Combine(directory.FullName, "DESIGN.md")) &&
                File.Exists(Path.Combine(directory.FullName, "app", "Engram.App.csproj")))
            {
                return directory.FullName;
            }
            directory = directory.Parent;
        }
        throw new InvalidOperationException("repository root not found from " + AppContext.BaseDirectory);
    }

    [AvaloniaFact]
    public void NavigatingInFullMotionAttachesThe120msFade()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            vm.NavigateAsync("memory").GetAwaiter().GetResult();
            RunJobs();
            RunJobs();

            var host = window.FindControl<ContentControl>("PageHost");
            Assert.NotNull(host);
            var fade = OpacityFade(host.Transitions);
            Assert.NotNull(fade);
            Assert.Equal(MotionPlan.Full.PageFade, fade!.Duration);
            Assert.IsType<CubicEaseOut>(fade.Easing);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void ReducedNavigationLeavesPageHostOpaqueWithoutTransitions()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(true);
            window.Show();
            RunJobs();

            vm.NavigateAsync("memory").GetAwaiter().GetResult();
            RunJobs();

            var host = window.FindControl<ContentControl>("PageHost");
            Assert.NotNull(host);
            Assert.Equal(1, host.Opacity);
            Assert.True(IsSilent(host.Transitions));
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void PaletteCloseKeepsHostVisibleThroughTheFadeAndGraceThenHides()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            var host = window.FindControl<Grid>("PaletteHost");
            var panel = window.FindControl<Border>("PalettePanel");
            Assert.NotNull(host);
            Assert.NotNull(panel);
            Assert.False(host!.IsVisible);

            vm.PaletteOpen = true;
            RunJobs();
            Assert.True(host.IsVisible);
            Assert.True(host.IsHitTestVisible);
            Assert.True(
                PumpUntil(() => panel!.Opacity >= 0.99, 700),
                $"palette never faded in; last opacity={panel?.Opacity}");

            vm.PaletteOpen = false;
            // The overlay must stop eating clicks before it stops painting.
            Assert.True(host.IsVisible);
            Assert.False(host.IsHitTestVisible);

            // 120ms fade + 80ms grace: at 150ms the overlay must still paint.
            // Without the grace the host would be gone by the fade's end.
            Thread.Sleep(150);
            RunJobs();
            Assert.True(host.IsVisible, "palette hid before the fade + grace window elapsed");

            Assert.True(PumpUntil(() => !host.IsVisible, 900), "palette host never hid");
            Assert.Equal(1, panel!.Opacity);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void ReducingMotionMidFlightFinishesThePaletteAndPageStatesNow()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            var host = window.FindControl<Grid>("PaletteHost");
            var panel = window.FindControl<Border>("PalettePanel");
            Assert.NotNull(host);
            Assert.NotNull(panel);

            vm.PaletteOpen = true;
            RunJobs();
            Assert.True(host!.IsVisible);
            vm.PaletteOpen = false;
            RunJobs();

            // Flip while the palette exit is in flight: no animation may survive.
            MotionSettings.SetReducedMotion(true);
            RunJobs();

            Assert.False(host.IsVisible);
            Assert.Equal(1, panel!.Opacity);
            Assert.True(IsSilent(panel.Transitions));

            MotionSettings.SetReducedMotion(false);
            RunJobs();
            vm.NavigateAsync("memory").GetAwaiter().GetResult();
            RunJobs();
            var page = window.FindControl<ContentControl>("PageHost");
            Assert.NotNull(page);
            MotionSettings.SetReducedMotion(true);
            RunJobs();
            Assert.Equal(1, page!.Opacity);
            Assert.True(IsSilent(page.Transitions));
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void TraceMapReplaysThe180msFadeOnInPlaceCollectionChanges()
    {
        var map = new TraceMap { Width = 200, Height = 200 };
        var window = new Window { Content = map, Width = 240, Height = 240 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            var nodes = new ObservableCollection<TraceMapNode>
            {
                new("n1", "证据", 0.5, 0.5, Brushes.Orange, TraceNodeKind.Center),
            };
            map.Nodes = nodes;
            RunJobs();
            Assert.True(PumpUntil(() => map.Opacity == 1), "trace map never settled after first render");

            // The VM appends evidence to the same list; the collection change
            // must replay the contract fade, not just repaint.
            nodes.Add(new TraceMapNode("n2", "邻居", 0.3, 0.3, Brushes.SeaGreen, TraceNodeKind.Neighbor));
            RunJobs();
            var fade = OpacityFade(map.Transitions);
            Assert.NotNull(fade);
            Assert.Equal(MotionPlan.Full.TraceFade, fade!.Duration);
            Assert.IsType<CubicEaseOut>(fade.Easing);

            Assert.True(PumpUntil(() => map.Opacity == 1), "trace map never settled after replay");
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void TraceMapFadesInOnlyWhenMotionEnabled()
    {
        var map = new TraceMap { Width = 200, Height = 200 };
        var window = new Window { Content = map, Width = 240, Height = 240 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            map.Nodes =
            [
                new TraceMapNode("n1", "证据", 0.5, 0.5, Brushes.Orange, TraceNodeKind.Center),
            ];
            RunJobs();

            var fade = OpacityFade(map.Transitions);
            Assert.NotNull(fade);
            Assert.Equal(MotionPlan.Full.TraceFade, fade!.Duration);
            Assert.True(PumpUntil(() => map.Opacity == 1), "trace map never reached full opacity");

            MotionSettings.SetReducedMotion(true);
            RunJobs();

            map.Nodes =
            [
                new TraceMapNode("n2", "证据", 0.4, 0.4, Brushes.SeaGreen, TraceNodeKind.Center),
            ];
            RunJobs();

            Assert.True(IsSilent(map.Transitions));
            Assert.Equal(1, map.Opacity);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void ListItemBrushTransitionIsExactly120msAndRemovedInReduced()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            // The window content is the shell grid; a real ListBox is attached so
            // the style that MainWindow installs for ListBoxItem is exercised.
            var root = window.Content as Grid;
            Assert.NotNull(root);
            var list = new ListBox
            {
                Width = 180,
                Height = 160,
                ItemsSource = new[] { "alpha", "beta" },
            };
            Grid.SetRow(list, 2);
            Grid.SetColumn(list, 1);
            root!.Children.Add(list);
            RunJobs();
            RunJobs();

            var item = list.GetVisualDescendants().OfType<ListBoxItem>().FirstOrDefault();
            Assert.NotNull(item);
            var presenter = item!.GetVisualDescendants().OfType<ContentPresenter>().FirstOrDefault();
            Assert.NotNull(presenter);

            // The hover/selected setters target the item's ContentPresenter, so
            // that element carries the transition; the item itself is silent.
            Assert.True(IsSilent(item.Transitions));
            var brush = presenter!.Transitions?.OfType<BrushTransition>().FirstOrDefault();
            Assert.NotNull(brush);
            Assert.Equal(MotionPlan.Full.HoverBrush, brush!.Duration);
            Assert.Equal(TimeSpan.FromMilliseconds(120), brush.Duration);
            Assert.IsType<CubicEaseOut>(brush.Easing);

            MotionSettings.SetReducedMotion(true);
            RunJobs();

            Assert.True(IsSilent(presenter.Transitions));

            MotionSettings.SetReducedMotion(false);
            RunJobs();
            var restored = presenter.Transitions?.OfType<BrushTransition>().FirstOrDefault();
            Assert.NotNull(restored);
            Assert.Equal(TimeSpan.FromMilliseconds(120), restored!.Duration);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void PageFadePassesThroughAMidpoint()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            vm.NavigateAsync("memory").GetAwaiter().GetResult();

            var host = window.FindControl<ContentControl>("PageHost");
            Assert.NotNull(host);

            // The transition only starts on the first pumped tick; sample inside
            // the 120ms window rather than at the endpoints. Seed a tick first
            // so the headless clock's next delta is small even on a cold start;
            // a large delta would jump the fade straight to its end.
            AvaloniaHeadlessPlatform.ForceRenderTimerTick();
            var sawMidpoint = PumpUntil(() => host!.Opacity is > 0 and < 1, 120);
            Assert.True(sawMidpoint, $"no midpoint opacity; last={host!.Opacity}");
            Assert.True(PumpUntil(() => host!.Opacity == 1), "page never settled at full opacity");
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [Fact]
    public void ApplyFullStaysReducedWhenOsAnimationsAreOff()
    {
        WithOsDetection(false, () =>
        {
            MotionSettings.Apply("full");
            Assert.False(MotionSettings.Enabled);
        });
    }

    [Fact]
    public void ApplyFullEnablesMotionWhenOsAnimationsAreOn()
    {
        WithOsDetection(true, () =>
        {
            MotionSettings.Apply("full");
            Assert.True(MotionSettings.Enabled);
        });
    }

    [Fact]
    public void ApplyReducedDisablesMotionEvenWhenOsAnimationsAreOn()
    {
        WithOsDetection(true, () =>
        {
            MotionSettings.Apply("reduced");
            Assert.False(MotionSettings.Enabled);
        });
    }

    [Fact]
    public void ApplyNullKeepsFullSettingButStillHonorsOsGate()
    {
        WithOsDetection(false, () =>
        {
            MotionSettings.Apply(null);
            Assert.False(MotionSettings.Enabled);
        });
        WithOsDetection(true, () =>
        {
            MotionSettings.Apply(null);
            Assert.True(MotionSettings.Enabled);
        });
    }

    /// <summary>Forces the OS probe for the duration of one assertion body and
    /// restores both the probe seam and the ambient enabled state.</summary>
    private static void WithOsDetection(bool osAnimationsOn, Action body)
    {
        var previousOverride = MotionSettings.DetectionOverride;
        var wasEnabled = MotionSettings.Enabled;
        try
        {
            MotionSettings.DetectionOverride = () => osAnimationsOn;
            body();
        }
        finally
        {
            MotionSettings.DetectionOverride = previousOverride;
            MotionSettings.SetReducedMotion(!wasEnabled);
        }
    }

    /// <summary>
    /// ClipToBounds on the shell containers is what makes a restore repaint all
    /// of its stale regions instead of only the one under the pointer
    /// (Avalonia #20308); losing it silently brings back "controls vanish until
    /// the mouse moves".
    /// </summary>
    [AvaloniaFact]
    public void ShellContainersClipSoARestoreCannotLeaveStaleRegions()
    {
        var window = new MainWindow { Width = 1360, Height = 860 };
        try
        {
            window.Show();
            RunJobs();
            Assert.True(window.FindControl<Grid>("ShellContent")?.ClipToBounds);
            Assert.True(window.FindControl<ContentControl>("PageHost")?.ClipToBounds);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void RestoreFromMinimizedSettlesAPageFadeCaughtInFlight()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();
            var page = window.FindControl<ContentControl>("PageHost");
            Assert.NotNull(page);

            // Start a navigation, then minimize/restore while its 120ms fade is
            // still in flight. A transition that never finishes would keep the
            // page at its stale start opacity for as long as the window lived.
            var navigating = vm.NavigateAsync("memory");
            RunJobs();
            window.WindowState = WindowState.Minimized;
            RunJobs();
            window.WindowState = WindowState.Normal;
            RunJobs();
            navigating.GetAwaiter().GetResult();

            Assert.Equal(1, page!.Opacity);
            Assert.True(IsSilent(page.Transitions));
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void RestoreKeepsAnOpenPaletteVisibleAndModal()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();
            var host = window.FindControl<Grid>("PaletteHost");
            var panel = window.FindControl<Border>("PalettePanel");
            var shell = window.FindControl<Grid>("ShellContent");
            Assert.NotNull(host);
            Assert.NotNull(panel);
            Assert.NotNull(shell);

            vm.PaletteOpen = true;
            RunJobs();
            RunJobs();
            Assert.True(host!.IsVisible);
            Assert.False(shell!.IsHitTestVisible);

            window.WindowState = WindowState.Minimized;
            RunJobs();
            window.WindowState = WindowState.Normal;
            RunJobs();

            Assert.True(host.IsVisible);
            Assert.True(host.IsHitTestVisible);
            Assert.Equal(1, panel!.Opacity);
            Assert.True(IsSilent(panel.Transitions), "restoring must land the palette at its resting state, not mid-fade");
            Assert.False(shell.IsHitTestVisible, "restoring must not hand input back while the palette is modal");
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void RestoreCompletesAHalfHiddenPaletteInsteadOfLeavingItPainted()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();
            var host = window.FindControl<Grid>("PaletteHost");
            var panel = window.FindControl<Border>("PalettePanel");
            Assert.NotNull(host);
            Assert.NotNull(panel);

            vm.PaletteOpen = true;
            RunJobs();
            Assert.True(PumpUntil(() => panel!.Opacity >= 0.99, 700), "palette never faded in");

            // Closing starts a fade-out plus a grace window; minimizing mid-way
            // must not resurrect the overlay when the window comes back.
            vm.PaletteOpen = false;
            RunJobs();
            Assert.True(host!.IsVisible);

            window.WindowState = WindowState.Minimized;
            RunJobs();
            window.WindowState = WindowState.Normal;
            RunJobs();

            Assert.False(host.IsVisible);
            Assert.Equal(1, panel!.Opacity);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }
}
