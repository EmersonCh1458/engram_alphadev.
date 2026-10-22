using Avalonia;
using Avalonia.Animation;
using Avalonia.Controls;
using Avalonia.Controls.Presenters;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Controls;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Motion contract: the plan table is the single source of truth, and the
/// reduced plan must be observable in the tree (no transitions left attached),
/// not just "shorter". Every test restores the ambient setting.
/// </summary>
[Collection("motion")]
public class MotionTests
{
    private static readonly TimeSpan Min = TimeSpan.FromMilliseconds(120);
    private static readonly TimeSpan Max = TimeSpan.FromMilliseconds(200);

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

    [Fact]
    public void FullPlanDurationsStayWithin120To200Ms()
    {
        var plan = MotionPlan.Full;

        Assert.True(plan.Animatable);
        foreach (var duration in new[]
                 {
                     plan.PageFade, plan.PaletteFade, plan.PaletteRise,
                     plan.HoverBrush, plan.TraceFade,
                 })
        {
            Assert.InRange(duration, Min, Max);
        }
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

    [AvaloniaFact]
    public void NavigatingInFullMotionAttachesFadeTransition()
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
            Assert.NotNull(host.Transitions);
            var fade = host.Transitions!.OfType<DoubleTransition>()
                .FirstOrDefault(transition => transition.Property == Visual.OpacityProperty);
            Assert.NotNull(fade);
            Assert.InRange(fade!.Duration, Min, Max);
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
    public void PaletteCloseKeepsHostVisibleThenHides()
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
            // The open path fades in asynchronously; the headless clock only
            // advances while the render timer is pumped, so assert the settled
            // value rather than sampling mid-fade.
            Assert.True(
                PumpUntil(() => panel!.Opacity >= 0.99, 700),
                $"palette never faded in; last opacity={panel?.Opacity}");

            vm.PaletteOpen = false;
            // The overlay must stop eating clicks before it stops painting.
            Assert.True(host.IsVisible);
            Assert.False(host.IsHitTestVisible);

            Assert.True(PumpUntil(() => !host.IsVisible, 900), "palette host never hid");
            Assert.Equal(1, panel.Opacity);
        }
        finally
        {
            window.Close();
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void ReducedPaletteCloseHidesImmediately()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(true);
            window.Show();
            RunJobs();

            var host = window.FindControl<Grid>("PaletteHost");
            var panel = window.FindControl<Border>("PalettePanel");
            Assert.NotNull(host);
            Assert.NotNull(panel);

            vm.PaletteOpen = true;
            RunJobs();
            Assert.True(host!.IsVisible);
            Assert.Equal(1, panel!.Opacity);
            Assert.True(IsSilent(panel.Transitions));

            vm.PaletteOpen = false;
            Assert.False(host.IsVisible);
            Assert.False(host.IsHitTestVisible);
            Assert.Equal(1, panel.Opacity);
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
                new TraceMapNode("n1", "证据", 0.5, 0.5, Avalonia.Media.Brushes.Orange, TraceNodeKind.Center),
            ];
            RunJobs();

            Assert.False(IsSilent(map.Transitions));
            var fade = map.Transitions!.OfType<DoubleTransition>()
                .FirstOrDefault(transition => transition.Property == Visual.OpacityProperty);
            Assert.NotNull(fade);
            Assert.InRange(fade!.Duration, Min, Max);
            Assert.True(PumpUntil(() => map.Opacity == 1), "trace map never reached full opacity");

            MotionSettings.SetReducedMotion(true);
            RunJobs();

            map.Nodes =
            [
                new TraceMapNode("n2", "证据", 0.4, 0.4, Avalonia.Media.Brushes.SeaGreen, TraceNodeKind.Center),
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
    public void ListItemBrushTransitionIs120msAndRemovedInReduced()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            MotionSettings.SetReducedMotion(false);
            window.Show();
            RunJobs();

            // The window content is the shell grid; a real ListBox is attached so
            // the style that Tokens.axaml applies to ListBoxItem is exercised.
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
            Assert.InRange(brush!.Duration, Min, Max);

            MotionSettings.SetReducedMotion(true);
            RunJobs();

            Assert.True(IsSilent(presenter.Transitions));

            MotionSettings.SetReducedMotion(false);
            RunJobs();
            var restored = presenter.Transitions?.OfType<BrushTransition>().FirstOrDefault();
            Assert.NotNull(restored);
            Assert.InRange(restored!.Duration, Min, Max);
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
}
