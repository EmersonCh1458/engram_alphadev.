using CommunityToolkit.Mvvm.ComponentModel;

namespace Engram.App.ViewModels;

/// <summary>A designed "next slice" page: honest about what is not built yet.</summary>
public partial class PlaceholderViewModel : ObservableObject, IPage
{
    public PlaceholderViewModel(string title, string body, string detail)
    {
        Title = title;
        Body = body;
        Detail = detail;
    }

    public string Title { get; }
    public string Body { get; }
    public string Detail { get; }

    public Task RefreshAsync() => Task.CompletedTask;

    public Task FocusAsync(string? id) => Task.CompletedTask;
}
