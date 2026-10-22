using Avalonia;
using Avalonia.Headless;
using Engram.App;

[assembly: AvaloniaTestApplication(typeof(Engram.App.Tests.TestAppBuilder))]

namespace Engram.App.Tests;

public static class TestAppBuilder
{
    public static AppBuilder BuildAvaloniaApp() =>
        AppBuilder.Configure<App>()
            .UseHeadless(new AvaloniaHeadlessPlatformOptions());
}
