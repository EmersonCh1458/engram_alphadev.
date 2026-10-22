using Avalonia.Controls;
using Avalonia.Threading;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class PersonaView : UserControl
{
    public PersonaView()
    {
        InitializeComponent();
    }

    /// <summary>Give the page its keyboard entry point after navigation.</summary>
    public void FocusDefault()
    {
        Dispatcher.UIThread.Post(() =>
        {
            var box = this.FindControl<TextBox>("NameBox");
            var host = this.FindControl<ComboBox>("HostBox");
            _ = box is { IsVisible: true } ? box.Focus() : host?.Focus();
        });
    }
}
