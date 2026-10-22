using System.IO;
using Avalonia;
using Engram.App.Services;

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

        using var gate = SingleInstanceGate.TryAcquire();
        if (gate is null)
        {
            try
            {
                File.AppendAllText(
                    Path.Combine(Path.GetTempPath(), "engram-app.log"),
                    DateTime.Now.ToString("HH:mm:ss.fff") + " program: second instance refused\n");
            }
            catch
            {
                // Best effort only.
            }
            NativeMessageBox.Show(
                "Engram 已经在运行。请切换到已打开的窗口；同一时间只允许一个实例，避免两个进程同时占用同一个数据库。",
                "Engram 已在运行");
            return;
        }

        BuildAvaloniaApp().StartWithClassicDesktopLifetime(args);
    }

    public static AppBuilder BuildAvaloniaApp() =>
        AppBuilder.Configure<App>()
            .UsePlatformDetect()
            .LogToTrace();
}
