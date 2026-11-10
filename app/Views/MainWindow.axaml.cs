using System.ComponentModel;
using System.Runtime.InteropServices;
using Avalonia;
using Avalonia.Animation;
using Avalonia.Animation.Easings;
using Avalonia.Controls;
using Avalonia.Controls.Presenters;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Services;
using Engram.App.ViewModels;

namespace Engram.App.Views;

public partial class MainWindow : Window
{
    private MainWindowViewModel? _model;
    private CancellationTokenSource? _paletteHide;
    // The palette is modal; closing it must return the keyboard where it was.
    private Control? _paletteOpener;
    private bool _pageFadeActive;
    private long _pageFadeStartedAt;
    private Style? _itemMotionStyle;
    private readonly List<Style> _reducedControlStyles = new();
    private bool? _itemMotionReduced;
    private string? _chromeTheme;
    // Windows hides the window while minimized and can expire the compositor
    // surfaces behind it; see SettleMotionForRestore/RequestRestoreRepaint.
    private bool _wasMinimized;
    private bool _restoreRepaintPosted;

    public MainWindow()
    {
        InitializeComponent();
        AddHandler(KeyDownEvent, OnWindowKeyDown, RoutingStrategies.Tunnel);
        AddHandler(PointerPressedEvent, OnWindowPointerPressed, RoutingStrategies.Tunnel);
        // DWM repaints the caption on activation and on a state change; a pinned
        // caption only needs re-asserting when the theme changed underneath us.
        Activated += (_, _) => OnWindowActivated();
    }

    private void OnWindowActivated()
    {
        ApplyWindowChrome(force: false);
        // Activation can arrive before or after the state change depending on
        // the Windows message order, so both paths settle once and only once.
        if (!_wasMinimized) return;
        _wasMinimized = false;
        SettleMotionForRestore();
        RequestRestoreRepaint();
    }

    protected override void OnPropertyChanged(AvaloniaPropertyChangedEventArgs change)
    {
        base.OnPropertyChanged(change);
        if (change.Property != WindowStateProperty) return;
        if (WindowState == WindowState.Minimized)
        {
            // Remember that the window actually went away: a plain activation
            // after this point owes the UI a repaint.
            _wasMinimized = true;
            return;
        }
        if (!_wasMinimized) return;
        _wasMinimized = false;
        SettleMotionForRestore();
        RequestRestoreRepaint();
    }

    /// <summary>
    /// Nothing may be resting at an opacity a transition never got to finish:
    /// while the window is minimized the render clock is not ticking, so a page
    /// fade or palette fade caught in flight would keep its stale start value.
    /// Landing the state here means the restored window never shows an
    /// invisible page whose only rescue was the next mouse move.
    /// </summary>
    private void SettleMotionForRestore()
    {
        _pageFadeActive = false;
        if (this.FindControl<ContentControl>("PageHost") is { } pageHost)
        {
            pageHost.Transitions = null;
            pageHost.Opacity = 1;
        }

        var palette = this.FindControl<Grid>("PaletteHost");
        var panel = this.FindControl<Border>("PalettePanel");
        if (palette is null || panel is null) return;

        // A pending close belongs to the window that was minimized; on restore
        // it either finishes right now (palette closed) or is cancelled because
        // the palette is still open.
        _paletteHide?.Cancel();
        _paletteHide?.Dispose();
        _paletteHide = null;
        var open = _model?.PaletteOpen == true;
        panel.Transitions = null;
        panel.Opacity = 1;
        if (open)
        {
            if (panel.RenderTransform is TranslateTransform translate)
            {
                translate.Transitions = null;
                translate.Y = 0;
            }
        }
        else
        {
            panel.RenderTransform = null;
        }
        palette.IsVisible = open;
        palette.IsHitTestVisible = open;
        if (this.FindControl<Grid>("ShellContent") is { } shell)
            shell.IsHitTestVisible = !open;
    }

    /// <summary>
    /// Forces the compositor to rebuild the draw list for every visual. The
    /// symptom this exists for is "some controls vanish after restore and come
    /// back when the pointer moves": the pointer transition dirties the control
    /// under the cursor, so only that one repaints. Marking the whole tree dirty
    /// once is cheap (one restore, no per-frame cost) and makes the restore
    /// independent of where the cursor happens to be.
    /// </summary>
    private void RequestRestoreRepaint()
    {
        if (_restoreRepaintPosted) return;
        _restoreRepaintPosted = true;
        Dispatcher.UIThread.Post(() =>
        {
            _restoreRepaintPosted = false;
            if (!IsVisible) return;
            foreach (var visual in this.GetVisualDescendants().OfType<Visual>())
            {
                visual.InvalidateVisual();
            }
            InvalidateMeasure();
            InvalidateVisual();
        }, DispatcherPriority.Render);
    }

    private void OnWindowPointerPressed(object? sender, PointerPressedEventArgs e)
    {
        var kind = e.GetCurrentPoint(this).Properties.PointerUpdateKind;
        if (kind == PointerUpdateKind.XButton1Pressed)
        {
            _model?.GoBackCommand.Execute(null);
            e.Handled = true;
        }
        else if (kind == PointerUpdateKind.XButton2Pressed)
        {
            _model?.GoForwardCommand.Execute(null);
            e.Handled = true;
        }
    }

    private void OnWindowKeyDown(object? sender, KeyEventArgs e)
    {
        // A global Escape KeyBinding would be matched before the page's
        // tunnelling handler and eat the episode reader's Esc. Only own Esc
        // while the palette is actually open.
        if (e.Key == Key.Escape && _model?.PaletteOpen == true)
        {
            _model.ClosePaletteCommand.Execute(null);
            e.Handled = true;
        }
    }

    private void ApplyPlacement()
    {
        var screen = Screens.Primary;
        if (screen is null) return;

        var saved = WindowPlacementStore.Load();
        var state = saved ?? WindowPlacement.Default(screen.WorkingArea, screen.Scaling);
        var clamped = WindowPlacement.Clamp(state, screen.WorkingArea, screen.Scaling);

        Width = clamped.Width;
        Height = clamped.Height;
        Position = new PixelPoint(clamped.X, clamped.Y);
        if (saved?.Maximized == true) WindowState = WindowState.Maximized;
    }

    protected override void OnOpened(EventArgs e)
    {
        base.OnOpened(e);
        ApplyPlacement();
        ApplyWindowChrome(force: true);
        // The window handle may be recreated during the first layout pass; the
        // delayed retry is idempotent and cheap.
        DispatcherTimer.RunOnce(() => ApplyWindowChrome(force: true), TimeSpan.FromMilliseconds(120));
        // Motion can flip while the window is open; the style list is the only
        // lever that reaches ListBoxItems created by control templates.
        MotionSettings.Changed += OnMotionChanged;
        ThemeService.Changed += OnThemeChanged;
        ApplyReducedStyles();
    }

    private void OnThemeChanged()
    {
        // DynamicResource brushes update themselves; the native caption does
        // not, and neither do the cached brushes behind status dots.
        ApplyWindowChrome(force: true);
    }

    protected override void OnDataContextChanged(EventArgs e)
    {
        base.OnDataContextChanged(e);
        if (_model is not null)
        {
            _model.PropertyChanged -= OnModelPropertyChanged;
            _model.PageReady -= OnPageReady;
        }
        _model = DataContext as MainWindowViewModel;
        if (_model is not null)
        {
            _model.PropertyChanged += OnModelPropertyChanged;
            _model.PageReady += OnPageReady;
        }
    }

    private void OnModelPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(MainWindowViewModel.PaletteOpen))
        {
            // Closing restores the opener inside AnimatePalette(); focusing the
            // page here would immediately steal that back. A palette command
            // that navigates still reaches FocusPage through CurrentPage.
            AnimatePalette();
        }
        if (e.PropertyName == nameof(MainWindowViewModel.WindowTitle)) Title = _model?.WindowTitle ?? "Engram";
    }

    /// <summary>
    /// The page's first real render, not merely "a new ContentControl value":
    /// fading on CurrentPage used to fade in the skeleton, so the page content
    /// snapped in after the fade was already over.
    /// </summary>
    private void OnPageReady(object? sender, EventArgs e)
    {
        FadePage();
        FocusPage();
    }

    private void FocusPage()
    {
        // Navigation clicks leave focus on the nav button; page-level key
        // handlers (a/d, j/k, Ctrl+S) would never see the next keystroke.
        Dispatcher.UIThread.Post(() =>
        {
            var host = this.FindControl<ContentControl>("PageHost");
            // Content is the page view model; the DataTemplate-created view
            // lives below the ContentPresenter. Switching on Content never
            // matched a view and silently left focus on the nav button.
            var view = host?.GetVisualDescendants().FirstOrDefault(
                control => control is SleepView or MemoryView or RecallView or SettingsView or PersonaView or HostsView);
            switch (view)
            {
                case SleepView sleep:
                    sleep.FocusDefault();
                    break;
                case MemoryView memory:
                    memory.FocusDefault();
                    break;
                case RecallView recall:
                    recall.FocusDefault();
                    break;
                case SettingsView settings:
                    settings.Focus();
                    break;
                case PersonaView persona:
                    persona.FocusDefault();
                    break;
                case HostsView hosts:
                    hosts.FocusDefault();
                    break;
                case Control control:
                    control.Focus();
                    break;
            }
        }, DispatcherPriority.Input);
    }

    private void AnimatePalette()
    {
        var host = this.FindControl<Grid>("PaletteHost");
        var panel = this.FindControl<Border>("PalettePanel");
        var input = this.FindControl<TextBox>("PaletteInput");
        var shell = this.FindControl<Grid>("ShellContent");
        if (host is null || panel is null) return;

        // A pending hide belongs to the previous cycle; opening again must not
        // let it yank the panel out from under the new fade.
        _paletteHide?.Cancel();
        _paletteHide?.Dispose();
        _paletteHide = null;

        var plan = MotionSettings.Current;

        if (_model?.PaletteOpen == true)
        {
            // Opening: remember the element that had focus so Escape can put it
            // back. Re-entering an already-open palette must not overwrite it.
            if (host.IsVisible != true)
            {
                _paletteOpener = FocusManager?.GetFocusedElement() as Control;
            }
            host.IsVisible = true;
            host.IsHitTestVisible = true;
            // The palette sits in its own layer above the shell, so switching
            // the shell off makes the page/rail/command bar unreachable without
            // touching the overlay or its keyboard handling.
            if (shell is not null) shell.IsHitTestVisible = false;

            if (!plan.Animatable)
            {
                panel.Opacity = 1;
                panel.Transitions = null;
                panel.RenderTransform = null;
                input?.Focus();
                input?.SelectAll();
                return;
            }

            var translate = new TranslateTransform(0, 8);
            panel.RenderTransform = translate;
            // Drop the previous transition first: resetting the value for this
            // fade must be a jump, not an animation from the last cycle's stop.
            panel.Transitions = null;
            panel.Opacity = 0;
            panel.Transitions = new Transitions
            {
                new DoubleTransition
                {
                    Property = OpacityProperty,
                    Duration = plan.PaletteFade,
                    Easing = MotionPlan.Easing,
                },
            };
            translate.Transitions = new Transitions
            {
                new DoubleTransition
                {
                    Property = TranslateTransform.YProperty,
                    Duration = plan.PaletteRise,
                    Easing = MotionPlan.Easing,
                },
            };
            Dispatcher.UIThread.Post(() =>
            {
                panel.Opacity = 1;
                translate.Y = 0;
                input?.Focus();
                input?.SelectAll();
            }, DispatcherPriority.Input);
            return;
        }

        // Closing: hit testing stops immediately, the fade only delays hiding.
        // Leaving a transparent overlay live would swallow every click.
        host.IsHitTestVisible = false;
        if (shell is not null) shell.IsHitTestVisible = true;
        var opener = _paletteOpener;
        _paletteOpener = null;
        Dispatcher.UIThread.Post(() => opener?.Focus(), DispatcherPriority.Input);

        if (!plan.Animatable)
        {
            host.IsVisible = false;
            panel.Opacity = 1;
            panel.Transitions = null;
            panel.RenderTransform = null;
            return;
        }

        panel.Transitions = new Transitions
        {
            new DoubleTransition
            {
                Property = OpacityProperty,
                Duration = plan.PaletteFade,
                Easing = MotionPlan.Easing,
            },
        };
        panel.Opacity = 0;
        SchedulePaletteHide(host, panel, plan.PaletteFade + plan.PaletteCloseGrace);
    }

    private void SchedulePaletteHide(Grid host, Border panel, TimeSpan delay)
    {
        var cts = new CancellationTokenSource();
        _paletteHide = cts;
        _ = HidePaletteAfterAsync(host, panel, delay, cts);
    }

    private async Task HidePaletteAfterAsync(Grid host, Border panel, TimeSpan delay, CancellationTokenSource cts)
    {
        try
        {
            await Task.Delay(delay, cts.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            return;
        }

        // DispatcherTimer does not advance under the headless test pump, so the
        // hide is driven by a task delay and marshalled back to the UI thread
        // explicitly. The generation check makes a stale cycle a no-op.
        Dispatcher.UIThread.Post(() =>
        {
            if (!ReferenceEquals(cts, _paletteHide)) return;
            _paletteHide = null;
            // Reset for the next open without animating that reset: the fade is
            // over, so this is a state restore, not a second transition.
            panel.Transitions = null;
            host.IsVisible = false;
            panel.Opacity = 1;
            panel.RenderTransform = null;
        });
    }

    private void FadePage()
    {
        var host = this.FindControl<ContentControl>("PageHost");
        if (host is null) return;
        var plan = MotionSettings.Current;

        if (!plan.Animatable)
        {
            host.Transitions = null;
            host.Opacity = 1;
            return;
        }

        // A second navigation inside the fade window must not restart the fade:
        // resetting Opacity mid-flight would snap the new page to black and
        // animate from there. Let the in-flight fade finish instead.
        var now = Environment.TickCount64;
        if (_pageFadeActive && now - _pageFadeStartedAt < (long)plan.PageFade.TotalMilliseconds) return;
        _pageFadeActive = true;
        _pageFadeStartedAt = now;

        // Detach the previous transition before changing the value: re-attaching
        // while the last fade is in flight would animate from its stale stop.
        host.Transitions = null;
        host.Opacity = 0;
        host.Transitions = new Transitions
        {
            new DoubleTransition
            {
                Property = OpacityProperty,
                Duration = plan.PageFade,
                Easing = MotionPlan.Easing,
            },
        };
        Dispatcher.UIThread.Post(() =>
        {
            host.Opacity = 1;
            DispatcherTimer.RunOnce(() => _pageFadeActive = false, plan.PageFade);
        }, DispatcherPriority.Render);
    }

    private void OnMotionChanged()
    {
        if (Dispatcher.UIThread.CheckAccess()) ApplyReducedStyles();
        else Dispatcher.UIThread.Post(ApplyReducedStyles);
    }

    /// <summary>
    /// Reduced motion has to reach ListBoxItems that already exist, which a
    /// `Window.reduced` ancestor selector cannot do. Window styles are applied
    /// after Application.Styles, so one null-setter wins over Tokens.axaml's
    /// shared 120ms hover transition. The transition lives on the item's
    /// ContentPresenter (the element the hover/selected Background setters
    /// target), so the override must too.
    /// </summary>
    private void ApplyReducedStyles()
    {
        var reduced = !MotionSettings.Current.Animatable;
        if (_itemMotionReduced == reduced && _itemMotionStyle is not null &&
            _reducedControlStyles.Count == (reduced ? ReducedControlStyles().Count() : 0)) return;

        if (_itemMotionStyle is not null)
        {
            Styles.Remove(_itemMotionStyle);
            _itemMotionStyle = null;
        }

        // FluentAvalonia animates its own controls through transitions attached
        // in the control theme. A Window-level null setter is the only place
        // that can override them for controls that already exist, so reduced
        // motion also clears those transitions (C1).
        foreach (var style in _reducedControlStyles) Styles.Remove(style);
        _reducedControlStyles.Clear();
        if (reduced)
        {
            // Reduced motion is a state, not a duration: a page fade or palette
            // close that is already in flight must land on its end value now,
            // otherwise turning the setting off leaves the UI animating.
            _pageFadeActive = false;
            if (this.FindControl<ContentControl>("PageHost") is { } pageHost)
            {
                pageHost.Transitions = null;
                pageHost.Opacity = 1;
            }

            _paletteHide?.Cancel();
            _paletteHide?.Dispose();
            _paletteHide = null;
            if (this.FindControl<Grid>("PaletteHost") is { } paletteHost &&
                this.FindControl<Border>("PalettePanel") is { } palettePanel)
            {
                var open = _model?.PaletteOpen == true;
                palettePanel.Transitions = null;
                palettePanel.RenderTransform = null;
                palettePanel.Opacity = 1;
                paletteHost.IsVisible = open;
                paletteHost.IsHitTestVisible = open;
                if (this.FindControl<Grid>("ShellContent") is { } shell)
                    shell.IsHitTestVisible = !open;
            }

            foreach (var style in ReducedControlStyles())
            {
                _reducedControlStyles.Add(style);
                Styles.Add(style);
            }
        }

        // Adding a style invalidates matching template children; removing one
        // alone would leave the old (null) value in place instead of restoring
        // Tokens.axaml's transition, so the full style is re-added each time.
        _itemMotionStyle = reduced
            ? ListItemTransitionStyle(null)
            : ListItemTransitionStyle(new Transitions
            {
                new BrushTransition
                {
                    Property = BackgroundProperty,
                    Duration = MotionPlan.Full.HoverBrush,
                    Easing = MotionPlan.Easing,
                },
            });
        _itemMotionReduced = reduced;
        Styles.Add(_itemMotionStyle);
    }

    private static Style ListItemTransitionStyle(Transitions? transitions)
    {
        var style = new Style(x => x.OfType<ListBoxItem>().Template().OfType<ContentPresenter>());
        style.Setters.Add(new Setter(Animatable.TransitionsProperty, transitions));
        return style;
    }

    /// <summary>
    /// Control themes from FluentAvalonia animate pointer-over/press states.
    /// These window-level styles null those transitions while reduced motion is
    /// on; removing them restores the theme value for the next normal launch.
    /// </summary>
    private static IEnumerable<Style> ReducedControlStyles()
    {
        yield return NoTransitions(x => x.OfType<Button>());
        yield return NoTransitions(x => x.OfType<ToggleButton>());
        yield return NoTransitions(x => x.OfType<ToggleSwitch>());
        yield return NoTransitions(x => x.OfType<CheckBox>());
        yield return NoTransitions(x => x.OfType<RadioButton>());
        yield return NoTransitions(x => x.OfType<ComboBox>());
        yield return NoTransitions(x => x.OfType<TextBox>());
        yield return NoTransitions(x => x.OfType<MenuItem>());
        yield return NoTransitions(x => x.OfType<TabItem>());
    }

    private static Style NoTransitions(Func<Selector?, Selector> selector)
    {
        var style = new Style(selector);
        style.Setters.Add(new Setter(Animatable.TransitionsProperty, null));
        return style;
    }

    private void OnPaletteKeyDown(object? sender, KeyEventArgs e)
    {
        if (_model is null) return;
        switch (e.Key)
        {
            case Key.Tab:
                TrapPaletteFocus(e);
                break;
            case Key.Down:
                _model.MovePaletteSelection(1);
                e.Handled = true;
                break;
            case Key.Up:
                _model.MovePaletteSelection(-1);
                e.Handled = true;
                break;
            case Key.Enter:
                _model.RunPaletteCommand.Execute(null);
                e.Handled = true;
                break;
            case Key.Escape:
                _model.ClosePaletteCommand.Execute(null);
                e.Handled = true;
                break;
        }
    }

    /// <summary>
    /// Keeps Tab inside the modal palette. The shell is hit-test-disabled while
    /// the palette is open; without this the focus order would walk behind it.
    /// </summary>
    private void TrapPaletteFocus(KeyEventArgs e)
    {
        var panel = this.FindControl<Border>("PalettePanel");
        if (panel is null) return;
        var targets = panel.GetVisualDescendants()
            .OfType<Control>()
            .Where(control => control.Focusable && control.IsEffectivelyEnabled && control.IsEffectivelyVisible)
            .ToList();
        if (targets.Count == 0) return;
        var focused = FocusManager?.GetFocusedElement();
        var index = targets.FindIndex(control => ReferenceEquals(control, focused));
        var step = e.KeyModifiers.HasFlag(KeyModifiers.Shift) ? -1 : 1;
        var next = index < 0 ? 0 : (index + step + targets.Count) % targets.Count;
        targets[next].Focus();
        e.Handled = true;
    }

    private void OnPaletteItemClicked(object? sender, PointerReleasedEventArgs e)
    {
        if (_model is null || sender is not ListBox list) return;
        if (e.Source is not Visual visual) return;
        if (visual.FindAncestorOfType<ListBoxItem>() is null) return;
        if (list.SelectedItem is not null)
        {
            _model.RunPaletteCommand.Execute(null);
            e.Handled = true;
        }
    }

    private void OnPaletteBackdropPressed(object? sender, PointerPressedEventArgs e)
    {
        _model?.ClosePaletteCommand.Execute(null);
    }

    private void OnPalettePanelPressed(object? sender, PointerPressedEventArgs e) => e.Handled = true;

    protected override void OnClosing(WindowClosingEventArgs e)
    {
        if (Screens.Primary is not null)
        {
            WindowPlacementStore.Save(new WindowPlacementState(
                Width,
                Height,
                Position.X,
                Position.Y,
                WindowState == WindowState.Maximized));
        }
        base.OnClosing(e);
    }

    protected override void OnClosed(EventArgs e)
    {
        // Static event + pending timer both outlive a window unless released.
        MotionSettings.Changed -= OnMotionChanged;
        ThemeService.Changed -= OnThemeChanged;
        if (_model is not null) _model.PageReady -= OnPageReady;
        _paletteHide?.Cancel();
        _paletteHide?.Dispose();
        _paletteHide = null;
        base.OnClosed(e);
    }

    private void ApplyWindowChrome(bool force)
    {
        if (!OperatingSystem.IsWindows()) return;
        if (!force && _chromeTheme == ThemeService.Name) return;
        var handle = TryGetPlatformHandle()?.Handle ?? IntPtr.Zero;
        if (handle == IntPtr.Zero) return;
        _chromeTheme = ThemeService.Name;

        // Windows 11 22H2+: pin caption/text/border to the app palette. The
        // values come from the token dictionary so a palette change cannot
        // leave the native chrome on the old colour.
        var caption = ToColorRef(BrushColor("Bg", "#0A0C0F"));
        var text = ToColorRef(BrushColor("Text", "#E9E3D7"));
        var border = ToColorRef(BrushColor("Line", "#2A3236"));
        var applied = DwmSetWindowAttribute(handle, 35, ref caption, sizeof(int)) == 0;
        DwmSetWindowAttribute(handle, 36, ref text, sizeof(int));
        DwmSetWindowAttribute(handle, 34, ref border, sizeof(int));
        if (applied) return;

        // Windows 10 1809+: immersive dark caption; 20 on current builds, 19 on
        // older. The flag follows the theme: 0 restores the light caption.
        var enabled = ThemeService.IsLight ? 0 : 1;
        if (DwmSetWindowAttribute(handle, 20, ref enabled, sizeof(int)) != 0)
            DwmSetWindowAttribute(handle, 19, ref enabled, sizeof(int));
    }

    private static Color BrushColor(string key, string fallback)
    {
        if (Application.Current?.TryGetResource(key, ThemeService.Current, out var value) == true &&
            value is SolidColorBrush brush)
        {
            return brush.Color;
        }
        return Color.Parse(fallback);
    }

    private static int ToColorRef(Color color) => (color.B << 16) | (color.G << 8) | color.R;

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);
}
