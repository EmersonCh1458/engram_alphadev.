using System;
using System.Threading.Tasks;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>
/// Shared page scaffolding: one busy flag, one error string and the derived
/// <see cref="HasError"/> the views bind to. Every page used to copy this
/// try/catch/finally block (11 sites); the shape is identical, so it lives here.
/// Pages also hear about palette flips here — a brush resolved from a token
/// would otherwise stay frozen on the theme it was built on.
/// </summary>
public abstract partial class EngramViewModel : ObservableObject
{
    [ObservableProperty] private bool _isBusy;
    [ObservableProperty] private string _error = "";
    [ObservableProperty] private bool _hasError;

    /// <summary>Legacy alias kept for views/tests that still say Busy.</summary>
    public bool Busy
    {
        get => IsBusy;
        set => IsBusy = value;
    }

    /// <summary>Legacy alias kept for views/tests that still say ErrorText.</summary>
    public string ErrorText
    {
        get => Error;
        set => Error = value;
    }

    partial void OnIsBusyChanged(bool value)
    {
        OnPropertyChanged(nameof(Busy));
        OnBusyChanged(value);
    }

    partial void OnErrorChanged(string value)
    {
        HasError = !string.IsNullOrWhiteSpace(value);
        OnPropertyChanged(nameof(ErrorText));
    }

    /// <summary>Overridden by pages whose CanExecute depends on the busy flag.</summary>
    protected virtual void OnBusyChanged(bool value)
    {
    }

    protected EngramViewModel()
    {
        ThemeService.Changed += HandleThemeChanged;
    }

    /// <summary>Re-resolve token brushes and rebuild rows; runs on the UI thread.</summary>
    protected virtual void OnThemeChanged()
    {
    }

    private void HandleThemeChanged()
    {
        var dispatcher = Dispatcher.UIThread;
        if (dispatcher.CheckAccess()) OnThemeChanged();
        else dispatcher.Post(OnThemeChanged);
    }

    /// <summary>
    /// Runs <paramref name="work"/> under the shared busy flag. A second caller
    /// while busy is a no-op (the original per-page guard); the error prefix is
    /// joined with the exception message using the app's full-width colon.
    /// </summary>
    /// <summary>The only writer of the flag: pages call RunBusyAsync, never the setter.</summary>
    private void SetBusy(bool busy)
    {
        if (IsBusy == busy) return;
        IsBusy = busy;
    }

    protected async Task RunBusyAsync(Func<Task> work, string errorPrefix, Action? onStart = null)
    {
        if (IsBusy) return;
        SetBusy(true);
        onStart?.Invoke();
        try
        {
            await work();
        }
        catch (Exception ex)
        {
            Error = $"{errorPrefix}：{ex.Message}";
        }
        finally
        {
            SetBusy(false);
        }
    }
}
