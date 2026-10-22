namespace Engram.App.Services;

/// <summary>What the shell believes about the sidecar link right now.</summary>
public enum CoreLinkState
{
    Connected,
    Disconnected,
    Reconnecting,
}

/// <summary>
/// Watches the sidecar after a successful start: probes <c>GetCoreAsync</c> on a
/// fixed cadence, flips to <see cref="CoreLinkState.Disconnected"/> when the
/// probe fails, then retries the guarded initialization with a bounded backoff
/// (1s, 2s, 5s, 5s, …).
///
/// The loop runs on the synchronization context that called <see cref="Start"/>,
/// so in the app the state changes arrive on the UI thread and the view model
/// can update bound properties directly. Tests inject a synchronous delay to
/// drive the state machine without waiting on wall-clock time.
/// </summary>
public sealed class CoreLinkMonitor : IDisposable
{
    public static readonly TimeSpan DefaultPollInterval = TimeSpan.FromSeconds(3);
    public static readonly TimeSpan DefaultProbeTimeout = TimeSpan.FromSeconds(5);

    private static readonly TimeSpan[] DefaultBackoff =
    [
        TimeSpan.FromSeconds(1),
        TimeSpan.FromSeconds(2),
        TimeSpan.FromSeconds(5),
    ];

    private readonly Func<ICoreClient?> _client;
    private readonly Func<CancellationToken, Task<bool>> _reconnect;
    private readonly TimeSpan _pollInterval;
    private readonly TimeSpan _probeTimeout;
    private readonly IReadOnlyList<TimeSpan> _backoff;
    private readonly Func<TimeSpan, CancellationToken, Task> _delay;

    private CancellationTokenSource? _cts;
    private Task? _loop;
    private bool _disposed;

    public CoreLinkMonitor(
        Func<ICoreClient?> client,
        Func<CancellationToken, Task<bool>> reconnect,
        TimeSpan? pollInterval = null,
        TimeSpan? probeTimeout = null,
        IReadOnlyList<TimeSpan>? backoff = null,
        Func<TimeSpan, CancellationToken, Task>? delay = null)
    {
        _client = client;
        _reconnect = reconnect;
        _pollInterval = pollInterval ?? DefaultPollInterval;
        _probeTimeout = probeTimeout ?? DefaultProbeTimeout;
        _backoff = backoff is { Count: > 0 } ? backoff : DefaultBackoff;
        _delay = delay ?? Task.Delay;
    }

    public CoreLinkState State { get; private set; } = CoreLinkState.Connected;

    public event Action<CoreLinkState>? StateChanged;

    /// <summary>The loop task; completes when the monitor is disposed.</summary>
    public Task Completion => _loop ?? Task.CompletedTask;

    public void Start()
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (_loop is not null) return;
        _cts = new CancellationTokenSource();
        _loop = MonitorAsync(_cts.Token);
    }

    private async Task MonitorAsync(CancellationToken ct)
    {
        try
        {
            while (!ct.IsCancellationRequested)
            {
                await _delay(_pollInterval, ct);
                ct.ThrowIfCancellationRequested();

                var client = _client();
                if (client is not null && await ProbeAsync(client, ct))
                {
                    SetState(CoreLinkState.Connected);
                    continue;
                }

                SetState(CoreLinkState.Disconnected);

                for (var attempt = 0; !ct.IsCancellationRequested; attempt++)
                {
                    var wait = _backoff[Math.Min(attempt, _backoff.Count - 1)];
                    await _delay(wait, ct);
                    ct.ThrowIfCancellationRequested();

                    SetState(CoreLinkState.Reconnecting);
                    if (await TryReconnectAsync(ct))
                    {
                        SetState(CoreLinkState.Connected);
                        break;
                    }
                }
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            // Window closed: polling and retries stop with it.
        }
        finally
        {
            _cts?.Dispose();
        }
    }

    private async Task<bool> ProbeAsync(ICoreClient client, CancellationToken ct)
    {
        using var probe = CancellationTokenSource.CreateLinkedTokenSource(ct);
        probe.CancelAfter(_probeTimeout);
        try
        {
            await client.GetCoreAsync(probe.Token);
            return true;
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch
        {
            // A dead process, a 500, a timeout: all mean the same to the shell.
            return false;
        }
    }

    private async Task<bool> TryReconnectAsync(CancellationToken ct)
    {
        try
        {
            return await _reconnect(ct);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch
        {
            return false;
        }
    }

    private void SetState(CoreLinkState state)
    {
        if (State == state) return;
        State = state;
        StateChanged?.Invoke(state);
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _cts?.Cancel();
    }
}
