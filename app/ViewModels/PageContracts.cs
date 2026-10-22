namespace Engram.App.ViewModels;

/// <summary>A page owns its own data loading; the shell only routes to it.</summary>
public interface IPage
{
    Task RefreshAsync();

    /// <summary>Select an object after a cross-page jump (node id, proposal id).
    /// A null id means "just show the page".</summary>
    Task FocusAsync(string? id);
}

/// <summary>The single cross-page entry point. Pages must not mutate the
/// shell's navigation state directly.</summary>
public interface INavigator
{
    Task NavigateAsync(string pageKey, string? id = null);
}

/// <summary>Transient messages live in one place: the status bar.</summary>
public interface IStatusSink
{
    void SetStatus(string message);
}
