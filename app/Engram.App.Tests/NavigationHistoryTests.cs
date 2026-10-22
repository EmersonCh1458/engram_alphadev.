using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

public class NavigationHistoryTests
{
    [Fact]
    public void BackAndForwardMoveBetweenEntries()
    {
        var history = new NavigationHistory();
        var overview = new NavigationEntry("overview", null);
        var memory = new NavigationEntry("memory", "node_a");

        history.Record(overview);
        Assert.True(history.CanGoBack);
        Assert.False(history.CanGoForward);

        var back = history.GoBack(memory);
        Assert.Equal(overview, back);
        Assert.False(history.CanGoBack);
        Assert.True(history.CanGoForward);

        var forward = history.GoForward(overview);
        Assert.Equal(memory, forward);
        Assert.True(history.CanGoBack);
        Assert.False(history.CanGoForward);
    }

    [Fact]
    public void RecordingDropsForwardStackAndDeduplicatesConsecutiveEntries()
    {
        var history = new NavigationHistory();
        history.Record(new NavigationEntry("overview", null));
        history.Record(new NavigationEntry("overview", null));
        Assert.True(history.GoBack(new NavigationEntry("memory", null)) is not null);
        Assert.True(history.CanGoForward);

        history.Record(new NavigationEntry("sleep", null));
        Assert.False(history.CanGoForward);
    }

    [Fact]
    public void StackIsBounded()
    {
        var history = new NavigationHistory();
        for (var i = 0; i < 80; i++) history.Record(new NavigationEntry("memory", $"node_{i}"));
        var count = 0;
        var current = new NavigationEntry("overview", null);
        while (history.CanGoBack)
        {
            var target = history.GoBack(current);
            if (target is null) break;
            current = target;
            count++;
        }
        Assert.Equal(50, count);
    }
}
