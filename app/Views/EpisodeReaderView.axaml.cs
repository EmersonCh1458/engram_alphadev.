using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class EpisodeReaderView : UserControl
{
    public EpisodeReaderView()
    {
        InitializeComponent();
    }

    private EpisodeReaderViewModel? Model => DataContext as EpisodeReaderViewModel;

    private void OnCopyId(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopyAsync(model.EpisodeId),
            ex => model.Warning = "复制失败：" + ex.Message);
    }

    private void OnCopyText(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopyAsync(string.Join("\n", model.Lines.Select(line => line.Text))),
            ex => model.Warning = "复制失败：" + ex.Message);
    }

    private async Task CopyAsync(string text)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard is null || string.IsNullOrEmpty(text)) return;
        await clipboard.SetTextAsync(text);
    }
}
