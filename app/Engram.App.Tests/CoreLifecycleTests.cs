using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Shell lifecycle: one sidecar start per initialize storm, and a link monitor
/// that notices a dead sidecar and retries on a bounded schedule. The monitor
/// tests inject a synchronous delay, so they exercise the state machine without
/// waiting on the real 3s poll.
/// </summary>
[Collection("motion")]
public class CoreLifecycleTests
{
    [Fact]
    public async Task ConcurrentInitializeCallsStartTheSidecarOnce()
    {
        var started = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var calls = 0;
        var client = new FakeCoreClient
        {
            // Motion must not be applied here; that would leak into MotionTests.
            GetSettingsHandler = _ =>
                Task.FromException<SettingsEnvelope>(new InvalidOperationException("no settings")),
        };
        var vm = new MainWindowViewModel(async ct =>
        {
            Interlocked.Increment(ref calls);
            await started.Task.WaitAsync(ct);
            return client;
        });

        try
        {
            var first = vm.InitializeAsync();
            var second = vm.InitializeAsync();

            // Only the winner reached the launcher, which is now parked.
            Assert.Equal(1, Volatile.Read(ref calls));

            started.SetResult();
            await Task.WhenAll(first, second).WaitAsync(
                TimeSpan.FromSeconds(10), TestContext.Current.CancellationToken);

            Assert.Equal(1, Volatile.Read(ref calls));
            Assert.True(vm.IsConnected);
            Assert.True(vm.IsCoreAlive);
            Assert.Equal("", vm.ShellError);
        }
        finally
        {
            vm.Dispose();
        }
    }

    [Fact]
    public async Task MonitorFlipsDisconnectedThenRecoversOnTheBackoffSchedule()
    {
        var client = new FakeCoreClient
        {
            GetCoreHandler = _ => Task.FromException<CoreInfo>(new IOException("sidecar died")),
        };
        var delays = new List<TimeSpan>();
        var states = new List<CoreLinkState>();
        var attempts = 0;

        CoreLinkMonitor? monitor = null;
        monitor = new CoreLinkMonitor(
            () => client,
            _ =>
            {
                attempts++;
                return Task.FromResult(attempts >= 3);
            },
            delay: (delay, _) =>
            {
                delays.Add(delay);
                return Task.CompletedTask;
            });
        monitor.StateChanged += state =>
        {
            states.Add(state);
            if (state == CoreLinkState.Connected) monitor!.Dispose();
        };

        monitor.Start();
        await monitor.Completion.WaitAsync(
            TimeSpan.FromSeconds(10), TestContext.Current.CancellationToken);

        Assert.Equal(3, attempts);
        Assert.Equal(
            new[] { 3d, 1d, 2d, 5d },
            delays.Select(delay => delay.TotalSeconds).ToArray());
        Assert.Equal(
            new[] { CoreLinkState.Disconnected, CoreLinkState.Reconnecting, CoreLinkState.Connected },
            states);
    }

    [Fact]
    public async Task MonitorCapsTheBackoffAtFiveSeconds()
    {
        var client = new FakeCoreClient
        {
            GetCoreHandler = _ => Task.FromException<CoreInfo>(new IOException("sidecar died")),
        };
        var waits = new List<TimeSpan>();
        var attempts = 0;

        CoreLinkMonitor? monitor = null;
        monitor = new CoreLinkMonitor(
            () => client,
            _ =>
            {
                attempts++;
                if (attempts >= 6) monitor!.Dispose();
                return Task.FromResult(false);
            },
            delay: (delay, _) =>
            {
                waits.Add(delay);
                return Task.CompletedTask;
            });

        monitor.Start();
        await monitor.Completion.WaitAsync(
            TimeSpan.FromSeconds(10), TestContext.Current.CancellationToken);

        Assert.Equal(6, attempts);
        Assert.Equal(
            new[] { 3d, 1d, 2d, 5d, 5d, 5d, 5d },
            waits.Select(wait => wait.TotalSeconds).ToArray());
    }
}
