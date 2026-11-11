using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Engram.App.Controls;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class MemoryView : UserControl
{
    public MemoryView()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnKeyDown, RoutingStrategies.Tunnel);
    }

    private MemoryViewModel? Model => DataContext as MemoryViewModel;

    public void FocusDefault() => SpineList.Focus();

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        var model = Model;
        if (model is null) return;

        if (e.Key == Key.Escape && model.IsEpisodeOpen)
        {
            model.EpisodeReader.CloseCommand.Execute(null);
            e.Handled = true;
            return;
        }

        // A focused button/checkbox/text field owns Enter, Space and typing;
        // the page only sees the keys nobody else claims.
        if (PageKeyGuard.IsInteractive(e.Source)) return;

        var control = e.KeyModifiers.HasFlag(KeyModifiers.Control);

        if (control && e.Key == Key.F)
        {
            FocusSearch();
            e.Handled = true;
            return;
        }

        if (e.Key == Key.Oem2 || e.Key == Key.Divide)
        {
            FocusSearch();
            e.Handled = true;
            return;
        }

        if (e.Key is Key.J or Key.K && model.Nodes.Count > 0)
        {
            var index = model.Selected is null ? -1 : model.Nodes.IndexOf(model.Selected);
            index = e.Key == Key.J
                ? Math.Min(model.Nodes.Count - 1, index + 1)
                : Math.Max(0, index - 1);
            model.Selected = model.Nodes[index];
            SpineList.ScrollIntoView(index);
            e.Handled = true;
            return;
        }

        if (e.Key == Key.Enter && model.HasDetail && model.Evidence.Count > 0)
        {
            model.OpenEvidenceCommand.Execute(model.Evidence[0]);
            e.Handled = true;
        }
    }

    private void FocusSearch()
    {
        SearchBox.Focus();
        SearchBox.SelectAll();
    }

    private void OnTraceNodeClicked(object? sender, TraceMapNode node)
    {
        var model = Model;
        if (model is null) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => model.OpenTraceNodeAsync(node),
            ex => model.SetStatus("打开追踪节点失败：" + ex.Message));
    }

    private void OnCopyId(object? sender, RoutedEventArgs e) =>
        CopyGuarded(Model?.DetailId, "已复制节点 id");

    private void OnCopyBody(object? sender, RoutedEventArgs e) =>
        CopyGuarded(Model?.BodyJson, "已复制正文 JSON");

    private void OnCopyEvidence(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: EvidenceItem item })
        {
            CopyGuarded(item.RefText, "已复制证据引用");
        }
    }

    private void CopyGuarded(string? text, string status)
    {
        var model = Model;
        if (model is null || string.IsNullOrEmpty(text)) return;
        _ = GuardedAsync.RunGuardedAsync(
            () => CopyAsync(text, status),
            ex => model.SetStatus("复制失败：" + ex.Message));
    }

    private async Task CopyAsync(string text, string status)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard is null) return;
        await clipboard.SetTextAsync(text);
        Model?.SetStatus(status);
    }
}
