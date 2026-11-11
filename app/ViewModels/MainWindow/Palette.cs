using System.Collections.ObjectModel;
using System.Diagnostics;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;
using FluentIcons.Common;

namespace Engram.App.ViewModels;

/// <summary>Command palette: open/close, query, results and keyboard selection.</summary>
public partial class MainWindowViewModel
{

    [ObservableProperty]
    private bool _paletteOpen;

    [ObservableProperty]
    private string _paletteQuery = "";

    [ObservableProperty]
    private PaletteItem? _paletteSelected;

    [ObservableProperty]
    private string _paletteStatus = "";

    public ObservableCollection<PaletteItem> PaletteResults { get; } = [];

    partial void OnPaletteQueryChanged(string value) => QueuePaletteRefresh();

    // -- command palette ---------------------------------------------------

    [RelayCommand]
    private void TogglePalette()
    {
        if (PaletteOpen)
        {
            PaletteOpen = false;
            return;
        }
        PaletteQuery = "";
        QueuePaletteRefresh();
        PaletteOpen = true;
    }

    [RelayCommand]
    private void ClosePalette() => PaletteOpen = false;

    [RelayCommand]
    private async Task RunPaletteAsync()
    {
        var item = PaletteSelected ?? PaletteResults.FirstOrDefault();
        if (item is null) return;
        PaletteOpen = false;
        if (item.Action is not null)
        {
            await item.Action();
            return;
        }
        if (!string.IsNullOrWhiteSpace(item.Key))
        {
            await NavigateAsync(item.Key, item.Id);
        }
    }

    public void MovePaletteSelection(int delta)
    {
        if (PaletteResults.Count == 0) return;
        var index = PaletteSelected is null ? -1 : PaletteResults.IndexOf(PaletteSelected);
        index = Math.Clamp(index + delta, 0, PaletteResults.Count - 1);
        PaletteSelected = PaletteResults[index];
    }

    private void QueuePaletteRefresh()
    {
        _paletteCts?.Cancel();
        var cts = new CancellationTokenSource();
        _paletteCts = cts;
        var seq = ++_paletteSeq;
        _ = RefreshPaletteAsync(seq, cts.Token);
    }

    private async Task RefreshPaletteAsync(int seq, CancellationToken token)
    {
        var query = PaletteQuery.Trim();
        List<PaletteItem> items;
        string status = "";
        try
        {
            if (query.Length > 0)
            {
                await Task.Delay(220, token);
            }

            items = BuildStaticPaletteItems(query);

            if (query.Length > 0 && _core is not null)
            {
                try
                {
                    var page = await _core.GetNodesAsync(query, limit: 6, ct: token);
                    foreach (var node in page.Items)
                    {
                        items.Add(new PaletteItem(
                            "记忆",
                            node.Title,
                            $"{node.Type} · {node.Status}",
                            Icon.Library,
                            "memory",
                            node.Id));
                    }
                }
                catch (OperationCanceledException)
                {
                    return;
                }
                catch (Exception ex)
                {
                    status = "记忆搜索失败：" + ex.Message;
                }
            }

            if (token.IsCancellationRequested || seq != _paletteSeq) return;

            PaletteResults.Clear();
            foreach (var item in items) PaletteResults.Add(item);
            PaletteSelected = PaletteResults.FirstOrDefault();
            PaletteStatus = status.Length > 0
                ? status
                : (PaletteResults.Count == 0 ? "没有匹配项" : "");
        }
        catch (OperationCanceledException)
        {
            // A newer keystroke owns the list.
        }
    }

    private List<PaletteItem> BuildStaticPaletteItems(string query)
    {
        var items = new List<PaletteItem>();
        foreach (var nav in NavItems)
        {
            if (Matches(nav.Label, query))
            {
                items.Add(new PaletteItem("页面", nav.Label, "跳转", nav.Icon, nav.Key));
            }
        }

        if (CanGoBack)
        {
            AddAction(items, "后退", "Alt+←", Icon.ArrowLeft, GoBackAsync, query);
        }
        if (CanGoForward)
        {
            AddAction(items, "前进", "Alt+→", Icon.ArrowRight, GoForwardAsync, query);
        }

        AddAction(items, "刷新当前页", "F5", Icon.ArrowClockwise, RefreshCurrentAsync, query);
        AddAction(items, "打开数据目录", "诊断", Icon.Folder, () =>
        {
            OpenDataFolder();
            return Task.CompletedTask;
        }, query);
        if (Matches("设置 诊断", query))
        {
            items.Add(new PaletteItem("动作", "设置 · 诊断", "Core 信息", Icon.Settings, "settings"));
        }
        return items;
    }

    private static void AddAction(
        List<PaletteItem> items,
        string label,
        string hint,
        Icon icon,
        Func<Task> action,
        string query)
    {
        if (Matches(label, query))
        {
            items.Add(new PaletteItem("动作", label, hint, icon, action: action));
        }
    }

    private static bool Matches(string text, string query) =>
        query.Length == 0 || text.Contains(query, StringComparison.OrdinalIgnoreCase);
}
