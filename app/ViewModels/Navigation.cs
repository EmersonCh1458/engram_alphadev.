using CommunityToolkit.Mvvm.ComponentModel;
using FluentIcons.Common;

namespace Engram.App.ViewModels;

public sealed partial class NavItem : ObservableObject
{
    public NavItem(string key, string label, Icon icon)
    {
        Key = key;
        Label = label;
        Icon = icon;
    }

    public string Key { get; }
    public string Label { get; }
    public Icon Icon { get; }

    [ObservableProperty]
    private bool _isSelected;

    [ObservableProperty]
    private int _badge;

    public bool HasBadge => Badge > 0;

    public override string ToString() => Label;

    partial void OnBadgeChanged(int value) => OnPropertyChanged(nameof(HasBadge));
}

public sealed record NavGroup(string Label, IReadOnlyList<NavItem> Items);

/// <summary>One row in the command palette. Group is rendered as a quiet tag
/// on the right so pages, actions and memories stay distinguishable without
/// introducing section headers into the keyboard selection order.</summary>
public sealed class PaletteItem
{
    public PaletteItem(
        string group,
        string label,
        string hint,
        Icon icon,
        string? key = null,
        string? id = null,
        Func<Task>? action = null)
    {
        Group = group;
        Label = label;
        Hint = hint;
        Icon = icon;
        Key = key;
        Id = id;
        Action = action;
    }

    public string Group { get; }
    public string Label { get; }
    public string Hint { get; }
    public Icon Icon { get; }
    public string? Key { get; }
    public string? Id { get; }
    public Func<Task>? Action { get; }

    public override string ToString() => Label;
}
