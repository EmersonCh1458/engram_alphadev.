using System.Text.Json;
using Avalonia.Controls;
using Avalonia.Headless.XUnit;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// Hosts page contract: these payloads came from a real `serve` against the real
/// home (7 hosts, dsh installed with 3 managed files, doctor 5 checks) and are
/// deserialized with the app's own wire options.
/// </summary>
public class HostsPageTests
{
    private static readonly string HostsJson = """
{"home":"C:\\Users\\user\\.engram","hosts":[{"host":"dsh","label":"DeepSeek Harness","detected":true,"cli":false,"evidence":[{"kind":"dir","label":"DSH_HOME","value":"C:\\Users\\user\\.dsh","present":true},{"kind":"file","label":"web profile patch","value":"C:\\Users\\user\\.dsh\\profiles\\web\\cordis.patch.yml","present":true},{"kind":"cli","label":"dsh","value":"dsh","present":false}],"maturity":"verified","md":{"path":"C:\\Users\\user\\.dsh\\AGENTS.md","format":"md","scope":"global","writable":true},"mcp":{"path":"C:\\Users\\user\\.dsh\\profiles\\web\\cordis.patch.yml","format":"yaml","key":"- insert:","scope":"profile","writable":true},"hook":true,"note":"MCP 行 + hook 行写进 profile 的受管块；HMR 会热载，无需重启。","docs":"docs/hosts/dsh.md","installed":true,"installed_at":"2026-10-21T09:28:19","managed":[{"kind":"markdown","path":"C:\\Users\\user\\.dsh\\AGENTS.md","rows":null},{"kind":"hook-link","path":"C:\\Users\\user\\.dsh\\profiles\\web\\engram-hook","rows":null},{"kind":"profile","path":"C:\\Users\\user\\.dsh\\profiles\\web\\cordis.patch.yml","rows":["mcp-engram","engram-hook"]}],"command":"engram install --host dsh"},{"host":"claude-code","label":"Claude Code","detected":true,"cli":false,"evidence":[{"kind":"dir","label":".claude","value":"C:\\Users\\user\\.claude","present":true},{"kind":"file","label":"settings.json","value":"C:\\Users\\user\\.claude\\settings.json","present":true},{"kind":"cli","label":"claude","value":"claude","present":false}],"maturity":"config-only","md":{"path":"C:\\Users\\user\\.claude\\CLAUDE.md","format":"md","scope":"global","writable":true},"mcp":{"path":"C:\\Users\\user\\.claude.json","format":"json","key":"mcpServers","scope":"user","writable":false},"hook":false,"note":"user 级 MCP 在 ~/.claude.json；装好 claude CLI 后由 CLI 写入，不盲改状态文件。","docs":"docs/hosts/claude-code.md","installed":false,"installed_at":null,"managed":[],"command":"engram install --host claude-code"},{"host":"codex","label":"Codex","detected":true,"cli":false,"evidence":[{"kind":"dir","label":".codex","value":"C:\\Users\\user\\.codex","present":true},{"kind":"file","label":"config.toml","value":"C:\\Users\\user\\.codex\\config.toml","present":true},{"kind":"cli","label":"codex","value":"codex","present":false}],"maturity":"config-only","md":{"path":"C:\\Users\\user\\.codex\\AGENTS.md","format":"md","scope":"global","writable":true},"mcp":{"path":"C:\\Users\\user\\.codex\\config.toml","format":"guide","key":"mcp_servers","scope":"user","writable":false},"hook":false,"note":"Python 3.10 没有 tomllib，v1 只给 [mcp_servers.engram] 片段，不冒险写 TOML。","docs":"docs/hosts/codex.md","installed":false,"installed_at":null,"managed":[],"command":"engram install --host codex"},{"host":"mimo","label":"MiMo Code","detected":true,"cli":false,"evidence":[{"kind":"dir","label":"mimocode 配置","value":"C:\\Users\\user\\.config\\mimocode","present":true},{"kind":"file","label":"mimocode.jsonc","value":"C:\\Users\\user\\.config\\mimocode\\mimocode.jsonc","present":true},{"kind":"cli","label":"mimo","value":"mimo","present":false}],"maturity":"config-only","md":{"path":"C:\\Users\\user\\.config\\mimocode\\AGENTS.md","format":"md","scope":"global","writable":true},"mcp":{"path":"C:\\Users\\user\\.config\\mimocode\\mimocode.jsonc","format":"jsonc","key":"mcp","scope":"user","writable":true},"hook":false,"note":"mcp.engram = {type:'local', command:[...], enabled:true}；写前做 JSON round-trip 校验。","docs":"docs/hosts/mimo.md","installed":true,"installed_at":"2026-10-21T09:29:16","managed":[{"kind":"markdown","path":"C:\\Users\\user\\.config\\mimocode\\AGENTS.md","rows":null},{"kind":"mcp-json","path":"C:\\Users\\user\\.config\\mimocode\\mimocode.jsonc","rows":null}],"command":"engram install --host mimo"},{"host":"cursor","label":"Cursor","detected":true,"cli":false,"evidence":[{"kind":"dir","label":".cursor","value":"C:\\Users\\user\\.cursor","present":true},{"kind":"cli","label":"cursor","value":"cursor","present":false}],"maturity":"config-only","md":{"path":".cursor/rules/engram.mdc","format":"mdc","scope":"project","writable":true},"mcp":{"path":".cursor/mcp.json","format":"json","key":"mcpServers","scope":"project","writable":true},"hook":false,"note":"规则与 MCP 都是项目级；需要 --project 指定仓库。全局规则没有稳定的 md 文件。","docs":"docs/hosts/cursor.md","installed":false,"installed_at":null,"managed":[],"command":"engram install --host cursor"},{"host":"gemini-cli","label":"Gemini CLI","detected":false,"cli":false,"evidence":[{"kind":"dir","label":".gemini","value":"C:\\Users\\user\\.gemini","present":false},{"kind":"cli","label":"gemini","value":"gemini","present":false}],"maturity":"experimental","md":{"path":"C:\\Users\\user\\.gemini\\GEMINI.md","format":"md","scope":"global","writable":true},"mcp":{"path":"C:\\Users\\user\\.gemini\\settings.json","format":"json","key":"mcpServers","scope":"user","writable":false},"hook":false,"note":"本机未安装；只给引导片段，写入需要 --accept-experimental。","docs":"docs/hosts/gemini-cli.md","installed":false,"installed_at":null,"managed":[],"command":"engram install --host gemini-cli"},{"host":"hermes","label":"Hermes","detected":false,"cli":false,"evidence":[{"kind":"dir","label":".hermes","value":"C:\\Users\\user\\.hermes","present":false},{"kind":"cli","label":"hermes","value":"hermes","present":false}],"maturity":"unsupported","md":null,"mcp":null,"hook":false,"note":"SOUL.md 是人格通道，本轮不写；需要时用 publish --target 显式指定。","docs":"docs/hosts/hermes.md","installed":false,"installed_at":null,"managed":[],"command":"engram install --host hermes"}],"state_error":null}
""";

    private static readonly string DoctorJson = """
{"host":"dsh","checks":[{"id":"host","status":"ok","detail":"检测到 DeepSeek Harness（CLI 不在）"},{"id":"state","status":"ok","detail":"3 个受管文件"},{"id":"md","status":"ok","detail":"协议块完好：C:\\Users\\user\\.dsh\\AGENTS.md"},{"id":"mcp","status":"ok","detail":"MCP 条目存在：cordis.patch.yml"},{"id":"hook","status":"ok","detail":"hook 挂载：C:\\Users\\user\\.dsh\\profiles\\web\\engram-hook → C:\\test\\engram\\adapters\\dsh"},{"id":"inject","status":"warn","detail":"会话注入未生效：settings.json 里没有 engram 的上下文行"}]}
""";

    private static HostsDto Hosts() =>
        JsonSerializer.Deserialize<HostsDto>(HostsJson, CoreClient.WireOptions)!;

    [Fact]
    public void RealMatrixFillsEveryHostAndSelectsAnInstalledOne()
    {
        var vm = new HostsViewModel();
        vm.Apply(Hosts());

        Assert.Equal(7, vm.Rows.Count);
        Assert.True(vm.HasSelection);
        // Default selection prefers a detected+installed host: dsh on this machine.
        Assert.Equal("dsh", vm.Selected!.Host);
        Assert.Equal("已验证", vm.Selected.MaturityText);
        Assert.True(vm.Selected.Installed);
        Assert.True(vm.HasManagedFiles);
        Assert.Equal(3, vm.ManagedFiles.Count);
        Assert.Contains(vm.ManagedFiles, file => file.Path.EndsWith("AGENTS.md"));
        Assert.Contains(vm.Evidence, item => item.Label == "DSH_HOME" && item.StateText == "存在");
        Assert.Equal("engram install --host dsh", vm.InstallCommand);
        Assert.Equal("engram uninstall --host dsh", vm.UninstallCommand);
    }

    [Fact]
    public void SelectingAnUninstalledHostShowsTheCommandAndNoManagedFiles()
    {
        var vm = new HostsViewModel();
        vm.Apply(Hosts());

        var hermes = vm.Rows.First(row => row.Host == "hermes");
        vm.Selected = hermes;

        Assert.False(vm.HasManagedFiles);
        Assert.Empty(vm.ManagedFiles);
        Assert.Equal("engram install --host hermes", vm.InstallCommand);
        Assert.False(hermes.Installed);
    }

    [Fact]
    public void RealDoctorPayloadBecomesAChecklist()
    {
        var doctor = JsonSerializer.Deserialize<DoctorDto>(DoctorJson, CoreClient.WireOptions)!;
        var vm = new HostsViewModel();
        vm.ApplyDoctor(doctor);

        Assert.True(vm.HasChecks);
        Assert.Equal(6, vm.Checks.Count);
        Assert.Contains(vm.Checks, check => check.Id == "hook" && check.Status == "ok");
        // The verified payload now carries a warn (session injection is not in
        // place), so the summary has to count it instead of claiming all clear.
        Assert.Contains(vm.Checks, check => check.Id == "inject" && check.Status == "warn");
        Assert.Contains("警告 1", vm.DoctorSummary);
        Assert.DoesNotContain("全部通过", vm.DoctorSummary);
    }

    [Fact]
    public void AnAllOkDoctorPayloadStillReadsAsClean()
    {
        var vm = new HostsViewModel();
        vm.ApplyDoctor(new DoctorDto("dsh", [
            new DoctorCheckDto("host", "ok", "检测到 DeepSeek Harness"),
            new DoctorCheckDto("state", "ok", "3 个受管文件"),
        ]));

        Assert.Equal(2, vm.Checks.Count);
        Assert.StartsWith("全部通过", vm.DoctorSummary);
    }

    [Fact]
    public void DoctorSummaryCountsWarningsAndFailures()
    {
        var vm = new HostsViewModel();
        vm.ApplyDoctor(new DoctorDto("dsh", [
            new DoctorCheckDto("md", "ok", "协议块完好"),
            new DoctorCheckDto("mcp", "warn", "条目缺失"),
            new DoctorCheckDto("hook", "fail", "没有挂载"),
        ]));

        Assert.Contains("失败 1", vm.DoctorSummary);
        Assert.Contains("警告 1", vm.DoctorSummary);
    }

    [AvaloniaFact]
    public void HostsPageRendersAndListsTheMatrix()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        window.Show();
        window.Activate();
        Dispatcher.UIThread.RunJobs();

        vm.NavigateAsync("hosts").GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
        Dispatcher.UIThread.RunJobs();

        var view = window.GetVisualDescendants().OfType<HostsView>().FirstOrDefault();
        Assert.NotNull(view);
        var list = view.FindControl<ListBox>("HostList");
        Assert.NotNull(list);
        Assert.True(list.Focusable);

        window.Close();
    }
}
