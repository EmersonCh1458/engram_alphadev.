using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Platform.Storage;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class ModelsView : UserControl
{
    public ModelsView()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnKeyDown, RoutingStrategies.Tunnel);
        DataContextChanged += (_, _) => WirePickers();
    }

    private ModelsViewModel? Model => DataContext as ModelsViewModel;

    /// <summary>The view model never touches a StorageProvider; the page hands
    /// it two pickers so the browse flow stays unit-testable.</summary>
    private void WirePickers()
    {
        if (DataContext is not ModelsViewModel model) return;
        model.BrowseFolder = PickFolderAsync;
        model.BrowseFile = PickFileAsync;
    }

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        if (e.Key == Key.S && e.KeyModifiers.HasFlag(KeyModifiers.Control))
        {
            Model?.SaveCommand.Execute(null);
            e.Handled = true;
        }
    }

    private async Task<string?> PickFolderAsync(string? start)
    {
        var storage = TopLevel.GetTopLevel(this)?.StorageProvider;
        if (storage is null || !storage.CanPickFolder) return null;
        var picked = await storage.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "选择模型目录",
            AllowMultiple = false,
        });
        return picked.Count > 0 ? picked[0].TryGetLocalPath() : null;
    }

    private async Task<string?> PickFileAsync(string? start)
    {
        var storage = TopLevel.GetTopLevel(this)?.StorageProvider;
        if (storage is null || !storage.CanOpen) return null;
        var picked = await storage.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            Title = "选择模型文件",
            AllowMultiple = false,
            FileTypeFilter =
            [
                new FilePickerFileType("模型文件（GGUF）") { Patterns = ["*.gguf"] },
                new FilePickerFileType("程序（EXE）") { Patterns = ["*.exe"] },
                FilePickerFileTypes.All,
            ],
        });
        return picked.Count > 0 ? picked[0].TryGetLocalPath() : null;
    }
}
