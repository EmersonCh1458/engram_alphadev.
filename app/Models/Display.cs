using System.Globalization;
using System.Text.Encodings.Web;
using System.Text.Json;
using Avalonia;
using Avalonia.Media;

namespace Engram.App.Models;

/// <summary>Shared display vocabulary. The web console and the desktop app
/// use the same words; colours are resolved from the token dictionary so a
/// palette change cannot leave a status dot behind.</summary>
public static class Display
{
    private static readonly Dictionary<string, IBrush> TokenCache = new();

    private static readonly Dictionary<string, string> TypeLabels = new()
    {
        ["persona"] = "人格",
        ["persona_overlay"] = "扮演层",
        ["experience"] = "经验",
        ["lesson"] = "教训",
        ["skill"] = "技能",
        ["insight"] = "洞察",
        ["sleep_perception"] = "睡眠感知",
        ["claim"] = "断言",
        ["entity"] = "实体",
    };

    private static readonly Dictionary<string, string> KindLabels = new()
    {
        ["contradiction"] = "矛盾",
        ["duplicate_claim"] = "重复断言",
        ["perception"] = "感知",
        ["emergence"] = "涌现",
        ["generalization"] = "归纳",
        ["decay"] = "衰减",
        ["dedupe"] = "去重",
    };

    public static string TypeLabel(string? type) =>
        type is not null && TypeLabels.TryGetValue(type, out var label) ? label : type ?? "—";

    public static string KindLabel(string? kind) =>
        kind is not null && KindLabels.TryGetValue(kind, out var label) ? label : kind ?? "—";

    private static readonly Dictionary<string, string> RuleLabels = new()
    {
        ["kind.known"] = "提案类型已知",
        ["nodes.exist"] = "节点仍在库中",
        ["episodes.exist"] = "原文仍在库中",
        ["quote.literal"] = "引文逐字命中",
        ["claim.sides"] = "两侧断言齐全",
        ["claim.evidence"] = "两侧都有证据",
        ["perception.session"] = "会话节点存在",
        ["draft.not_fact"] = "感知仍是草稿",
        ["generalization.statement"] = "归纳有陈述",
    };

    public static string RuleLabel(string? rule) =>
        rule is not null && RuleLabels.TryGetValue(rule, out var label) ? label : rule ?? "—";

    /// <summary>Type colour is a 2px tick next to a text label, never a fill.</summary>
    public static IBrush TypeBrush(string? type) => type switch
    {
        "persona" or "persona_overlay" => Token("Text", "#E9E3D7"),
        "experience" => Token("Ok", "#7FA88F"),
        "lesson" or "skill" or "insight" => Token("Info", "#8FB6B2"),
        _ => Token("Warn", "#D9B26A"),
    };

    public static IBrush KindBrush(string? kind) => kind switch
    {
        "contradiction" or "duplicate_claim" => Token("Bad", "#D96C5F"),
        "perception" => Token("Warn", "#D9B26A"),
        "emergence" or "generalization" => Token("Ok", "#7FA88F"),
        _ => Token("TextDim", "#A39D91"),
    };

    public static IBrush StatusBrush(string? status) => status switch
    {
        "current" or "validated" or "active" or "done" or "approved" or "applied"
            => Token("Ok", "#7FA88F"),
        "draft" or "proposed" or "experimental" or "candidate" or "pending_review" or "paused"
            or "proposal" or "accepted" => Token("Warn", "#D9B26A"),
        "running" => Token("Accent", "#C98A5E"),
        "failed" or "disputed" => Token("Bad", "#D96C5F"),
        _ => Token("TextFaint", "#6E6A62"),
    };

    // 状态枚举的中文面：同一份词表，web 端在 ui.js 的 STATUS_LABEL。
    // 两端各写一份是刻意的（不同语言），但值必须一致，否则同一个 draft
    // 在浏览器里叫「草稿」、在桌面里叫 draft，用户得学两套语言。
    public static string StatusLabel(string? status) => status switch
    {
        null or "" => "—",
        "current" => "当前",
        "validated" => "已校验",
        "active" => "启用中",
        "done" => "已完成",
        "approved" => "已通过",
        "accepted" => "已接受",
        "applied" => "已写入",
        "running" => "运行中",
        "draft" => "草稿",
        "proposed" => "提案",
        "experimental" => "实验性",
        "candidate" => "候选",
        "paused" => "已暂停",
        "pending" => "待决",
        "pending_review" => "待复核",
        "proposal" => "提案待决",
        "superseded" => "已被替代",
        "deprecated" => "已弃用",
        "expired" => "已过期",
        "rejected" => "已拒绝",
        "denied" => "已拒绝",
        "failed" => "失败",
        "skipped" => "已跳过",
        "verified" => "已验证",
        "config-only" => "配置级",
        "unsupported" => "不支持",
        _ => status,
    };

    public static string RelativeTime(string? iso)
    {
        if (string.IsNullOrWhiteSpace(iso)) return "—";
        if (!DateTimeOffset.TryParse(iso, CultureInfo.InvariantCulture,
                DateTimeStyles.AssumeUniversal, out var parsed))
        {
            return iso;
        }
        var delta = DateTimeOffset.Now - parsed;
        if (delta.TotalMinutes < 1) return "刚刚";
        if (delta.TotalHours < 1) return $"{(int)delta.TotalMinutes} 分钟前";
        if (delta.TotalDays < 1) return $"{(int)delta.TotalHours} 小时前";
        if (delta.TotalDays < 7) return $"{(int)delta.TotalDays} 天前";
        return parsed.ToLocalTime().ToString("MM-dd HH:mm");
    }

    // 标题里带换行会把列表行撑成两行高，列对齐就断了；连续空格同理。
    // 只在显示层折叠，不改数据本身。
    public static string OneLine(string? value) =>
        string.IsNullOrWhiteSpace(value)
            ? string.Empty
            : string.Join(' ', value.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));

    public static string ProposalTitle(JsonElement? payload, string? subject, string? id)
    {
        if (payload is JsonElement element && element.ValueKind == JsonValueKind.Object)
        {
            foreach (var key in new[] { "observation", "statement", "summary", "title" })
            {
                if (element.TryGetProperty(key, out var value) &&
                    value.ValueKind == JsonValueKind.String &&
                    !string.IsNullOrWhiteSpace(value.GetString()))
                {
                    return OneLine(value.GetString());
                }
            }
        }
        // 提案没有真标题时，服务端把节点 id 塞进 subject（sleep_perception_541f…）。
        // 把主键当标题显示，用户读到的是数据而不是一句话；宁可承认它没标题，
        // 原始 id 仍在工具提示里可查。规则与 web 端 overview.js 的 ID_LIKE 保持一致。
        return LooksLikeId(subject) ? "未命名提案" : OneLine(subject ?? ShortId(id));
    }

    private static bool LooksLikeId(string? value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length < 12) return false;
        var hasSeparator = false;
        foreach (var c in value)
        {
            if (c == '_')
            {
                hasSeparator = true;
                continue;
            }
            if (!(c is >= 'a' and <= 'z' or >= '0' and <= '9')) return false;
        }
        return hasSeparator;
    }

    public static string ShortId(string? id, int length = 15)
    {
        if (string.IsNullOrWhiteSpace(id)) return "—";
        return id.Length <= length ? id : id[..length] + "…";
    }

    public static string PrettyJson(JsonElement? value)
    {
        if (value is null || value.Value.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null)
            return "—";
        var element = value.Value;
        if (element.ValueKind == JsonValueKind.String) return element.GetString() ?? "";
        return JsonSerializer.Serialize(element, new JsonSerializerOptions
        {
            WriteIndented = true,
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
        });
    }

    public static string JsonText(JsonElement? value, string name, string fallback = "—")
    {
        if (value is not JsonElement element || element.ValueKind != JsonValueKind.Object)
            return fallback;
        if (!element.TryGetProperty(name, out var property)) return fallback;
        return property.ValueKind switch
        {
            JsonValueKind.String => property.GetString() ?? fallback,
            JsonValueKind.Number => property.ToString(),
            JsonValueKind.True => "是",
            JsonValueKind.False => "否",
            JsonValueKind.Array => $"{property.GetArrayLength()} 项",
            JsonValueKind.Object => "对象",
            _ => fallback,
        };
    }

    public static string ViaLabel(JsonElement? via)
    {
        if (via is not JsonElement element) return "—";
        if (element.ValueKind == JsonValueKind.String) return element.GetString() ?? "—";
        if (element.ValueKind != JsonValueKind.Object) return "—";
        var kind = element.TryGetProperty("kind", out var kindProp) ? kindProp.GetString() : null;
        if (kind == "match") return "词法命中";
        if (kind == "edge")
        {
            var rel = element.TryGetProperty("rel", out var relProp) ? relProp.GetString() : null;
            return rel is null ? "1 跳" : $"1 跳 · {rel}";
        }
        return kind ?? "—";
    }

    /// <summary>
    /// Literal fallbacks for keys the desktop pages ask for but the token
    /// dictionary may not declare (Gold/Moss are desktop-only names). Keeping
    /// them here means call sites never repeat a hex value.
    /// </summary>
    private static readonly Dictionary<string, string> TokenFallbacks = new()
    {
        ["Accent"] = "#C98A5E",
        ["Gold"] = "#D9B26A",
        ["Moss"] = "#7FA88F",
        ["Text"] = "#E9E3D7",
    };

    /// <summary>Token lookup with the shared fallback table; an unknown key
    /// falls back to the default text colour.</summary>
    public static IBrush Token(string key) =>
        Token(key, TokenFallbacks.TryGetValue(key, out var fallback) ? fallback : TokenFallbacks["Text"]);

    public static IBrush Token(string key, string fallback)
    {
        if (TokenCache.TryGetValue(key, out var cached)) return cached;
        IBrush brush;
        // Resolve against the active variant explicitly: a cached brush from the
        // previous theme would otherwise survive the switch.
        if (Application.Current?.TryGetResource(key, Services.ThemeService.Current, out var value) == true
            && value is IBrush found)
        {
            brush = found;
        }
        else
        {
            brush = Brush(fallback);
        }
        TokenCache[key] = brush;
        return brush;
    }

    /// <summary>Drops every cached brush; called by ThemeService on a theme flip.</summary>
    public static void InvalidateTokenCache() => TokenCache.Clear();

    private static IBrush Brush(string hex) => new SolidColorBrush(Color.Parse(hex));
}
