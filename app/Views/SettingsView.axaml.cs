using System.Diagnostics;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class SettingsView : UserControl
{
    public SettingsView()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnKeyDown, RoutingStrategies.Tunnel);
    }

    private SettingsViewModel? Model => DataContext as SettingsViewModel;

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        if (e.Key == Key.S && e.KeyModifiers.HasFlag(KeyModifiers.Control))
        {
            Model?.SaveCommand.Execute(null);
            e.Handled = true;
        }
    }

    private void OnCopySettingsPath(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null || string.IsNullOrWhiteSpace(model.SettingsPath)) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopySettingsPathAsync(model),
            ex => model.StatusText = "复制失败：" + ex.Message);
    }

    private async Task CopySettingsPathAsync(SettingsViewModel model)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard is null) return;
        await clipboard.SetTextAsync(model.SettingsPath);
        model.StatusText = "已复制设置路径";
    }

    private void OnOpenHome(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null || string.IsNullOrWhiteSpace(model.HomePath) || model.HomePath == "—") return;
        try
        {
            Process.Start(new ProcessStartInfo("explorer.exe", $"\"{model.HomePath}\"")
            {
                UseShellExecute = true,
            });
        }
        catch (Exception ex)
        {
            model.Error = "无法打开数据目录：" + ex.Message;
        }
    }
}
