using Engram.App.Services;
using Xunit;

namespace Engram.App.Tests;

/// <summary>WP2 safety net: secrets never reach the app log, and the desktop
/// app refuses a second instance instead of spawning a competing sidecar.</summary>
public sealed class Wp2SafetyTests
{
    [Fact]
    public void HandshakeLogRedactsTheLoopbackToken()
    {
        const string token = "local-secret-token";
        var handshake =
            "{\"port\":8123,\"token\":\"" + token + "\",\"home\":\"C:\\\\h\",\"pid\":1}";

        var redacted = CoreProcess.RedactHandshake(handshake);

        Assert.DoesNotContain(token, redacted, StringComparison.Ordinal);
        Assert.Contains("\"token\":\"<redacted>\"", redacted, StringComparison.Ordinal);
        Assert.Contains("\"port\":8123", redacted, StringComparison.Ordinal);
    }

    [Fact]
    public void UnparseableHandshakeIsNeverEchoed()
    {
        Assert.Equal("<unparsed handshake>", CoreProcess.RedactHandshake("not json"));
    }

    [Fact]
    public void SecondInstanceGateIsRefused()
    {
        var name = @"Local\Engram.App.Tests." + Guid.NewGuid().ToString("N");
        using var first = SingleInstanceGate.TryAcquire(name);
        Assert.NotNull(first);

        using var second = SingleInstanceGate.TryAcquire(name);

        Assert.Null(second);
    }
}
