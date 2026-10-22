using System.IO;
using Avalonia;

namespace Engram.App;

internal static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        // First line of defence for "the app shows one opaque error": prove the
        // process started at all, and where it thinks it lives.
        try
        {
            File.AppendAllText(
                Path.Combine(Path.GetTempPath(), "engram-app.log"),
                DateTime.Now.ToString("HH:mm:ss.fff") + " program: start args=" +
                string.Join(" ", args) + " cwd=" + Directory.GetCurrentDirectory() +
                " base=" + AppContext.BaseDirectory + Environment.NewLine);
        }
        catch
        {
            // Startup must never depend on the log.
        }
        BuildAvaloniaApp().StartWithClassicDesktopLifetime(args);
    }

    public static AppBuilder BuildAvaloniaApp() =>
        AppBuilder.Configure<App>()
            .UsePlatformDetect()
            .LogToTrace();
}
