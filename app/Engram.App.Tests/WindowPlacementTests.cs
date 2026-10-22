using Avalonia;
using Engram.App.Services;
using Xunit;

namespace Engram.App.Tests;

public sealed class WindowPlacementTests
{
    [Fact]
    public void ClampKeepsTheWindowInsideTheWorkArea()
    {
        var state = new WindowPlacementState(2400, 1800, 50, 50, false);
        var clamped = WindowPlacement.Clamp(state, new PixelRect(0, 0, 1366, 728), 1);

        Assert.Equal(1334, clamped.Width);
        Assert.Equal(696, clamped.Height);
        Assert.Equal(32, clamped.X);
        Assert.Equal(32, clamped.Y);
    }

    [Fact]
    public void ClampEnforcesTheMinimumSizeWhenTheScreenAllowsIt()
    {
        var state = new WindowPlacementState(640, 360, 100, 100, false);
        var clamped = WindowPlacement.Clamp(state, new PixelRect(0, 0, 1920, 1040), 1);

        Assert.Equal(WindowPlacement.MinWidth, clamped.Width);
        Assert.Equal(WindowPlacement.MinHeight, clamped.Height);
    }

    [Fact]
    public void StoredPositionFromAnotherMonitorIsPulledBack()
    {
        var state = new WindowPlacementState(1100, 700, -2400, 1400, false);
        var clamped = WindowPlacement.Clamp(state, new PixelRect(0, 0, 1366, 728), 1);

        Assert.InRange(clamped.X, 0, 266);
        Assert.InRange(clamped.Y, 0, 32);
    }

    [Fact]
    public void DefaultIsCenteredAndNeverLargeForASmallScreen()
    {
        var state = WindowPlacement.Default(new PixelRect(0, 0, 1366, 728), 1);

        Assert.Equal(1302, state.Width);
        Assert.Equal(664, state.Height);
        Assert.Equal(32, state.X);
        Assert.Equal(32, state.Y);
    }
}
