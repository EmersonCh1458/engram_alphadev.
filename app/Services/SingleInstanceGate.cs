using System.Threading;

namespace Engram.App.Services;

/// <summary>
/// One desktop process per Windows session. Two Engram windows would each
/// spawn a sidecar, so the second launch exits instead of competing for the
/// same home, database and port range.
/// </summary>
internal sealed class SingleInstanceGate : IDisposable
{
    internal const string DefaultName = @"Local\Engram.App.SingleInstance";

    private readonly Mutex _mutex;

    private SingleInstanceGate(Mutex mutex) => _mutex = mutex;

    /// <summary>Returns null when another process already owns the gate.</summary>
    public static SingleInstanceGate? TryAcquire(string name = DefaultName)
    {
        var mutex = new Mutex(initiallyOwned: true, name, out var createdNew);
        if (!createdNew)
        {
            mutex.Dispose();
            return null;
        }
        return new SingleInstanceGate(mutex);
    }

    public void Dispose()
    {
        try
        {
            _mutex.ReleaseMutex();
        }
        catch (ApplicationException)
        {
            // Not owned (for example after a failed startup): nothing to release.
        }
        _mutex.Dispose();
    }
}
