using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless.XUnit;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// 记忆页列表的排版契约。四个缺陷都被截图抓到过一次（日期裁掉分钟、状态裸英文、
/// 标题折成两行、Inspector 标题用页面字阶），所以这里断言可视树的实测几何，
/// 而不是只比对 XAML 文本：列宽是内容推导还是写死，只有布局跑完才看得出。
/// </summary>
public class MemoryLayoutTests
{
    // 日期最宽的情形：MM-dd HH:mm。三条样本的标题长度悬殊，其中一条带显式换行。
    private const string Stamp = "10-21 11:38";
    private const double DateColumnWidth = 84;

    private static MemoryRow Row(string id, string title, string status) => new(
        id, "fact", status, "经验", Brushes.Transparent, Brushes.Transparent,
        title, "dsh", Stamp);

    private static (Window Window, MemoryView View, MemoryViewModel Model) Host(
        string? detailTitle = null, string? detailStatus = null)
    {
        var vm = new MemoryViewModel();
        vm.Nodes.Add(Row("node_a", "短标题", "draft"));
        vm.Nodes.Add(Row("node_b", new string('长', 40), "active"));
        vm.Nodes.Add(Row("node_c", "第一行\n【表情: 早上好挥手打招呼，笑得很亮】", "draft"));
        vm.HasNodes = true;
        // Inspector 的初始状态在 Show 之前给：显示后再改属性要再泵一次渲染，
        // headless 下那条路径会跟合成器抢线程，测试会随机红。
        if (detailTitle is not null)
        {
            vm.DetailTitle = detailTitle;
            vm.HasDetail = true;
        }
        if (detailStatus is not null) vm.DetailStatus = detailStatus;

        var view = new MemoryView { DataContext = vm };
        var window = new Window { Width = 1360, Height = 860, Content = view };
        window.Show();
        // 只驱动布局、不泵渲染：LayoutManager 挂在 internal 的 ILayoutRoot 上，
        // UpdateLayout 是等价且公开的门；RunJobs 会顺带提交合成器，headless 下
        // 那条路径偶发 InvalidOperationException("different thread owns it")。
        // 两次：第一遍建行容器，第二遍让容器在已知尺寸里再走一次 arrange。
        window.UpdateLayout();
        window.UpdateLayout();
        return (window, view, vm);
    }

    private static List<Grid> RowGrids(MemoryView view)
    {
        var spine = view.FindControl<ListBox>("SpineList");
        Assert.NotNull(spine);
        // 行模板是六列网格；ListBoxItem 自身的模板里没有这个形状。
        var grids = spine!.GetVisualDescendants()
            .OfType<ListBoxItem>()
            .Select(item => item.GetVisualDescendants()
                .OfType<Grid>()
                .FirstOrDefault(grid => grid.ColumnDefinitions.Count == 6))
            .OfType<Grid>()
            .ToList();
        Assert.Equal(3, grids.Count);
        return grids;
    }

    private static TextBlock Cell(Grid grid, int column) =>
        grid.Children.OfType<TextBlock>().First(block => Grid.GetColumn(block) == column);

    [AvaloniaFact]
    public void RowsAreAFixedGridWithOnlyTheTitleColumnElastic()
    {
        var (window, view, _) = Host();
        try
        {
            foreach (var grid in RowGrids(view))
            {
                // 标题列是唯一的弹性列，其余必须是像素宽：Auto 会让每行的
                // host/status 跟着标题长短漂移，正是截图里的参差。
                var elastic = grid.ColumnDefinitions
                    .Select((definition, index) => (definition.Width, index))
                    .Where(cell => cell.Width.IsStar)
                    .ToList();
                Assert.Single(elastic);
                Assert.Equal(3, elastic[0].index);
                for (var i = 0; i < grid.ColumnDefinitions.Count; i++)
                {
                    if (i == 3) continue;
                    Assert.True(
                        grid.ColumnDefinitions[i].Width.IsAbsolute,
                        $"第 {i} 列不是固定像素宽，行内列会随内容漂移");
                }
            }
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void DateColumnMeasuresAsDeclaredAndNeverWraps()
    {
        var (window, view, _) = Host();
        try
        {
            foreach (var grid in RowGrids(view))
            {
                // 60px 会把 `10-31 20:31` 裁成 `10-31 20`（分钟先没）；
                // 84px 是 12px 等宽字体下 78px 实测宽加 6px 余量。
                Assert.True(
                    grid.ColumnDefinitions[0].Width.Value >= DateColumnWidth,
                    $"日期列只有 {grid.ColumnDefinitions[0].Width.Value}px，MM-dd HH:mm 会被裁掉");
                Assert.True(grid.ColumnDefinitions[0].Width.IsAbsolute);
                // 声明值和实测值必须一致：否则别的列会把日期列挤窄。
                Assert.Equal(
                    DateColumnWidth, grid.ColumnDefinitions[0].ActualWidth, 1);
            }

            var date = Cell(RowGrids(view)[0], 0);
            Assert.Equal(Stamp, date.Text);
            Assert.Equal(TextWrapping.NoWrap, date.TextWrapping);
            Assert.True(date.Bounds.Width <= DateColumnWidth + 1);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void HostColumnLandsOnTheSameXWhateverTheTitleLength()
    {
        var (window, view, _) = Host();
        try
        {
            var grids = RowGrids(view);

            // 行必须自己撑满：Fluent 容器默认 Left 时 Grid 会缩到标题的期望
            // 宽度，`*` 列退化成 Auto，两条标题一长一短，host 的 x 就差了。
            foreach (var grid in grids)
            {
                Assert.Equal(HorizontalAlignment.Stretch, grid.HorizontalAlignment);
                Assert.True(grid.Bounds.Width > 600);
            }

            Assert.Equal(grids[0].Bounds.Width, grids[1].Bounds.Width, 1);
            Assert.Equal(grids[0].Bounds.Width, grids[2].Bounds.Width, 1);

            double HostX(Grid grid) =>
                Cell(grid, 4).TranslatePoint(new Point(0, 0), view)!.Value.X;

            Assert.Equal(HostX(grids[0]), HostX(grids[1]), 1);
            Assert.Equal(HostX(grids[0]), HostX(grids[2]), 1);

            // 带显式换行的标题也不许把行撑高：OneLine 在显示层折叠空白，
            // NoWrap 本身不会吃掉 \n。
            Assert.Equal(grids[0].Bounds.Height, grids[2].Bounds.Height, 1);
            Assert.Equal(grids[1].Bounds.Height, grids[2].Bounds.Height, 1);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void StatusColumnSpeaksChineseAndKeepsTheRawEnumInTheTooltip()
    {
        var (window, view, _) = Host();
        try
        {
            var grids = RowGrids(view);
            var draft = Cell(grids[0], 5);
            var active = Cell(grids[1], 5);

            Assert.Equal("草稿", draft.Text);
            Assert.Equal("draft", ToolTip.GetTip(draft));
            Assert.Equal("启用中", active.Text);
            Assert.Equal("active", ToolTip.GetTip(active));
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void InspectorHeadingUsesThePanelTitleTierAndStopsAtTwoLines()
    {
        var (window, view, _) = Host(
            "帮我审查和重构\n【表情: 早上好挥手打招呼，笑得很亮】", "draft");
        try
        {
            var heading = view.FindControl<TextBlock>("DetailHeading");
            Assert.NotNull(heading);

            // 28px 是页面标题档，Inspector 只有 340px：面板级标题是 20/26，
            // 长标题最多两行，第三行起省略。
            Assert.Equal(20d, heading!.FontSize);
            Assert.Equal(26d, heading.LineHeight);
            Assert.Equal(2, heading.MaxLines);
            Assert.Equal(TextTrimming.CharacterEllipsis, heading.TextTrimming);
            Assert.Contains("title", heading.Classes);
            Assert.True(heading.Bounds.Height <= 52 + 1, $"标题高 {heading.Bounds.Height}，超过两行");

            // 同一块 Inspector 里状态也说中文，原始枚举留给 ToolTip。
            var status = view.FindControl<TextBlock>("DetailStatusText");
            Assert.NotNull(status);
            Assert.Equal("草稿", status!.Text);
            Assert.Equal("draft", ToolTip.GetTip(status));
        }
        finally
        {
            window.Close();
        }
    }
}
