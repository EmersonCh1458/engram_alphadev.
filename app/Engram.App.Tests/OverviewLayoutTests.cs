using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless.XUnit;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// 总览页的排版契约。三个缺陷都被截图抓到过一次，所以这里用 headless 可视树
/// 断言钉住结构，而不是只比较 XAML 文本：列宽是内容推导出来的还是写死的，
/// 只有布局跑完才看得出。
/// </summary>
public class OverviewLayoutTests
{
    // 日期最宽的情形：MM-dd HH:mm；行数据里放两条标题长度差很大的样本，
    // 用来区分「固定列」和「按内容撑开的列」。
    private const string Stamp = "10-21 11:38";

    private static RecentRow Recent(string id, string title) => new(
        id, "经验", Brushes.Transparent, "current", Brushes.Transparent,
        title, "claude-code", Stamp);

    private static (Window Window, OverviewView View) Host()
    {
        var vm = new OverviewViewModel { HasComposition = true };
        vm.Recent.Add(Recent("node_a", "短标题"));
        vm.Recent.Add(Recent("node_b", new string('长', 40)));
        vm.TypeRows.Add(new CompositionRow("经验", "4", 140, Brushes.Transparent));
        vm.TypeRows.Add(new CompositionRow("教训", "1", 35, Brushes.Transparent));
        vm.StatusRows.Add(new CompositionRow("current", "9", 140, Brushes.Transparent));
        vm.StatusRows.Add(new CompositionRow("draft", "2", 31, Brushes.Transparent));

        var view = new OverviewView { DataContext = vm };
        var window = new Window { Width = 1360, Height = 860, Content = view };
        window.Show();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();
        return (window, view);
    }

    private static List<Grid> RecentRowGrids(OverviewView view)
    {
        var list = view.FindControl<ItemsControl>("RecentList");
        Assert.NotNull(list);
        var rows = list!.GetVisualDescendants().OfType<Button>()
            .Where(button => button.Classes.Contains("row"))
            .ToList();
        Assert.Equal(2, rows.Count);
        return rows
            .Select(row => row.GetVisualDescendants().OfType<Grid>().First())
            .ToList();
    }

    [AvaloniaFact]
    public void RecentRowsAreAFixedGridWithOnlyTheTitleColumnElastic()
    {
        var (window, view) = Host();
        try
        {
            var grids = RecentRowGrids(view);
            foreach (var grid in grids)
            {
                Assert.Equal(6, grid.ColumnDefinitions.Count);

                // 标题列是唯一的弹性列，其它列必须是像素宽：Auto 会让每行
                // 的 host/status 跟着内容漂移，正是截图里的参差。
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
    public void DateColumnFitsAFullMmDdHhMmStampWithoutWrapping()
    {
        var (window, view) = Host();
        try
        {
            var grids = RecentRowGrids(view);
            foreach (var grid in grids)
            {
                // 84px 是 `MM-dd HH:mm` 在 12px 等宽字体下 78px 实测宽度加 6px 余量；
                // 之前的 64px 会把分钟裁成「11:」。
                Assert.True(
                    grid.ColumnDefinitions[0].Width.Value >= 84,
                    $"日期列只有 {grid.ColumnDefinitions[0].Width.Value}px，MM-dd HH:mm 会被裁掉");
                Assert.True(grid.ColumnDefinitions[0].Width.IsAbsolute,
                    "日期列必须是固定像素宽，否则会被标题列挤窄");
            }

            var date = grids[0].Children.OfType<TextBlock>()
                .First(block => block.Text == Stamp);
            Assert.Equal(TextWrapping.NoWrap, date.TextWrapping);
            Assert.Equal(0, Grid.GetColumn(date));

            // 文本确实落在 84px 里（Bounds 会被列宽约束，所以查它是否撑满列）。
            var host = grids[0].Children.OfType<TextBlock>()
                .First(block => Grid.GetColumn(block) == 4);
            Assert.True(host.Bounds.Width > 0);
            Assert.Equal(84, grids[0].ColumnDefinitions[0].ActualWidth, 1);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void HostColumnLandsOnTheSameXRegardlessOfTitleLength()
    {
        var (window, view) = Host();
        try
        {
            var grids = RecentRowGrids(view);

            // 整行与内容区同宽：Grid 没被 Stretch 时会缩到标题的期望宽度，
            // 两条标题一长一短，host 的 x 就会差出一大截。
            Assert.Equal(
                grids[0].Bounds.Width, grids[1].Bounds.Width, 1);
            Assert.True(grids[0].Bounds.Width > 600);

            double HostX(Grid grid)
            {
                var host = grid.Children.OfType<TextBlock>()
                    .First(block => Grid.GetColumn(block) == 4);
                return host.TranslatePoint(new Point(0, 0), view)!.Value.X;
            }

            Assert.Equal(HostX(grids[0]), HostX(grids[1]), 1);
        }
        finally
        {
            window.Close();
        }
    }

    [AvaloniaFact]
    public void LibraryCountsCarryATypeGroupAndAStatusGroup()
    {
        var (window, view) = Host();
        try
        {
            var typeTitle = view.FindControl<TextBlock>("TypeGroupTitle");
            var statusTitle = view.FindControl<TextBlock>("StatusGroupTitle");
            var typeList = view.FindControl<ItemsControl>("TypeCountList");
            var statusList = view.FindControl<ItemsControl>("StatusCountList");

            Assert.NotNull(typeTitle);
            Assert.NotNull(statusTitle);
            Assert.NotNull(typeList);
            Assert.NotNull(statusList);

            // 两个组标题是截图里缺的东西：没有它们，4/4/2/1 和 9/2 读不出归属。
            Assert.Equal("按类型", typeTitle!.Text);
            Assert.Equal("按状态", statusTitle!.Text);
            Assert.True(typeTitle.IsVisible);
            Assert.True(statusTitle.IsVisible);
            Assert.Equal(2, typeList!.ItemCount);
            Assert.Equal(2, statusList!.ItemCount);

            // 组标题必须排在自己的计数列表之前，同一容器内紧邻。
            var typeGroup = Assert.IsType<StackPanel>(typeTitle.Parent);
            Assert.Equal(2, typeGroup.Children.Count);
            Assert.True(
                typeGroup.Children.IndexOf(typeTitle) < typeGroup.Children.IndexOf(typeList));
            var statusGroup = Assert.IsType<StackPanel>(statusTitle.Parent);
            Assert.True(
                statusGroup.Children.IndexOf(statusTitle) < statusGroup.Children.IndexOf(statusList));

            // 组标题本身要有高度，否则等于没渲染出来。
            Assert.True(typeTitle.Bounds.Height > 0);
            Assert.True(statusTitle.Bounds.Height > 0);
        }
        finally
        {
            window.Close();
        }
    }
}
