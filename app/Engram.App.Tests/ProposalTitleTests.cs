using System.Text.Json;
using Engram.App.Models;
using Xunit;

namespace Engram.App.Tests;

// 提案标题的兜底规则：payload 里的句子 > subject 原文 > 「未命名提案」。
// subject 里装的常常是节点主键（sleep_perception_541f2aeeaa4e74b2e），
// 直接显示等于让用户读主键，所以 id 形状的值要让位。
public class ProposalTitleTests
{
    private static JsonElement Payload(string observation) =>
        JsonDocument.Parse($$"""{"observation":"{{observation}}"}""").RootElement;

    [Fact]
    public void PayloadObservationWinsOverSubject()
    {
        var title = Display.ProposalTitle(Payload("两个插件都改了保存路径"), "sleep_perception_abc123def456", "prop_1");

        Assert.Equal("两个插件都改了保存路径", title);
    }

    [Fact]
    public void PlainSubjectIsKeptVerbatim()
    {
        var title = Display.ProposalTitle(null, "DSH 插件配置 · 生效方式", "prop_1");

        Assert.Equal("DSH 插件配置 · 生效方式", title);
    }

    [Fact]
    public void IdShapedSubjectBecomesUntitled()
    {
        // 真实数据里的形状：小写、下划线、长十六进制尾巴。
        var title = Display.ProposalTitle(null, "sleep_perception_541f2aeeaa4e74b2e", "prop_584c86b1");

        Assert.Equal("未命名提案", title);
    }

    [Fact]
    public void UnderscoredHumanLabelIsNotMistakenForAnId()
    {
        // 太短的、或者含有大写/空格的，都是人写的标签，不许被吞掉。
        Assert.Equal("task_a", Display.ProposalTitle(null, "task_a", "prop_1"));
        Assert.Equal("DSH_插件配置", Display.ProposalTitle(null, "DSH_插件配置", "prop_1"));
    }
}
