using System.Text.Json;
using Engram.App.Models;

namespace Engram.App.ViewModels;

/// <summary>
/// A run-level summary of what the last sleep pass actually produced.
/// It answers three questions without pretending a proposal is a stored edge:
/// what it connected, what it noticed, and what is still unresolved.
/// </summary>
public sealed record NightReportVm(
    bool HasRun,
    string Title,
    string Meta,
    string ConnectedText,
    string ConnectedDetail,
    string NoticedText,
    string NoticedDetail,
    string OpenText,
    string OpenDetail,
    string EdgesText,
    bool HasOpen);

public static class NightReportBuilder
{
    public static NightReportVm Build(
        SleepRunDto? run,
        IEnumerable<ProposalDto>? proposals)
    {
        var list = proposals?.ToList() ?? [];
        // The report is about the last run, not every proposal in the library.
        // Include unscoped rows so older stores still produce a usable summary.
        if (run is null)
        {
            list = [];
        }
        else
        {
            list = list
                .Where(p => p.RunId is null || p.RunId == run.Id)
                .ToList();
        }
        var contradictions = list
            .Where(p => p.Kind is "contradiction" or "duplicate_claim")
            .ToList();
        var perceptions = list
            .Where(p => p.Kind == "perception")
            .ToList();

        var first = contradictions.FirstOrDefault();
        var sides = Sides(first?.Payload);
        var connectedText = contradictions.Count == 0
            ? "没有矛盾"
            : $"{contradictions.Count} 条矛盾";
        var connectedDetail = sides.Count > 0
            ? string.Join("\n", sides)
            : first?.Subject ?? "这条运行没有产生矛盾提案";

        var noticedText = perceptions.Count == 0
            ? "没有新感知"
            : $"{perceptions.Count} 条感知";
        var noticedDetail = perceptions.Count == 0
            ? "这条运行没有产生 perception 假设"
            : perceptions
                .Select(Observation)
                .FirstOrDefault(text => !string.IsNullOrWhiteSpace(text))
              ?? "perception 提案";

        var openText = contradictions.Count == 0
            ? "没有未解决项"
            : $"{contradictions.Count} 个矛盾未解决";
        var openDetail = contradictions.Count == 0
            ? "裁决不等于合并；它只记录一次决定。"
            : "裁决只记录决定，不合并断言。";

        var title = run is null ? "还没有睡眠" : "昨夜";
        var meta = run is null
            ? "在终端运行一次：python -m engram sleep run --budget 200"
            : $"{run.Status} · {Display.RelativeTime(run.FinishedAt ?? run.StartedAt)}"
              + $" · budget {run.Budget}";

        return new NightReportVm(
            run is not null,
            title,
            meta,
            connectedText,
            connectedDetail,
            noticedText,
            noticedDetail,
            openText,
            openDetail,
            "0 edges written · 裁决只记录决定，不写语义边",
            contradictions.Count > 0);
    }

    private static List<string> Sides(JsonElement? payload)
    {
        var result = new List<string>();
        if (payload is not { ValueKind: JsonValueKind.Object } root) return result;
        if (!root.TryGetProperty("sides", out var sides) || sides.ValueKind != JsonValueKind.Array)
        {
            return result;
        }

        foreach (var side in sides.EnumerateArray())
        {
            if (side.ValueKind != JsonValueKind.Object) continue;
            if (side.TryGetProperty("claim", out var claim) && claim.ValueKind == JsonValueKind.String)
            {
                var text = claim.GetString();
                if (!string.IsNullOrWhiteSpace(text)) result.Add(Short(text, 28));
            }
            else if (side.TryGetProperty("object", out var obj) && obj.ValueKind == JsonValueKind.String)
            {
                var text = obj.GetString();
                if (!string.IsNullOrWhiteSpace(text)) result.Add(Short(text, 28));
            }
        }
        return result;
    }

    private static string Observation(ProposalDto proposal)
    {
        if (proposal.Payload is { ValueKind: JsonValueKind.Object } root)
        {
            if (root.TryGetProperty("observation", out var obs) && obs.ValueKind == JsonValueKind.String)
            {
                var text = obs.GetString();
                if (!string.IsNullOrWhiteSpace(text)) return Short(text, 42);
            }
            if (root.TryGetProperty("mode", out var mode) && mode.ValueKind == JsonValueKind.String)
            {
                var text = mode.GetString();
                if (!string.IsNullOrWhiteSpace(text)) return text;
            }
        }
        return proposal.Subject ?? "";
    }

    private static string Short(string text, int max)
    {
        var normalized = text.Replace('\n', ' ').Trim();
        return normalized.Length <= max ? normalized : normalized[..(max - 1)] + "…";
    }
}
