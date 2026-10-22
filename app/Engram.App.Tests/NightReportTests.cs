using System.Text.Json;
using Engram.App.Models;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

public sealed class NightReportTests
{
    [Fact]
    public void BuildSurfacesContradictionSidesWithoutClaimingAnEdge()
    {
        using var payload = JsonDocument.Parse(
            """
            {
              "sides": [
                { "claim": "必须重启宿主后生效" },
                { "claim": "支持热加载，无需重启" }
              ]
            }
            """);
        var run = new SleepRunDto(
            "sleep_test",
            "done",
            "2026-10-21T06:00:00Z",
            "2026-10-21T06:20:00Z",
            40);
        var proposal = new ProposalDto(
            "prop_test",
            "contradiction",
            "accepted",
            "DSH 插件配置",
            run.Id,
            0.8,
            "2026-10-21T06:10:00Z",
            null,
            null,
            payload.RootElement.Clone(),
            null);

        var otherRun = proposal with { Id = "prop_other", RunId = "sleep_other" };
        var report = NightReportBuilder.Build(run, [proposal, otherRun]);

        Assert.True(report.HasRun);
        Assert.Equal("1 条矛盾", report.ConnectedText);
        Assert.Contains("必须重启宿主后生效", report.ConnectedDetail);
        Assert.Contains("支持热加载，无需重启", report.ConnectedDetail);
        Assert.Contains("0 edges written", report.EdgesText);
        Assert.True(report.HasOpen);
    }

    [Fact]
    public void BuildWithoutARunIsExplicitlyEmpty()
    {
        var report = NightReportBuilder.Build(null, []);

        Assert.False(report.HasRun);
        Assert.Equal("还没有睡眠", report.Title);
        Assert.Contains("没有矛盾", report.ConnectedText);
        Assert.False(report.HasOpen);
    }
}
