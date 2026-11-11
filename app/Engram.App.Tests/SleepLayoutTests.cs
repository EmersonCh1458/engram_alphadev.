using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// 睡眠工作台的排版契约。四个缺陷都是截图先抓到的：操作条把长说明摆到中间、
/// 详情头部打印裸枚举、队列行与详情面同一个底色、筛选写 DRAFT。这里断言可视树
/// 的实测属性与几何，不比对 XAML 文本——居中、换底、裸枚举每一样都只在布局
/// 跑完之后才看得出来。
/// </summary>
[Collection("motion")]
public class SleepLayoutTests
{
    private static ProposalRow Row(string id) => new(
        id, "emergence", "涌现", "未命名提案", "10-27 09:55", "accepted", "复核 9/9",
        false, Brushes.Transparent);

    private static (Window Window, SleepView View, SleepViewModel Model) Host(
        string? detailStatus = null)
    {
        var vm = new SleepViewModel();
        var row = Row("prop_sleep");
        vm.Proposals.Add(row);
        vm.QueueRows.Add(row);
        vm.HasQueueRows = true;
        // 详情在 Show 之前给：显示后再改属性要再泵一次渲染，headless 下那条路径
        // 会跟合成器抢线程（记忆页排版测试同样踩过）。
        if (detailStatus is not null)
        {
            vm.DetailStatus = detailStatus;
            vm.DetailKindLabel = "涌现";
            vm.DetailId = "prop_sleep";
            vm.HasDetail = true;
            vm.CanDecide = detailStatus == "accepted";
        }

        var view = new SleepView { DataContext = vm };
        var window = new Window { Width = 1360, Height = 860, Content = view };
        window.Show();
        // 只驱动布局、不泵渲染：RunJobs 会顺带提交合成器，headless 下偶发
        // InvalidOperationException("different thread owns it")。两次：第一遍建
        // 行容器，第二遍让容器在已知尺寸里再 arrange 一次。
        window.UpdateLayout();
        window.UpdateLayout();
        return (window, view, vm);
    }

    // 令牌走 Display.Token：和页面拿到的是同一份资源，不必猜主题变体。
    private static Color TokenColor(string key) => BrushColor(Display.Token(key));

    private static Color BrushColor(IBrush? brush) =>
        Assert.IsAssignableFrom<ISolidColorBrush>(brush).Color;

    private static double Left(Visual visual, Visual root) =>
        visual.TranslatePoint(new Point(0, 0), root)!.Value.X;

    private static ListBoxItem QueueItem(SleepView view)
    {
        var list = view.FindControl<ListBox>("ProposalList");
        Assert.NotNull(list);
        var item = list!.GetVisualDescendants().OfType<ListBoxItem>().FirstOrDefault();
        Assert.NotNull(item);
        return item!;
    }

    [AvaloniaFact]
    public void FooterCaptionSitsLeftAndTheButtonsHoldTheRightEdge()
    {
        var (window, view, _) = Host("accepted");
        try
        {
            var grid = view.FindControl<Grid>("SingleFooter");
            var caption = view.FindControl<TextBlock>("SingleFooterCaption");
            var buttons = view.FindControl<StackPanel>("SingleFooterButtons");
            Assert.NotNull(grid);
            Assert.NotNull(caption);
            Assert.NotNull(buttons);
            Assert.True(grid!.IsVisible, "单条模式下操作条没显示，说明排版契约没被验证到");

            // 说明是一行事实陈述，左对齐、不吸走视觉重量：旧版靠 MaxWidth=680
            // 加 Stretch 自动居中，读起来像一个标题。
            Assert.Equal(TextAlignment.Left, caption!.TextAlignment);
            Assert.Equal(HorizontalAlignment.Left, caption.HorizontalAlignment);
            Assert.Equal(TextWrapping.NoWrap, caption.TextWrapping);
            Assert.Equal(TextTrimming.CharacterEllipsis, caption.TextTrimming);
            Assert.Contains("meta", caption.Classes);
            Assert.Equal(12d, caption.FontSize);
            Assert.Equal(TokenColor("TextDim"), BrushColor(caption.Foreground));

            // 按钮组靠右：右边缘贴齐操作条，说明在它左边。
            Assert.Equal(HorizontalAlignment.Right, buttons!.HorizontalAlignment);
            Assert.True(Math.Abs(grid.Bounds.Width - buttons.Bounds.Right) <= 1,
                $"按钮右边缘 {buttons.Bounds.Right}，操作条宽 {grid.Bounds.Width}");
            Assert.True(caption.Bounds.X <= 1, $"说明左边缘在 {caption.Bounds.X}，没有贴左");
            Assert.True(caption.Bounds.Right <= buttons.Bounds.X + 1,
                $"说明右边缘 {caption.Bounds.Right} 压到了按钮起始 {buttons.Bounds.X}");
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void DetailStatusSpeaksChineseAndKeepsTheRawEnumInTheTooltip()
    {
        var (window, view, _) = Host("accepted");
        try
        {
            var status = view.FindControl<TextBlock>("DetailStatusText");
            Assert.NotNull(status);
            Assert.Equal("已接受", status!.Text);
            Assert.Equal("accepted", ToolTip.GetTip(status));

            // 状态前那根 2px 色条属于类型（涌现），不是状态，也不该被读成竖线：
            // 找到它所在的分组，确认它和类型名同组且紧邻。
            var statusGroup = Assert.IsAssignableFrom<StackPanel>(status.Parent);
            var metaRow = Assert.IsAssignableFrom<StackPanel>(statusGroup.Parent);
            var kindGroup = Assert.IsAssignableFrom<StackPanel>(metaRow.Children[0]);
            var kindBar = kindGroup.Children.OfType<Border>().First();
            var kindText = kindGroup.Children.OfType<TextBlock>().First();
            Assert.Equal("涌现", kindText.Text);
            Assert.Equal(2d, kindBar.Bounds.Width);
            Assert.True(
                Left(kindText, view) - (Left(kindBar, view) + kindBar.Bounds.Width) <= 6,
                "类型色条离类型名太远，会被读成一根孤立的竖线");
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void QueueRowsSitOnPanel2WhileTheDetailSurfaceStaysOnPanel()
    {
        var (window, view, _) = Host("accepted");
        try
        {
            var item = QueueItem(view);
            var panel2 = TokenColor("Panel2");
            var panel = TokenColor("Panel");
            Assert.NotEqual(panel2, panel);

            var rowColor = BrushColor(item.Background);
            Assert.Equal(panel2, rowColor);

            // 详情面留在 Panel：两栏必须是两块不同的表面，否则分不出「队列」
            // 和「正在看的那一条」。
            var detail = view.FindControl<Border>("DetailSurface");
            Assert.NotNull(detail);
            Assert.Equal(panel, BrushColor(detail!.Background));
            Assert.NotEqual(panel, rowColor);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void DraftFilterSaysWhatItDoesAndKeepsTheEnumAsANote()
    {
        var (window, view, _) = Host("accepted");
        try
        {
            var filter = view.FindControl<CheckBox>("DraftFilter");
            Assert.NotNull(filter);
            Assert.Equal("仅草稿", filter!.Content);

            // 枚举值留作 12px mono 尾注（§7 双标），不是删掉。
            var note = view.FindControl<TextBlock>("DraftFilterEnum");
            Assert.NotNull(note);
            Assert.Equal("DRAFT", note!.Text);
            Assert.Equal(12d, note.FontSize);
            Assert.Contains("mono", note.Classes);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void SignatureMomentStaysInsideTheMotionBudget()
    {
        // §8：签名时刻只有这里一处落在睡眠裁决上，180ms 飞离 + 200ms 计数，
        // 全站任何时长不超过 240ms。
        Assert.Equal(180d, SleepViewModel.DecisionExitDuration.TotalMilliseconds, 3);
        Assert.Equal(200d, SleepViewModel.DecisionCountRollDuration.TotalMilliseconds, 3);
        Assert.True(SleepViewModel.DecisionExitDuration.TotalMilliseconds <= 240);
        Assert.True(SleepViewModel.DecisionCountRollDuration.TotalMilliseconds <= 240);
    }

    [AvaloniaFact]
    public void DecidedRowSlidesLeftAndFadesOut()
    {
        MotionSettings.SetReducedMotion(false);
        try
        {
            var vm = new SleepViewModel();
            var row = Row("prop_exit");

            var exit = vm.PlayDecisionExitAsync(row);
            Assert.False(exit.IsCompleted, "180ms 的行飞离没有落成动画，直接置位了");
            Assert.True(SpinUntil(() => exit.IsCompleted), "行飞离没有在 2s 内结束");

            // §8：终点精确写在 8px 与全透明上，曲线只负责过程。
            Assert.Equal(-8d, row.ExitOffset, 3);
            Assert.Equal(0d, row.ExitOpacity, 3);
        }
        finally
        {
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void ReducedMotionLandsTheDecisionWithoutDisplacement()
    {
        MotionSettings.SetReducedMotion(true);
        try
        {
            var vm = new SleepViewModel();
            var row = Row("prop_reduced");

            var exit = vm.PlayDecisionExitAsync(row);
            Assert.True(exit.IsCompleted, "reduced-motion 下还在跑动画");
            Assert.Equal(0d, row.ExitOffset, 3);
            Assert.Equal(1d, row.ExitOpacity, 3);
        }
        finally
        {
            MotionSettings.SetReducedMotion(false);
        }
    }

    [AvaloniaFact]
    public void DecidedCountRollsInsteadOfJumping()
    {
        MotionSettings.SetReducedMotion(false);
        try
        {
            var vm = new SleepViewModel();
            vm.ShowPendingCount(12);
            Assert.Equal("12 条", vm.CountText);

            vm.RollCountOnNextLoad = true;
            vm.ShowPendingCount(2);
            var seen = new List<string>();
            Assert.True(SpinUntilCount(vm, "2 条", seen), $"计数没有滚到 2 条，停在 {vm.CountText}");

            // 12→2 若是一次瞬移，中间不会出现任何别的值；出现过中间值才说明
            // 200ms 的滚动真的在跑。
            Assert.Contains(seen, text => text != "12 条" && text != "2 条");
        }
        finally
        {
            MotionSettings.SetReducedMotion(false);
        }
    }

    private static void RunJobs() => Dispatcher.UIThread.RunJobs();

    private static bool SpinUntil(Func<bool> condition, int timeoutMs = 2000)
    {
        var start = Stopwatch.StartNew();
        while (start.ElapsedMilliseconds < timeoutMs)
        {
            RunJobs();
            AvaloniaHeadlessPlatform.ForceRenderTimerTick();
            if (condition()) return true;
            Thread.Sleep(10);
        }
        RunJobs();
        return condition();
    }

    private static bool SpinUntilCount(SleepViewModel vm, string expected, List<string> seen,
        int timeoutMs = 2000)
    {
        var start = Stopwatch.StartNew();
        while (start.ElapsedMilliseconds < timeoutMs)
        {
            RunJobs();
            AvaloniaHeadlessPlatform.ForceRenderTimerTick();
            seen.Add(vm.CountText);
            if (vm.CountText == expected) return true;
            Thread.Sleep(10);
        }
        return vm.CountText == expected;
    }
}
