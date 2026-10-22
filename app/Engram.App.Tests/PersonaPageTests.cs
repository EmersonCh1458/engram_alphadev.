using System.Text.Json;
using Avalonia.Controls;
using Avalonia.Headless.XUnit;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Models;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

public class PersonaPageTests
{
    private static JsonElement Body() => JsonDocument.Parse("""
        {"identity":{"name":"灵枢","role":"审稿人"},
         "voice":{"tone":"direct","language":"zh","verbosity":"concise"},
         "working_style":{"autonomy":"confirm","verification":"verify","plan_first":true},
         "values":["先给证据"],
         "boundaries":["不碰用户仓库以外的文件"]}
        """).RootElement.Clone();

    private static PersonaListDto Listing(string? status, string? rendered = null, string? error = null) =>
        new(
            status is null ? [] : [new PersonaRowDto(
                "persona_1", "dsh", status, "work", Body(),
                [new PersonaVersionDto(1, "abcdef123456", "create-draft", "2026-10-21T10:00:00Z")],
                rendered, "work", 1, null, error)],
            [],
            ["work", "roleplay"],
            ["dsh", "codex", "mimo"]);

    [Fact]
    public void DraftNeverShowsRenderedTextAndOffersActivate()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing("draft", rendered: null, error: "宿主 dsh 的 persona 还是 draft，没有生效"));

        Assert.True(vm.HasPersona);
        Assert.True(vm.IsDraft);
        Assert.False(vm.IsLive);
        Assert.True(vm.CanActivate);
        Assert.Equal("", vm.RenderedText);          // the invariant, not the wording
        Assert.Equal("灵枢", vm.Name);
        Assert.Equal("审稿人", vm.Role);
        Assert.Equal("v1", vm.VersionText);
        Assert.True(vm.HasStateNote);
        Assert.Contains("draft", vm.StateNote);
        Assert.Contains("mimo", vm.Hosts);          // server host list, not a hardcoded 3
    }

    [Fact]
    public void ActiveRowRendersAndBlocksActivate()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing("active", rendered: "[engram persona · dsh · work · v1]\nidentity: name=灵枢"));

        Assert.True(vm.IsLive);
        Assert.False(vm.CanActivate);
        Assert.StartsWith("[engram persona", vm.RenderedText);
        Assert.True(vm.HasVersions);
        Assert.Contains(vm.Versions, row => row.Reason == "创建草稿");
    }

    [Fact]
    public void RetiredRowOffersRestoreAndRendersNothing()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing("deprecated", rendered: null, error: "状态是 deprecated，没有生效"));

        Assert.True(vm.IsRetired);
        Assert.True(vm.CanRestore);
        Assert.False(vm.CanRetire);
        Assert.False(vm.CanActivate);
        Assert.Equal("", vm.RenderedText);
    }

    [Fact]
    public void EmptyLibraryStartsFromCreate()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing(null));

        Assert.False(vm.HasPersona);
        Assert.True(vm.NeedsCreate);
        Assert.False(vm.CanActivate);
        Assert.Equal("—", vm.VersionText);
        Assert.Equal("dsh", vm.SelectedHost);       // a host is preselected for create
    }

    [Fact]
    public void BuildBodyCarriesTheThinFieldsAndTrimsLines()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing("draft"));
        vm.Name = "  灵枢 ";
        vm.ValuesText = "先给证据\n\n  第二行  \n";
        vm.BoundariesText = "不碰用户仓库以外的文件";

        var body = vm.BuildBody();
        var identity = Assert.IsType<Dictionary<string, object?>>(body["identity"]);
        Assert.Equal("灵枢", identity["name"]);
        Assert.Equal(["先给证据", "第二行"], Assert.IsType<List<string>>(body["values"]));
        Assert.Single(Assert.IsType<List<string>>(body["boundaries"]));
        var style = Assert.IsType<Dictionary<string, object?>>(body["working_style"]);
        Assert.Equal(true, style["plan_first"]);
    }

    [Fact]
    public void BuildDiffKeepsOnlyTheChangedHunk()
    {
        // Common prefix/suffix are trimmed on purpose: the pane shows what would
        // change, not the whole managed block again.
        var rows = PersonaViewModel.BuildDiff("a\nb\nc\nd", "a\nb\nC\nd");

        var row = Assert.Single(rows);
        Assert.True(row.LeftChanged);
        Assert.True(row.RightChanged);
        Assert.Equal("c", row.Left);
        Assert.Equal("C", row.Right);
    }

    [Fact]
    public void BuildDiffPairsAddedAndRemovedLines()
    {
        var rows = PersonaViewModel.BuildDiff("keep\nold", "keep\nnew\nextra");

        Assert.Equal(2, rows.Count);
        // A replaced line is marked on both sides; a pure addition only on the right.
        Assert.True(rows[0].LeftChanged);
        Assert.True(rows[0].RightChanged);
        Assert.Equal("old", rows[0].Left);
        Assert.Equal("new", rows[0].Right);
        Assert.False(rows[1].LeftChanged);
        Assert.True(rows[1].RightChanged);
        Assert.Equal("extra", rows[1].Right);
    }

    [Fact]
    public void PublishPlanDistinguishesCleanFromChanged()
    {
        var vm = new PersonaViewModel();
        vm.Apply(Listing("active", rendered: "x"));
        vm.ApplyPublishPlan(new PublishPlanEnvelope(
            new PublishPlanDto("C:/Users/x/.dsh/AGENTS.md", true, 2, "work", "lf", "abcdef0123456789"),
            "before\nblock", "after\nblock"));

        Assert.True(vm.HasPublishPlan);
        Assert.True(vm.PublishChanged);
        Assert.Contains("会写盘", vm.PublishMeta);
        Assert.True(vm.HasDiff);

        vm.ApplyPublishPlan(new PublishPlanEnvelope(
            new PublishPlanDto("C:/Users/x/.dsh/AGENTS.md", false, 2, "work", "lf", "abcdef0123456789"),
            "same", "same"));
        Assert.False(vm.PublishChanged);
        Assert.Contains("已是最新", vm.PublishMeta);
    }

    [AvaloniaFact]
    public void PersonaPageRendersAndTakesFocus()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        vm.NavigateAsync("persona").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();

        var view = window.GetVisualDescendants().OfType<PersonaView>().FirstOrDefault();
        Assert.NotNull(view);
        Assert.NotNull(view.FindControl<TextBox>("NameBox"));
        Assert.NotNull(view.FindControl<ComboBox>("HostBox"));

        window.Close();
    }
}
