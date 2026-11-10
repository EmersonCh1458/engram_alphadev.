using System.Collections.ObjectModel;
using System.Diagnostics;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;
using FluentIcons.Common;

namespace Engram.App.ViewModels;

/// <summary>Navigation: nav tree, page switching, history, pending badge.</summary>
public partial class MainWindowViewModel
{

    public IReadOnlyList<NavGroup> NavGroups { get; }
    public IReadOnlyList<NavItem> NavItems { get; }

    [ObservableProperty]
    private NavItem? _selectedNav;

    [ObservableProperty]
    private bool _hasPending;

    [ObservableProperty]
    private string _pendingText = "待裁决";

    private NavigationEntry CurrentEntry =>
        new(SelectedNav?.Key ?? "overview", CurrentTargetId);

    private string? CurrentTargetId => CurrentPage switch
    {
        MemoryViewModel memory => memory.Selected?.Id,
        SleepViewModel sleep => sleep.Selected?.Id,
        _ => null,
    };

    partial void OnSelectedNavChanged(NavItem? value)
    {
        foreach (var item in NavItems)
        {
            item.IsSelected = ReferenceEquals(item, value);
        }
        OnPropertyChanged(nameof(PageTitle));
        OnPropertyChanged(nameof(WindowTitle));
    }

    private void AttachPages(CoreClient client)
    {
        _overview.Attach(client);
        _recall.Attach(client);
        _memory.Attach(client);
        _sleep.Attach(client);
        _settings.Attach(client);
        _persona.Attach(client);
        _hosts.Attach(client);
        _models.Attach(client);
    }

    private object PageFor(string key) => key switch
    {
        "recall" => _recall,
        "memory" => _memory,
        "sleep" => _sleep,
        "persona" => _persona,
        "hosts" => _hosts,
        "models" => _models,
        "settings" => _settings,
        _ => _overview,
    };

    private async Task FocusPageAsync(NavItem nav, string? id)
    {
        if (SelectedNav != nav) SelectedNav = nav;
        var page = PageFor(nav.Key);
        if (!ReferenceEquals(CurrentPage, page))
        {
            // Theme/motion are previewed live on the settings page. Leaving
            // without saving discards the preview (DESIGN §6), exactly like the
            // other unsaved fields.
            if (CurrentPage is SettingsViewModel settingsLeaving) settingsLeaving.Revert();
            if (CurrentPage is ModelsViewModel modelsLeaving) modelsLeaving.Revert();
            CurrentPage = page;
        }
        if (page is IPage focusable)
        {
            await focusable.FocusAsync(id);
        }
        PageReady?.Invoke(this, EventArgs.Empty);
    }

    [RelayCommand]
    private async Task SelectNavAsync(NavItem? item)
    {
        if (item is null) return;
        await NavigateAsync(item.Key, null);
    }

    public async Task NavigateAsync(string pageKey, string? id = null)
    {
        var nav = NavItems.FirstOrDefault(item => item.Key == pageKey);
        if (nav is null) return;
        var target = new NavigationEntry(nav.Key, id);
        if (!_navigatingHistory)
        {
            var current = CurrentEntry;
            if (current != target) _history.Record(current);
        }
        await FocusPageAsync(nav, id);
        UpdateHistoryState();
    }

    [RelayCommand]
    private async Task GoBackAsync()
    {
        if (!_history.CanGoBack) return;
        var target = _history.GoBack(CurrentEntry);
        if (target is null) return;
        var nav = NavItems.FirstOrDefault(item => item.Key == target.PageKey);
        if (nav is null)
        {
            UpdateHistoryState();
            return;
        }
        _navigatingHistory = true;
        try
        {
            await FocusPageAsync(nav, target.TargetId);
            SetStatus($"已返回 · {nav.Label}");
        }
        finally
        {
            _navigatingHistory = false;
            UpdateHistoryState();
        }
    }

    [RelayCommand]
    private async Task GoForwardAsync()
    {
        if (!_history.CanGoForward) return;
        var target = _history.GoForward(CurrentEntry);
        if (target is null) return;
        var nav = NavItems.FirstOrDefault(item => item.Key == target.PageKey);
        if (nav is null)
        {
            UpdateHistoryState();
            return;
        }
        _navigatingHistory = true;
        try
        {
            await FocusPageAsync(nav, target.TargetId);
            SetStatus($"已前进 · {nav.Label}");
        }
        finally
        {
            _navigatingHistory = false;
            UpdateHistoryState();
        }
    }

    private void UpdateHistoryState()
    {
        OnPropertyChanged(nameof(CanGoBack));
        OnPropertyChanged(nameof(CanGoForward));
    }

    [RelayCommand]
    private async Task RefreshCurrentAsync()
    {
        if (CurrentPage is IPage page)
        {
            await page.RefreshAsync();
            SetStatus("已刷新 · " + PageTitle);
        }
    }

    [RelayCommand]
    private async Task OpenSleepAsync() => await NavigateAsync("sleep");

    private void UpdatePendingCount(int count)
    {
        _sleepNav.Badge = Math.Max(0, count);
        PendingText = count > 0 ? $"待裁决 {count}" : "待裁决";
        HasPending = count > 0;
    }
}
