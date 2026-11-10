using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Markup.Xaml;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;

namespace Engram.App;

public partial class App : Application
{
    public override void Initialize() => AvaloniaXamlLoader.Load(this);

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            // Paint the saved theme from the very first frame; InitializeAsync
            // re-applies the authoritative settings.json value once the core
            // answers (and a settings change from the CLI is picked up there).
            ThemeBootstrap.Apply();
            var window = new MainWindow();
            var model = new MainWindowViewModel();
            window.DataContext = model;
            desktop.MainWindow = window;
            desktop.Exit += (_, _) => model.Dispose();
            _ = model.InitializeAsync();
        }

        base.OnFrameworkInitializationCompleted();
    }
}
