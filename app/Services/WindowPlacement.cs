using System.Text.Json;
using Avalonia;

namespace Engram.App.Services;

public sealed record WindowPlacementState(
    double Width,
    double Height,
    int X,
    int Y,
    bool Maximized);

/// <summary>
/// Remembers the window rectangle across runs, but never restores a window
/// outside the current work area (unplugged monitor, 125% scaling, display
/// change). Pure clamp logic is testable without a Window.
/// </summary>
public static class WindowPlacement
{
    public const double MinWidth = 960;
    public const double MinHeight = 560;

    public static WindowPlacementState Clamp(
        WindowPlacementState state,
        PixelRect workArea,
        double scaling)
    {
        var scale = scaling <= 0 ? 1 : scaling;
        var left = workArea.X / scale;
        var top = workArea.Y / scale;
        var workWidth = workArea.Width / scale;
        var workHeight = workArea.Height / scale;

        // Keep a small visible margin so a restored window never hugs the
        // taskbar or the screen edge.
        var maxWidth = Math.Max(320, workWidth - 32);
        var maxHeight = Math.Max(240, workHeight - 32);
        var width = Math.Clamp(state.Width, Math.Min(MinWidth, maxWidth), maxWidth);
        var height = Math.Clamp(state.Height, Math.Min(MinHeight, maxHeight), maxHeight);
        var x = (int)Math.Clamp(state.X, left, left + workWidth - width);
        var y = (int)Math.Clamp(state.Y, top, top + workHeight - height);
        return state with { Width = width, Height = height, X = x, Y = y };
    }

    public static WindowPlacementState Default(PixelRect workArea, double scaling)
    {
        var scale = scaling <= 0 ? 1 : scaling;
        var width = Math.Min(1360, workArea.Width / scale - 64);
        var height = Math.Min(860, workArea.Height / scale - 64);
        var x = (int)(workArea.X / scale + (workArea.Width / scale - width) / 2);
        var y = (int)(workArea.Y / scale + (workArea.Height / scale - height) / 2);
        return Clamp(
            new WindowPlacementState(width, height, x, y, false),
            workArea,
            scale);
    }
}

public static class WindowPlacementStore
{
    private static readonly string Dir = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Engram");
    private static readonly string FilePath = Path.Combine(Dir, "window.json");

    public static WindowPlacementState? Load()
    {
        try
        {
            if (!File.Exists(FilePath)) return null;
            var json = File.ReadAllText(FilePath);
            return JsonSerializer.Deserialize<WindowPlacementState>(json);
        }
        catch
        {
            return null;
        }
    }

    public static void Save(WindowPlacementState state)
    {
        try
        {
            Directory.CreateDirectory(Dir);
            File.WriteAllText(FilePath, JsonSerializer.Serialize(state));
        }
        catch
        {
            // Window placement is a convenience, never a startup failure.
        }
    }
}
