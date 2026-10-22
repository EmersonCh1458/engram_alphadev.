using System.Runtime.InteropServices;

namespace Engram.App.Services;

/// <summary>
/// A second launch happens before Avalonia exists, so it cannot show an
/// Avalonia dialog. This is the smallest native notice that works there.
/// </summary>
internal static class NativeMessageBox
{
    private const uint IconInformation = 0x00000040;

    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern int MessageBoxW(nint owner, string text, string caption, uint type);

    public static void Show(string text, string caption = "Engram") =>
        MessageBoxW(nint.Zero, text, caption, IconInformation);
}
