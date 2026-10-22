using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

/// <summary>Settings page contract under a read-only Core: every other write
/// route is rejected, but saving this page's preferences still works.</summary>
[Collection("motion")]
public class SettingsViewModelTests
{
    [Fact]
    public async Task ReadOnlyCoreStillAllowsSavingSettings()
    {
        var previousMotion = MotionSettings.Enabled;
        var settings = FakeCoreClient.DefaultSettings with
        {
            Advanced = new AdvancedSettings(true),
        };
        var client = new FakeCoreClient
        {
            GetSettingsHandler = _ =>
                Task.FromResult(new SettingsEnvelope(settings, settings, "C:\\tmp\\settings.json")),
        };
        var vm = new SettingsViewModel();
        vm.SetCoreInfo(FakeCoreClient.DefaultCore with { ReadOnly = true });
        vm.Attach(client);

        try
        {
            await vm.LoadAsync();

            Assert.True(vm.CoreReadOnly);
            Assert.Equal("true（保存后生效；设置仍可保存）", vm.AdvancedReadOnlyText);

            vm.RecallBudgetText = "999";
            Assert.True(vm.CanSave);

            await vm.SaveAsync();

            Assert.Equal("", vm.Error);
            Assert.NotNull(client.SavedSettings);
            Assert.Equal(999, client.SavedSettings!.Recall.Budget);
        }
        finally
        {
            MotionSettings.SetReducedMotion(!previousMotion);
        }
    }
}
