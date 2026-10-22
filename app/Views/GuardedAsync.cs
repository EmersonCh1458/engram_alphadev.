namespace Engram.App.Views;

/// <summary>XAML event handlers must be `void`, but clipboard and click work is
/// asynchronous. This wrapper keeps that work in a `Task` whose failures are
/// observed and forwarded to the caller instead of terminating the process as
/// an unhandled `async void` exception.</summary>
internal static class GuardedAsync
{
    public static async Task RunGuardedAsync(Func<Task> action, Action<Exception> onError)
    {
        try
        {
            await action();
        }
        catch (Exception ex)
        {
            onError(ex);
        }
    }
}
