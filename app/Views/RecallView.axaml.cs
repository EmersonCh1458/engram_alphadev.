using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class RecallView : UserControl
{
    public RecallView()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnKeyDown, RoutingStrategies.Tunnel);
    }

    private RecallViewModel? Model => DataContext as RecallViewModel;

    public void FocusDefault() => QueryBox.Focus();

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        var model = Model;
        if (model is null) return;

        if (e.Key == Key.Enter && e.KeyModifiers.HasFlag(KeyModifiers.Control))
        {
            model.RunCommand.Execute(null);
            e.Handled = true;
            return;
        }

        if (e.Key == Key.Oem2 && e.Source is not TextBox)
        {
            QueryBox.Focus();
            QueryBox.SelectAll();
            e.Handled = true;
        }
    }

    private void OnCopyPreview(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null || string.IsNullOrEmpty(model.PreviewText)) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopyPreviewAsync(model),
            ex => model.SetStatus("复制失败：" + ex.Message));
    }

    private async Task CopyPreviewAsync(RecallViewModel model)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard is null) return;
        await clipboard.SetTextAsync(model.PreviewText);
        model.SetStatus("已复制注入文本");
    }
}
