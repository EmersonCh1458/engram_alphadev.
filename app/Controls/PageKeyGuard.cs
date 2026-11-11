using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;

namespace Engram.App.Controls;

/// <summary>
/// Page shortcuts are wired as tunnelling handlers, so they see a keystroke
/// before the focused control does. These sources have their own behaviour —
/// Enter/Space activates a button, Space toggles a checkbox, letters type — and
/// must win over the page's j/k/a/d/Enter shortcuts.
/// </summary>
public static class PageKeyGuard
{
    public static bool IsInteractive(object? source) => source is
        Button
        or ToggleButton
        or CheckBox
        or RadioButton
        or ComboBox
        or TextBox
        or Slider
        or ScrollBar
        or HyperlinkButton
        or NumericUpDown;
}
