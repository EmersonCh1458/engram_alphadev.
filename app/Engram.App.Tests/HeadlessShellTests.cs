using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

public class HeadlessShellTests
{
    [AvaloniaFact]
    public void BackAndForwardButtonsChangeThePage()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        Dispatcher.UIThread.RunJobs();

        Assert.Equal("overview", vm.SelectedNav?.Key);
        Assert.False(vm.CanGoBack);

        vm.NavigateAsync("memory").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Assert.Equal("memory", vm.SelectedNav?.Key);
        Assert.True(vm.CanGoBack);

        vm.GoBackCommand.ExecuteAsync(null).GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Assert.Equal("overview", vm.SelectedNav?.Key);
        Assert.True(vm.CanGoForward);

        vm.GoForwardCommand.ExecuteAsync(null).GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Assert.Equal("memory", vm.SelectedNav?.Key);

        window.Close();
    }

    [AvaloniaFact]
    public void NavigatingToSleepFocusesTheQueueList()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        vm.NavigateAsync("sleep").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();

        var sleep = window.GetVisualDescendants().OfType<SleepView>().FirstOrDefault();
        Assert.NotNull(sleep);
        var list = sleep.FindControl<ListBox>("ProposalList");
        Assert.NotNull(list);
        Assert.True(list.Focusable);
        Assert.True(list.IsFocused);

        window.Close();
    }

    [AvaloniaFact]
    public void QueueFiltersApplyWithoutChangingTheServerQueue()
    {
        var vm = new SleepViewModel();
        var contradiction = new ProposalRow(
            "prop_c", "contradiction", "矛盾", "矛盾提案", "刚刚",
            "accepted", "复核 6/6", false, Brushes.Transparent);
        var perception = new ProposalRow(
            "prop_p", "perception", "感知", "感知提案", "刚刚",
            "accepted", "复核 6/6", true, Brushes.Transparent);
        vm.Proposals.Add(contradiction);
        vm.Proposals.Add(perception);

        vm.KindFilter = vm.KindFilters.First(filter => filter.Value == "contradiction");
        Assert.Single(vm.QueueRows);
        Assert.Same(contradiction, vm.QueueRows[0]);
        Assert.Equal(2, vm.Proposals.Count);
        Assert.True(vm.HasQueueRows);

        vm.DraftOnly = true;
        Assert.Empty(vm.QueueRows);
        Assert.False(vm.HasQueueRows);
        Assert.Equal(2, vm.Proposals.Count);
    }

    [AvaloniaFact]
    public void NavigatingToMemoryFocusesTheSpine()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        vm.NavigateAsync("memory").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();

        var memory = window.GetVisualDescendants().OfType<MemoryView>().FirstOrDefault();
        Assert.NotNull(memory);
        var spine = memory.FindControl<ListBox>("SpineList");
        Assert.NotNull(spine);
        Assert.True(spine.Focusable);
        Assert.True(spine.IsFocused);

        window.Close();
    }

    [AvaloniaFact]
    public void AltLeftNavigatesBack()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        vm.NavigateAsync("memory").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Assert.True(vm.CanGoBack);

        window.KeyPress(Key.Left, RawInputModifiers.Alt, PhysicalKey.ArrowLeft, null);
        Dispatcher.UIThread.RunJobs();
        Assert.Equal("overview", vm.SelectedNav?.Key);

        window.Close();
    }

    [AvaloniaFact]
    public void ARequestsBatchConfirmationWhenRowsAreChecked()
    {
        var vm = new SleepViewModel();
        var row = new ProposalRow(
            "prop_batch_key",
            "perception",
            "感知",
            "批量键盘测试",
            "刚刚",
            "accepted",
            "复核 6/6",
            true,
            Brushes.Transparent);
        vm.Proposals.Add(row);
        vm.QueueRows.Add(row);
        vm.Selected = row;

        var view = new SleepView { DataContext = vm };
        var window = new Window { Content = view, Width = 900, Height = 700 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();
        row.IsChecked = true;
        vm.HasChecked = true;
        vm.CheckedCount = 1;
        view.FocusDefault();
        Dispatcher.UIThread.RunJobs();

        window.KeyPress(Key.A, RawInputModifiers.None, PhysicalKey.A, "a");
        Dispatcher.UIThread.RunJobs();

        Assert.True(vm.BatchConfirmOpen);
        Assert.True(vm.BatchApprove);
        Assert.Contains("1 条", vm.BatchConfirmText);

        window.Close();
    }

    [AvaloniaFact]
    public void EscapeOnlyClosesThePaletteWhenItIsOpen()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        Dispatcher.UIThread.RunJobs();

        window.KeyPress(Key.Escape, RawInputModifiers.None, PhysicalKey.Escape, null);
        Dispatcher.UIThread.RunJobs();
        Assert.False(vm.PaletteOpen);

        vm.PaletteOpen = true;
        window.KeyPress(Key.Escape, RawInputModifiers.None, PhysicalKey.Escape, null);
        Dispatcher.UIThread.RunJobs();
        Assert.False(vm.PaletteOpen);

        window.Close();
    }

    [AvaloniaFact]
    public void SpaceTogglesTheSelectedProposalCheckbox()
    {
        var vm = new SleepViewModel();
        var row = new ProposalRow(
            "prop_test",
            "contradiction",
            "矛盾",
            "测试提案",
            "刚刚",
            "accepted",
            "复核 6/6",
            false,
            Brushes.Transparent);
        vm.Proposals.Add(row);
        vm.QueueRows.Add(row);
        vm.CanDecide = true;

        var view = new SleepView { DataContext = vm };
        var window = new Window { Content = view, Width = 900, Height = 700 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        // Set selection after the ListBox has bound; setting it before the
        // view exists lets the initial SelectedItem binding push null back.
        vm.Selected = row;
        view.FocusDefault();
        Dispatcher.UIThread.RunJobs();

        var list = view.FindControl<ListBox>("ProposalList");
        Assert.NotNull(list);
        Assert.Same(row, vm.Selected);
        Assert.True(list.Focusable);
        Assert.True(list.IsEffectivelyVisible);
        Assert.True(list.Focus());

        window.KeyPress(Key.Space, RawInputModifiers.None, PhysicalKey.Space, " ");
        Dispatcher.UIThread.RunJobs();
        Assert.True(row.IsChecked);

        window.Close();
    }

    [AvaloniaFact]
    public void SingleDecisionRoutesToBatchWhenRowsAreChecked()
    {
        var vm = new SleepViewModel();
        var row = new ProposalRow(
            "prop_route",
            "perception",
            "感知",
            "单条路径也必须走批量确认",
            "刚刚",
            "accepted",
            "复核 6/6",
            false,
            Brushes.Transparent);
        vm.Proposals.Add(row);
        vm.QueueRows.Add(row);
        vm.Selected = row;
        vm.CanDecide = true;
        vm.DetailId = row.Id;
        row.IsChecked = true;
        vm.HasChecked = true;
        vm.CheckedCount = 1;

        vm.ApproveCommand.Execute(null);
        Dispatcher.UIThread.RunJobs();

        Assert.True(vm.BatchConfirmOpen);
        Assert.True(vm.BatchApprove);
        Assert.False(vm.ShowSingleFooter);
        Assert.True(vm.ShowBatchConfirm);
        Assert.Contains("1 条", vm.BatchConfirmText);
    }

    [AvaloniaFact]
    public void SpaceDoesNotToggleWhileBatchConfirmationIsOpen()
    {
        var vm = new SleepViewModel();
        var row = new ProposalRow(
            "prop_frozen",
            "contradiction",
            "矛盾",
            "确认期间勾选冻结",
            "刚刚",
            "accepted",
            "复核 6/6",
            false,
            Brushes.Transparent);
        vm.Proposals.Add(row);
        vm.QueueRows.Add(row);
        vm.Selected = row;
        vm.HasChecked = true;
        vm.CheckedCount = 1;
        vm.BatchConfirmOpen = true;

        var view = new SleepView { DataContext = vm };
        var window = new Window { Content = view, Width = 900, Height = 700 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();
        view.FocusDefault();
        Dispatcher.UIThread.RunJobs();

        window.KeyPress(Key.Space, RawInputModifiers.None, PhysicalKey.Space, " ");
        Dispatcher.UIThread.RunJobs();

        Assert.False(row.IsChecked);
        Assert.False(vm.CanChangeSelection);
        Assert.True(vm.ShowBatchConfirm);

        window.Close();
    }

    [AvaloniaFact]
    public void MinimumWindowWidthMatchesThePlacementClamp()
    {
        // WindowPlacement clamps a restored window to 960 and DESIGN.md §5 says
        // 960, but the XAML minimum used to be 1000: a window the clamp had just
        // narrowed to 960 could not be laid out at the size the clamp chose.
        var window = new MainWindow { DataContext = new MainWindowViewModel() };

        Assert.Equal(960d, window.MinWidth);
        Assert.Equal(WindowPlacement.MinWidth, window.MinWidth);
    }

    [AvaloniaFact]
    public void MemorySpineVirtualizesAndKeepsTheRowFloor()
    {
        var vm = new MemoryViewModel();
        vm.Nodes.Add(new MemoryRow(
            "mem_contract",
            "fact",
            "accepted",
            "事实",
            Brushes.SeaGreen,
            Brushes.Gray,
            "行高契约",
            "host",
            "刚刚"));
        var view = new MemoryView { DataContext = vm };
        var window = new Window { Content = view, Width = 900, Height = 600 };
        window.Show();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();

        var spine = view.FindControl<ListBox>("SpineList");
        Assert.NotNull(spine);
        // A list at any corpus size must not realize one visual per row.
        Assert.IsType<VirtualizingStackPanel>(spine.ItemsPanelRoot);

        var row = spine.GetVisualDescendants().OfType<ListBoxItem>().FirstOrDefault();
        Assert.NotNull(row);
        // The template floor is 38px: rows may grow with DPI, never shrink.
        Assert.True(row.Bounds.Height >= 38, $"row height {row.Bounds.Height}");

        window.Close();
    }
}
