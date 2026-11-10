using System.Diagnostics;
using System.Text.Json;
using Engram.App.Models;

namespace Engram.App.Services;

/// <summary>
/// Starts `engram serve` as a sidecar and reads its one-line JSON handshake.
/// The core stays a plain Python process; the app never embeds it.
///
/// It forwards the small <see cref="ICoreClient"/> surface because the shell
/// holds one object for both the wire calls and the process lifetime; a test
/// double can implement that interface without starting Python.
/// </summary>
public sealed class CoreProcess : ICoreClient
{
    private readonly Process? _process;
    private readonly List<string> _log;
    private readonly object _logGate;

    private CoreProcess(
        Process? process, CoreClient client, string home, List<string> log, object logGate)
    {
        _process = process;
        Client = client;
        Home = home;
        _log = log;
        _logGate = logGate;
    }

    public CoreClient Client { get; }
    public string Home { get; }
    public string BaseUrl => Client.BaseUrl;

    public Task<CoreInfo> GetCoreAsync(CancellationToken ct = default) =>
        Client.GetCoreAsync(ct);

    public Task<SettingsEnvelope> GetSettingsAsync(CancellationToken ct = default) =>
        Client.GetSettingsAsync(ct);

    public Task<SettingsSaveResult> SaveSettingsAsync(
        SettingsDto settings, CancellationToken ct = default) =>
        Client.SaveSettingsAsync(settings, ct);

    public Task<NodesPage> GetNodesAsync(
        string? query = null, string? type = null, string? status = null,
        string? host = null, bool activeOnly = false, int limit = 100, int offset = 0,
        CancellationToken ct = default) =>
        Client.GetNodesAsync(query, type, status, host, activeOnly, limit, offset, ct);

    public Task<ModelStateDto> GetModelsAsync(CancellationToken ct = default) =>
        Client.GetModelsAsync(ct);

    public Task<ModelsSaveResultDto> SaveModelsAsync(string json, CancellationToken ct = default) =>
        Client.SaveModelsAsync(json, ct);

    public Task<BrowseResultDto> BrowseModelsAsync(string path, CancellationToken ct = default) =>
        Client.BrowseModelsAsync(path, ct);

    public Task<ModelsScanDto> ScanModelsAsync(string root, CancellationToken ct = default) =>
        Client.ScanModelsAsync(root, ct);

    public Task<MigrationStartDto> PlanMigrationAsync(string json, CancellationToken ct = default) =>
        Client.PlanMigrationAsync(json, ct);

    public Task<MigrationStartDto> StartMigrationAsync(string json, CancellationToken ct = default) =>
        Client.StartMigrationAsync(json, ct);

    public Task<MigrationStatusDto> GetMigrationAsync(string jobId, CancellationToken ct = default) =>
        Client.GetMigrationAsync(jobId, ct);

    /// <summary>
    /// Where the sidecar transcript goes. Keeping it on disk (not only in
    /// memory) is what makes a failure diagnosable *after* the fact: the app
    /// has no console, so this file is the only witness.
    /// </summary>
    public static string LogPath => Path.Combine(Path.GetTempPath(), "engram-app.log");

    /// <summary>
    /// The tail of the sidecar's output. `serve` logs requests and tracebacks
    /// there; draining the pipe and throwing it away made a failed Core start
    /// undiagnosable from the UI (one opaque line, no cause).
    /// </summary>
    public string LogTail(int lines = 4)
    {
        lock (_logGate)
        {
            if (_log.Count == 0) return "";
            return string.Join(" | ", _log.Skip(Math.Max(0, _log.Count - lines)));
        }
    }

    public static async Task<CoreProcess> StartAsync(CancellationToken ct = default)
    {
        // A shipped bundle carries its own Python under runtime/python/; prefer
        // it over PATH so double-clicking the app cannot pick up an unrelated
        // interpreter. ENGRAM_PYTHON still wins for development.
        var bundledPython = Path.Combine(AppContext.BaseDirectory, "runtime", "python", "python.exe");
        var configuredPython = Environment.GetEnvironmentVariable("ENGRAM_PYTHON");
        var python = string.IsNullOrWhiteSpace(configuredPython)
            ? (File.Exists(bundledPython) ? bundledPython : "python")
            : configuredPython;
        var bundled = File.Exists(bundledPython)
            && string.Equals(Path.GetFullPath(python), Path.GetFullPath(bundledPython), StringComparison.OrdinalIgnoreCase);
        var repo = bundled ? AppContext.BaseDirectory : FindRepo();
        var home = Environment.GetEnvironmentVariable("ENGRAM_HOME") ?? "";

        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = repo,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        info.ArgumentList.Add("-m");
        info.ArgumentList.Add("engram");
        if (!string.IsNullOrWhiteSpace(home))
        {
            // `--home` belongs to engram, not to the Python interpreter. Putting
            // it before `-m` makes Python itself reject the launch.
            info.ArgumentList.Add("--home");
            info.ArgumentList.Add(home);
        }
        info.ArgumentList.Add("serve");
        info.ArgumentList.Add("--port");
        info.ArgumentList.Add("0");
        info.ArgumentList.Add("--no-open");
        info.ArgumentList.Add("--print-endpoint");

        if (bundled)
        {
            // The embeddable runtime is isolated from PATH; point it at the
            // bundle root so `-m engram` and relative web assets resolve.
            info.Environment["ENGRAM_REPO"] = repo;
        }

        AppendToLog("start: python=" + python + " bundled=" + bundled
            + " home=" + (string.IsNullOrWhiteSpace(home) ? "(default)" : home) + " repo=" + repo);
        var process = Process.Start(info) ?? throw new InvalidOperationException("无法启动 python 进程");

        try
        {
            // Both pipes must be drained for the whole life of the sidecar. The
            // serve process logs every request to stderr; a full pipe blocks the
            // Python process and every later request hangs behind it. Drain line by
            // line and discard: ReadToEnd would retain the entire session in memory.
            var logLines = new List<string>();
            var logGate = new object();
            void KeepLine(string line)
            {
                if (string.IsNullOrWhiteSpace(line)) return;
                lock (logGate)
                {
                    logLines.Add(line.Trim());
                    // Bounded: the sidecar logs every request for the whole session.
                    if (logLines.Count > 40) logLines.RemoveRange(0, logLines.Count - 40);
                }
                AppendToLog(line.Trim());
            }

            _ = DrainAsync(process.StandardError, KeepLine);
            AppendToLog("spawn: " + python + " " + string.Join(" ", info.ArgumentList) + " | cwd=" + repo);
            var handshake = await ReadHandshakeAsync(process, ct).ConfigureAwait(false);
            if (handshake is not null) AppendToLog("handshake: " + RedactHandshake(handshake));
            if (handshake is null)
            {
                throw new InvalidOperationException(
                    "Core 没有输出握手行。确认 `python -m engram serve --print-endpoint` 可用，或检查 ENGRAM_PYTHON。");
            }
            _ = DrainAsync(process.StandardOutput, line => { if (!line.StartsWith("{")) KeepLine(line); });

            using var doc = JsonDocument.Parse(handshake);
            var port = doc.RootElement.GetProperty("port").GetInt32();
            var token = doc.RootElement.GetProperty("token").GetString() ?? "";
            var resolvedHome = doc.RootElement.TryGetProperty("home", out var h) ? h.GetString() ?? "" : home;
            var client = new CoreClient($"http://127.0.0.1:{port}", token);
            return new CoreProcess(process, client, resolvedHome, logLines, logGate);
        }
        catch (Exception failure)
        {
            AppendToLog("failure: " + failure.GetType().Name + ": " + failure.Message);
            // A failed handshake, a canceled startup, or bad JSON must not leave
            // a serve process holding a port and a WAL lock.
            try
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
            }
            catch
            {
                // Best effort: the process may already be gone.
            }
            process.Dispose();
            throw;
        }
    }

    private static readonly object LogFileGate = new();

    /// <summary>Append one line to `core.log`, rotating it at ~512 KB.</summary>
    /// <summary>Write one diagnostic line for startup problems (`engram-app.log`).</summary>
    internal static void Trace(string line) => AppendToLog(line);

    /// <summary>
    /// The handshake carries the loopback token; the app log must stay safe to
    /// paste into a bug report. Mask it instead of logging the raw line.
    /// </summary>
    internal static string RedactHandshake(string handshake)
    {
        try
        {
            using var doc = JsonDocument.Parse(handshake);
            if (!doc.RootElement.TryGetProperty("token", out var token)) return handshake;
            var value = token.GetString();
            if (string.IsNullOrEmpty(value)) return handshake;
            return handshake.Replace(value, "<redacted>", StringComparison.Ordinal);
        }
        catch (JsonException)
        {
            return "<unparsed handshake>";
        }
    }

    private static void AppendToLog(string line)
    {
        try
        {
            var path = LogPath;
            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            lock (LogFileGate)
            {
                var info = new FileInfo(path);
                if (info.Exists && info.Length > 512 * 1024) File.WriteAllText(path, "");
                File.AppendAllText(path, DateTime.Now.ToString("HH:mm:ss.fff") + " " + line + Environment.NewLine);
            }
        }
        catch
        {
            // Logging must never be the reason a Core start fails.
        }
    }

    private static async Task DrainAsync(StreamReader reader, Action<string>? onLine = null)
    {
        try
        {
            while (await reader.ReadLineAsync().ConfigureAwait(false) is { } line)
            {
                // Keep a bounded tail for error messages; the rest is noise.
                onLine?.Invoke(line);
            }
        }
        catch
        {
            // The process exited or the reader was disposed; nothing to drain.
        }
    }

    private static async Task<string?> ReadHandshakeAsync(Process process, CancellationToken ct)
    {
        var read = process.StandardOutput.ReadLineAsync(ct).AsTask();
        var finished = await Task.WhenAny(read, Task.Delay(TimeSpan.FromSeconds(20), ct)).ConfigureAwait(false);
        if (finished != read) return null;
        return await read.ConfigureAwait(false);
    }

    private static string FindRepo()
    {
        var configured = Environment.GetEnvironmentVariable("ENGRAM_REPO");
        if (!string.IsNullOrWhiteSpace(configured) && Directory.Exists(configured)) return configured;

        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null)
        {
            if (File.Exists(Path.Combine(dir.FullName, "engram", "serve.py"))) return dir.FullName;
            dir = dir.Parent;
        }
        return Directory.GetCurrentDirectory();
    }

    public void Dispose()
    {
        if (_process is { HasExited: false })
        {
            try { _process.Kill(entireProcessTree: true); } catch (InvalidOperationException) { }
        }
        _process?.Dispose();
        Client.Dispose();
    }
}
