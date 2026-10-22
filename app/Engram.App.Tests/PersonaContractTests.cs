using System.Text.Json;
using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Shape-level contract with the Python core: these payloads were captured from a
/// real `engram serve` (create draft -> edit -> activate -> publish plan) and are
/// deserialized with the app's own wire options. If the server renames a field,
/// this fails here instead of showing a blank page.
/// </summary>
public class PersonaContractTests
{
    private static readonly string DraftJson = """
{"personas":[{"id":"persona_ce2d4096f30a4637","host":"dsh","status":"draft","mode":"work","body":{"boundaries":["不碰用户仓库以外的文件"],"identity":{"name":"灵枢","role":"审稿人"},"values":["先给证据"],"voice":{"language":"zh","tone":"direct","verbosity":"concise"},"working_style":{"autonomy":"confirm","plan_first":true,"verification":"verify"}},"versions":[{"version":1,"hash":"b7c5541764c2a848","reason":"create-draft","created_at":"2026-10-21T16:16:43Z"},{"version":2,"hash":"f99f613d55f64c17","reason":"console","created_at":"2026-10-21T16:16:43Z"}],"error":"宿主 dsh 的 persona persona_ce2d4096f30a4637 状态是 draft，没有生效：在控制台「人格」页确认后启用，或 engram persona activate --host dsh"}],"overlays":[],"modes":["work","roleplay"],"hosts":["claude-code","codex","cursor","gemini-cli","mimo","hermes","dsh"]}
""";

    private static readonly string ActiveJson = """
{"personas":[{"id":"persona_ce2d4096f30a4637","host":"dsh","status":"active","mode":"work","body":{"boundaries":["不碰用户仓库以外的文件"],"identity":{"name":"灵枢","role":"审稿人"},"values":["先给证据"],"voice":{"language":"zh","tone":"direct","verbosity":"concise"},"working_style":{"autonomy":"confirm","plan_first":true,"verification":"verify"}},"versions":[{"version":1,"hash":"b7c5541764c2a848","reason":"create-draft","created_at":"2026-10-21T16:16:43Z"},{"version":2,"hash":"f99f613d55f64c17","reason":"console","created_at":"2026-10-21T16:16:43Z"},{"version":3,"hash":"a816a115e2a4bd3a","reason":"activate","created_at":"2026-10-21T16:16:43Z"}],"rendered":"[engram persona · dsh · work · v3 · a816a115e2a4bd3a]\nidentity: name=灵枢 role=审稿人\nvoice: tone=direct language=zh verbosity=concise\nworking_style: autonomy=confirm verification=verify plan_first=true\nvalues:\n- 先给证据\nboundaries:\n- 不碰用户仓库以外的文件\n","effective_mode":"work","version":3,"overlay":null}],"overlays":[],"modes":["work","roleplay"],"hosts":["claude-code","codex","cursor","gemini-cli","mimo","hermes","dsh"]}
""";

    private static readonly string PlanJson = """
{"plan":{"target":"C:\\Users\\user\\AppData\\Local\\Temp\\engram-dto-Z6UpuS\\AGENTS.md","before_hash":"4a6a21a9598bc7d6","changed":true,"created":false,"block_hash":"8d45cf4c1ecccf9c","mode":"work","version":3,"newline":"lf"},"before":"# host file\n","after":"# host file\n<!-- BEGIN ENGRAM PERSONA: dsh -->\n[engram persona · dsh · work · v3 · a816a115e2a4bd3a]\nidentity: name=灵枢 role=审稿人\nvoice: tone=direct language=zh verbosity=concise\nworking_style: autonomy=confirm verification=verify plan_first=true\nvalues:\n- 先给证据\nboundaries:\n- 不碰用户仓库以外的文件\n<!-- END ENGRAM PERSONA: dsh -->\n","truncated":false}
""";

    [Fact]
    public void RealDraftPayloadFillsTheFormAndStaysUnrendered()
    {
        var data = JsonSerializer.Deserialize<PersonaListDto>(DraftJson, CoreClient.WireOptions);
        Assert.NotNull(data);

        var vm = new PersonaViewModel();
        vm.Apply(data!);

        Assert.True(vm.HasPersona);
        Assert.True(vm.IsDraft);
        Assert.False(vm.IsLive);
        Assert.Equal("", vm.RenderedText);
        Assert.Equal("灵枢", vm.Name);
        Assert.Equal("审稿人", vm.Role);
        Assert.Equal("先给证据", vm.ValuesText);
        Assert.Equal("不碰用户仓库以外的文件", vm.BoundariesText);
        Assert.True(vm.PlanFirst);
        Assert.Equal("v2", vm.VersionText);
        Assert.Equal(7, vm.Hosts.Count);            // every host is reachable
        Assert.Contains("draft", vm.StateNote);
    }

    [Fact]
    public void RealActivePayloadRendersForTheHost()
    {
        var data = JsonSerializer.Deserialize<PersonaListDto>(ActiveJson, CoreClient.WireOptions);
        Assert.NotNull(data);

        var vm = new PersonaViewModel();
        vm.Apply(data!);

        Assert.True(vm.IsLive);
        Assert.False(vm.CanActivate);
        Assert.StartsWith("[engram persona", vm.RenderedText);
        Assert.Contains("审稿人", vm.RenderedText);
        Assert.Equal("v3", vm.VersionText);
    }

    [Fact]
    public void RealPublishPlanDrivesTheDiffPane()
    {
        var envelope = JsonSerializer.Deserialize<PublishPlanEnvelope>(PlanJson, CoreClient.WireOptions);
        Assert.NotNull(envelope);
        Assert.True(envelope!.Plan.Changed);

        var vm = new PersonaViewModel();
        vm.ApplyPublishPlan(envelope);

        Assert.True(vm.HasPublishPlan);
        Assert.True(vm.PublishChanged);
        Assert.Contains("AGENTS.md", vm.PublishMeta);
        Assert.Contains("会写盘", vm.PublishMeta);
        Assert.True(vm.HasDiff);
        // The managed block is added, so at least one line only exists on the right.
        Assert.Contains(vm.DiffRows, row => row.RightChanged && row.Right.Contains("ENGRAM PERSONA"));
    }
}
