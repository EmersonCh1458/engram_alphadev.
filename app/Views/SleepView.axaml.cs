using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Engram.App.ViewModels;

// Keyboard handling is wired as a tunnelling handler in the constructor so a
// focused ListBox's type-ahead cannot swallow a/d before the page sees it.

namespace Engram.App.Views;

public partial class SleepView : UserControl
{
    public SleepView()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnKeyDown, RoutingStrategies.Tunnel);
    }

    private SleepViewModel? Model => DataContext as SleepViewModel;

    public void FocusDefault()
    {
        if (Model?.IsHistoryTab == true) HistoryList.Focus();
        else ProposalList.Focus();
    }

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        var model = Model;
        if (model is null) return;

        if (e.Key == Key.Escape)
        {
            if (model.IsEpisodeOpen)
            {
                model.EpisodeReader.CloseCommand.Execute(null);
                e.Handled = true;
                return;
            }
            if (model.BatchConfirmOpen)
            {
                model.CancelBatchCommand.Execute(null);
                e.Handled = true;
                return;
            }
        }

        if (model.IsEpisodeOpen) return;
        // Space/a/d belong to a focused button or checkbox; the page only gets
        // the keys the focused control does not want (see PageKeyGuard).
        if (Engram.App.Controls.PageKeyGuard.IsInteractive(e.Source)) return;

        var rows = model.IsHistoryTab ? model.History : model.QueueRows;
        var list = model.IsHistoryTab ? (Control)HistoryList : ProposalList;

        if (e.KeyModifiers == KeyModifiers.None && !model.IsDeciding
            && !model.IsBatchDeciding && !model.BatchConfirmOpen && !model.IsHistoryTab)
        {
            if (model.HasChecked)
            {
                if (e.Key == Key.A)
                {
                    model.RequestApproveBatchCommand.Execute(null);
                    e.Handled = true;
                    return;
                }
                if (e.Key == Key.D)
                {
                    model.RequestDenyBatchCommand.Execute(null);
                    e.Handled = true;
                    return;
                }
            }
            else if (model.CanDecide)
            {
                if (e.Key == Key.A)
                {
                    model.ApproveCommand.Execute(null);
                    e.Handled = true;
                    return;
                }
                if (e.Key == Key.D)
                {
                    model.DenyCommand.Execute(null);
                    e.Handled = true;
                    return;
                }
            }
        }

        if (e.Key == Key.Space && !model.IsHistoryTab && model.Selected is not null
            && e.KeyModifiers == KeyModifiers.None)
        {
            // Once the batch confirmation is open the target set is frozen.
            if (!model.CanChangeSelection)
            {
                e.Handled = true;
                return;
            }
            model.Selected.IsChecked = !model.Selected.IsChecked;
            e.Handled = true;
            return;
        }

        if (e.Key is Key.J or Key.K && rows.Count > 0)
        {
            var index = model.Selected is null ? -1 : rows.IndexOf(model.Selected);
            index = e.Key == Key.J
                ? Math.Min(rows.Count - 1, index + 1)
                : Math.Max(0, index - 1);
            model.Selected = rows[index];
            if (list is ListBox listBox) listBox.ScrollIntoView(index);
            e.Handled = true;
        }
    }

    private void OnApproveClick(object? sender, RoutedEventArgs e) =>
        Model?.ApproveCommand.Execute(null);

    private void OnDenyClick(object? sender, RoutedEventArgs e) =>
        Model?.DenyCommand.Execute(null);

    private void OnCopyId(object? sender, RoutedEventArgs e)
    {
        var model = Model;
        if (model is null || string.IsNullOrWhiteSpace(model.DetailId)) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopyIdAsync(model),
            ex => model.SetStatus("复制失败：" + ex.Message));
    }

    private async Task CopyIdAsync(SleepViewModel model)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard is null) return;
        await clipboard.SetTextAsync(model.DetailId);
        model.SetStatus("已复制提案 id");
    }
}
