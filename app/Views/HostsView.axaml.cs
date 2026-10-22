using Avalonia.Controls;
using Avalonia.Threading;

namespace Engram.App.Views;

public partial class HostsView : UserControl
{
    public HostsView()
    {
        InitializeComponent();
    }

    /// <summary>Give the page its keyboard entry point after navigation.</summary>
    public void FocusDefault()
    {
        Dispatcher.UIThread.Post(() => this.FindControl<ListBox>("HostList")?.Focus());
    }
}
