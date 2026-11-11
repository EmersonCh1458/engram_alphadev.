using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>Detail side: proposal detail loading, decision actions and the banner.</summary>
public partial class SleepViewModel
{

    partial void OnListErrorChanged(string value) => HasListError = !string.IsNullOrWhiteSpace(value);
    partial void OnDetailErrorChanged(string value) => HasDetailError = !string.IsNullOrWhiteSpace(value);
    partial void OnDecisionResultChanged(string value) =>
        HasDecisionResult = !string.IsNullOrWhiteSpace(value);
    partial void OnDecisionErrorChanged(string value) =>
        HasDecisionError = !string.IsNullOrWhiteSpace(value);
    partial void OnHistoryErrorChanged(string value) =>
        HasHistoryError = !string.IsNullOrWhiteSpace(value);

    private void ApplyRun(SleepRunDto? run)
    {
        if (run is null)
        {
            HasRun = false;
            RunTitle = "还没有睡眠运行";
            RunMeta = "在终端运行一次：";
            RunCounts = "";
            return;
        }

        HasRun = true;
        RunTitle = $"{run.Status} · {Display.RelativeTime(run.StartedAt)}";
        RunMeta = $"run {Display.ShortId(run.Id)} · budget {run.Budget}";
        var applied = 0;
        var proposed = 0;
        var skipped = 0;
        if (run.Jobs is JsonElement jobs && jobs.ValueKind == JsonValueKind.Array)
        {
            foreach (var job in jobs.EnumerateArray())
            {
                var status = String(job, "status");
                if (status == "applied") applied++;
                else if (status == "proposal") proposed++;
                else if (status == "skipped") skipped++;
            }
        }
        RunCounts = $"{applied} 项已应用 · {proposed} 项转提案 · {skipped} 项跳过";
    }

    private async Task LoadProposalAsync(string id)
    {
        if (_client is null) return;
        var seq = ++_detailSeq;
        IsDetailLoading = true;
        DetailError = "";
        try
        {
            var proposal = await _client.GetProposalAsync(id);
            if (seq != _detailSeq) return;
            await ApplyProposalAsync(proposal, seq);
        }
        catch (Exception ex)
        {
            if (seq == _detailSeq) DetailError = ex.Message;
        }
        finally
        {
            if (seq == _detailSeq) IsDetailLoading = false;
        }
    }

    private async Task ApplyProposalAsync(ProposalDto proposal, int seq)
    {
        HasDetail = true;
        DetailId = proposal.Id;
        DetailSubject = Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id);
        DetailKindLabel = Display.KindLabel(proposal.Kind);
        DetailStatus = proposal.Status;
        _detailKind = proposal.Kind ?? "";
        DetailStatusBrush = Display.StatusBrush(proposal.Status);
        DetailKindBrush = Display.KindBrush(proposal.Kind);
        DetailCreated = Display.RelativeTime(proposal.CreatedAt);
        DetailRun = proposal.RunId ?? "—";
        DetailConfidence = proposal.Confidence?.ToString("0.##") ?? "—";
        CanDecide = proposal.Status == "accepted";
        IsDraft = proposal.IsDraft;

        Rules.Clear();
        Problems.Clear();
        if (proposal.Reviewer is JsonElement reviewer && reviewer.ValueKind == JsonValueKind.Object)
        {
            if (reviewer.TryGetProperty("rules", out var rules) && rules.ValueKind == JsonValueKind.Array)
            {
                var total = rules.GetArrayLength();
                var passed = 0;
                foreach (var rule in rules.EnumerateArray())
                {
                    var name = String(rule, "rule");
                    var ok = rule.TryGetProperty("passed", out var passedProp) &&
                             passedProp.ValueKind == JsonValueKind.True;
                    if (ok) passed++;
                    var detail = String(rule, "detail");
                    Rules.Add(new ReviewRow(
                        name,
                        Display.RuleLabel(name),
                        detail,
                        ok,
                        ok ? "通过" : "未通过",
                        Display.StatusBrush(ok ? "current" : "failed"),
                        !string.IsNullOrWhiteSpace(detail)));
                }
                ReviewSummary = $"{passed}/{total} 通过";
                HasReview = total > 0;
            }
            if (reviewer.TryGetProperty("problems", out var problems) &&
                problems.ValueKind == JsonValueKind.Array)
            {
                foreach (var problem in problems.EnumerateArray())
                {
                    Problems.Add(problem.ValueKind == JsonValueKind.String
                        ? problem.GetString() ?? ""
                        : problem.ToString());
                }
            }
        }
        else
        {
            ReviewSummary = "没有复核记录";
            HasReview = false;
        }
        HasProblems = Problems.Count > 0;

        Sides.Clear();
        Fields.Clear();
        Evidence.Clear();
        HasSides = false;
        HasFields = false;
        HasEvidence = false;
        EvidenceAllMissingQuote = false;

        var payload = proposal.Payload;
        RawPayload = Display.PrettyJson(payload);
        HasPayload = payload is JsonElement p && p.ValueKind != JsonValueKind.Undefined;

        var kind = proposal.Kind;
        IsContradiction = kind is "contradiction" or "duplicate_claim";
        IsPerception = kind is "perception" or "emergence" or "generalization";

        if (IsContradiction && payload is JsonElement contradiction)
        {
            PayloadSubject = Display.JsonText(contradiction, "subject");
            PayloadPredicate = Display.JsonText(contradiction, "predicate");
            if (contradiction.TryGetProperty("sides", out var sides) &&
                sides.ValueKind == JsonValueKind.Array)
            {
                var index = 0;
                foreach (var side in sides.EnumerateArray())
                {
                    var nodeId = String(side, "node");
                    var tone = index == 0
                        ? Display.Token("Accent")
                        : Display.Token("Warn");
                    var vm = new ProposalSideVm(
                        nodeId,
                        $"侧 {index + 1}",
                        String(side, "object"),
                        Display.RelativeTime(String(side, "updated_at")),
                        tone);
                    if (side.TryGetProperty("evidence", out var evidenceIds) &&
                        evidenceIds.ValueKind == JsonValueKind.Array)
                    {
                        foreach (var episode in evidenceIds.EnumerateArray())
                        {
                            var episodeId = episode.GetString() ?? "";
                            vm.Evidence.Add(new ProposalEvidenceVm(
                                nodeId,
                                Display.ShortId(nodeId, 16),
                                episodeId,
                                Display.ShortId(episodeId, 16),
                                "",
                                vm.Label));
                        }
                    }
                    Sides.Add(vm);
                    index++;
                }
            }
            HasSides = Sides.Count > 0;

            // Fill quotes from the side nodes so the review shows the actual
            // quote, not just an opaque episode id.
            foreach (var side in Sides)
            {
                try
                {
                    var node = await _client!.GetNodeAsync(side.NodeId);
                    if (seq != _detailSeq) return;
                    side.Evidence.Clear();
                    foreach (var item in node.Evidence)
                    {
                        side.Evidence.Add(new ProposalEvidenceVm(
                            side.NodeId,
                            side.NodeShort,
                            item.EpisodeId,
                            Display.ShortId(item.EpisodeId, 16),
                            item.Quote,
                            side.Label));
                    }
                }
                catch
                {
                    // Keep the payload's episode ids if the node cannot be read.
                }
            }
        }

        if (IsPerception && payload is JsonElement perception)
        {
            foreach (var key in new[] { "observation", "about", "kind", "perception" })
            {
                var value = Display.JsonText(perception, key, "");
                if (!string.IsNullOrWhiteSpace(value) && value != "—")
                {
                    Fields.Add(new FieldRow(FieldLabel(key), value));
                }
            }
            HasFields = Fields.Count > 0;

            var perceptionNode = Display.JsonText(perception, "perception", "");
            if (!string.IsNullOrWhiteSpace(perceptionNode) && perceptionNode != "—")
            {
                try
                {
                    var node = await _client!.GetNodeAsync(perceptionNode);
                    if (seq != _detailSeq) return;
                    foreach (var item in node.Evidence)
                    {
                        Evidence.Add(new ProposalEvidenceVm(
                            perceptionNode,
                            Display.ShortId(perceptionNode, 16),
                            item.EpisodeId,
                            Display.ShortId(item.EpisodeId, 16),
                            item.Quote,
                            "感知证据"));
                    }
                }
                catch
                {
                    // Fall through to the payload episode ids below.
                }
            }

            if (Evidence.Count == 0 &&
                perception.TryGetProperty("evidence", out var ids) &&
                ids.ValueKind == JsonValueKind.Array)
            {
                foreach (var episode in ids.EnumerateArray())
                {
                    var episodeId = episode.GetString() ?? "";
                    Evidence.Add(new ProposalEvidenceVm(
                        perceptionNode,
                        Display.ShortId(perceptionNode, 16),
                        episodeId,
                        Display.ShortId(episodeId, 16),
                        "",
                        "感知证据"));
                }
            }
            HasEvidence = Evidence.Count > 0;
            EvidenceAllMissingQuote = HasEvidence && Evidence.All(item => !item.HasQuote);
        }

        if (!IsContradiction && !IsPerception)
        {
            if (payload is JsonElement generic && generic.ValueKind == JsonValueKind.Object)
            {
                foreach (var property in generic.EnumerateObject())
                {
                    if (property.Value.ValueKind is JsonValueKind.String or JsonValueKind.Number)
                    {
                        Fields.Add(new FieldRow(property.Name, property.Value.ToString()));
                    }
                }
            }
            HasFields = Fields.Count > 0;
        }
    }

    private static string FieldLabel(string key) => key switch
    {
        "observation" => "观察",
        "about" => "对象",
        "kind" => "模式",
        "perception" => "感知节点",
        _ => key,
    };

    private static string ReviewText(JsonElement? reviewer)
    {
        if (reviewer is not JsonElement element ||
            !element.TryGetProperty("rules", out var rules) ||
            rules.ValueKind != JsonValueKind.Array)
        {
            return "无复核记录";
        }
        var total = rules.GetArrayLength();
        var passed = rules.EnumerateArray().Count(rule =>
            rule.TryGetProperty("passed", out var passedProp) &&
            passedProp.ValueKind == JsonValueKind.True);
        return $"复核 {passed}/{total}";
    }

    private static string String(JsonElement element, string name)
    {
        if (!element.TryGetProperty(name, out var value)) return "";
        return value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : value.ToString();
    }

    private async Task DecideAsync(bool approve)
    {
        // A single decision must never run while a batch selection exists.
        // Route every path (mouse, Enter, a/d) through the batch confirmation.
        if (HasChecked)
        {
            RequestBatch(approve);
            return;
        }
        if (BatchConfirmOpen || IsBatchDeciding) return;
        if (_client is null || !CanDecide || IsDeciding || string.IsNullOrWhiteSpace(DetailId)) return;
        var id = DetailId;
        var label = approve ? "通过" : "拒绝";
        IsDeciding = true;
        DetailError = "";
        DecisionError = "";
        _statusSink?.SetStatus($"正在{label}提案…");
        try
        {
            var result = await _client.DecideProposalAsync(id, approve);
            DecisionResult = $"已{label}（{result.Status}）· 只记录裁决 · 队列已刷新";
            _decisionApprove = approve;
            ApplyDecisionBannerBrushes();
            _statusSink?.SetStatus($"提案已{label} · 只记录裁决");
            DispatcherTimer.RunOnce(() => DecisionResult = "", TimeSpan.FromSeconds(6));

            // Re-read the queue from the server; a local Remove would make the
            // 3→2 count an unverified UI claim (and would miss a recheck change).
            // 签名时刻（§8）：行飞离与重读并行。串行会先等 180ms 再等一次网络，
            // 那一下停顿会让「裁决已落定」读成「界面卡了」。
            var decided = Proposals.FirstOrDefault(candidate => candidate.Id == id);
            var exit = decided is null ? Task.CompletedTask : PlayDecisionExitAsync(decided);
            RollCountOnNextLoad = true;
            await RefreshAsync();
            await exit;
        }
        catch (Exception ex)
        {
            DecisionError = "裁决失败：" + ex.Message;
            _statusSink?.SetStatus("裁决失败：" + ex.Message);
            // The Core may have changed the proposal during the recheck; reload
            // so a rejected/expired row is not left looking actionable.
            await RefreshAsync();
        }
        finally
        {
            IsDeciding = false;
        }
    }

    [RelayCommand]
    private async Task ApproveAsync() => await DecideAsync(true);

    [RelayCommand]
    private async Task DenyAsync() => await DecideAsync(false);

    [RelayCommand]
    private async Task OpenEvidenceAsync(ProposalEvidenceVm? item)
    {
        if (item is null) return;
        IsEpisodeOpen = true;
        await EpisodeReader.OpenAsync(item.EpisodeId, item.Quote);
    }

    [RelayCommand]
    private async Task OpenNodeAsync(ProposalSideVm? side)
    {
        if (side is null || _navigator is null) return;
        await _navigator.NavigateAsync("memory", side.NodeId);
    }

    [RelayCommand]
    private void DismissDecision() => DecisionResult = "";

    [RelayCommand]
    private void DismissDecisionError() => DecisionError = "";

    [RelayCommand]
    private async Task RetryAsync() => await RefreshAsync();

    [RelayCommand]
    private async Task RetryDetailAsync()
    {
        if (!string.IsNullOrWhiteSpace(DetailId)) await LoadProposalAsync(DetailId);
    }

    private void ClearDetail()
    {
        HasDetail = false;
        DetailSubject = "";
        DetailId = "";
        DetailRun = "—";
        DetailConfidence = "—";
        Rules.Clear();
        Problems.Clear();
        HasReview = false;
        HasProblems = false;
        Sides.Clear();
        Fields.Clear();
        Evidence.Clear();
        HasSides = false;
        HasFields = false;
        HasEvidence = false;
        EvidenceAllMissingQuote = false;
        RawPayload = "";
        HasPayload = false;
        CanDecide = false;
        IsDraft = false;
    }

    private void ApplyDecisionBannerBrushes()
    {
        var approve = _decisionApprove;
        DecisionBannerBackground = Display.Token(approve ? "OkSoft" : "WarnSoft", "#2E2717");
        DecisionBannerBorder = Display.Token(approve ? "Ok" : "Warn", "#D8A13A");
        DecisionBannerForeground = Display.Token(approve ? "OkText" : "WarnText", "#F0D29A");
    }

    /// <summary>A palette flip drops the token cache; every brush this page holds
    /// in a field was resolved from the old one and has to be re-resolved.</summary>
    protected override void OnThemeChanged()
    {
        DetailStatusBrush = Display.StatusBrush(DetailStatus);
        DetailKindBrush = Display.KindBrush(_detailKind);
        ApplyDecisionBannerBrushes();
    }
}
