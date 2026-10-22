namespace Engram.App.ViewModels;

/// <summary>Page + target identity used by the shell's back/forward stacks.</summary>
public sealed record NavigationEntry(string PageKey, string? TargetId);

/// <summary>
/// In-session navigation history. Page view models are singletons, so filters
/// survive on their own; the target id restores the selected node/proposal.
/// </summary>
public sealed class NavigationHistory
{
    private const int MaxEntries = 50;
    private readonly List<NavigationEntry> _back = [];
    private readonly List<NavigationEntry> _forward = [];

    public bool CanGoBack => _back.Count > 0;
    public bool CanGoForward => _forward.Count > 0;

    public void Record(NavigationEntry entry)
    {
        if (_back.Count > 0 && _back[^1] == entry)
        {
            _forward.Clear();
            return;
        }
        _back.Add(entry);
        if (_back.Count > MaxEntries) _back.RemoveAt(0);
        _forward.Clear();
    }

    public NavigationEntry? GoBack(NavigationEntry current)
    {
        if (_back.Count == 0) return null;
        var target = _back[^1];
        _back.RemoveAt(_back.Count - 1);
        _forward.Add(current);
        return target;
    }

    public NavigationEntry? GoForward(NavigationEntry current)
    {
        if (_forward.Count == 0) return null;
        var target = _forward[^1];
        _forward.RemoveAt(_forward.Count - 1);
        _back.Add(current);
        return target;
    }
}
