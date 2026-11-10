using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Headless.XUnit;
using Avalonia.Media;
using Avalonia.Threading;
using Engram.App.Controls;
using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// The brushes a page holds are token lookups, not constructor-time constants:
/// a theme flip drops Display's token cache and every live view model rebuilds
/// its rows. These tests pin that contract (DESIGN §2; the old bug left the
/// status ticks and the quote wash on the dark palette after switching).
/// </summary>
[Collection("motion")]
public class ThemeBrushTests
{
    private static Color ColorOf(IBrush brush) => Assert.IsType<SolidColorBrush>(brush).Color;

    private static void Restore() => ThemeService.Apply("dark");

    private static void Pump() => Dispatcher.UIThread.RunJobs();

    [AvaloniaFact]
    public void HostsRowBrushFollowsTheThemeSwitch()
    {
        try
        {
            ThemeService.Apply("dark");
            var vm = new HostsViewModel();
            vm.Apply(new HostsDto("/home", [
                new HostRowDto("dsh", Label: "DSH", Detected: true, Maturity: "verified", Installed: true),
            ]));

            var dark = ColorOf(vm.Rows.Single().MaturityBrush);
            Assert.Equal(Color.Parse("#7FA88F"), dark);

            ThemeService.Apply("light");
            Pump();

            var light = ColorOf(vm.Rows.Single().MaturityBrush);
            Assert.Equal(Color.Parse("#2E6A4C"), light);
            Assert.NotEqual(dark, light);
        }
        finally
        {
            Restore();
        }
    }

    [AvaloniaFact]
    public void HighlightedQuoteRebuildsItsRunsOnThemeSwitch()
    {
        var block = new HighlightTextBlock
        {
            Segments = [new HighlightSegment("引文", true)],
        };
        var window = new Window { Content = block };
        try
        {
            ThemeService.Apply("dark");
            window.Show();
            Pump();

            var dark = ColorOf(Assert.IsType<Run>(block.Inlines![0]).Foreground!);
            Assert.Equal(Color.Parse("#F0D3B6"), dark);

            ThemeService.Apply("light");
            Pump();

            var light = ColorOf(Assert.IsType<Run>(block.Inlines![0]).Foreground!);
            Assert.Equal(Color.Parse("#7A4118"), light);
            Assert.NotEqual(dark, light);
        }
        finally
        {
            window.Close();
            Restore();
        }
    }
}
