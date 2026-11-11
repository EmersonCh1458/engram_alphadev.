using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>Queue side: filters, selection, batch decision and the footer state.</summary>
public partial class SleepViewModel
{

    partial void OnSelectedChanged(ProposalRow? value)
    {
        if (value is null) return;
        _ = LoadProposalAsync(value.Id);
    }

    partial void OnKindFilterChanged(FilterOption value) => ApplyQueueFilter();

    partial void OnDraftOnlyChanged(bool value) => ApplyQueueFilter();

    partial void OnIsHistoryTabChanged(bool value)
    {
        OnPropertyChanged(nameof(IsQueueTab));
        NotifyFooterState();
    }

    partial void OnHasCheckedChanged(bool value) => NotifyFooterState();
    partial void OnBatchConfirmOpenChanged(bool value) => NotifyFooterState();
    partial void OnIsBatchDecidingChanged(bool value) => NotifyFooterState();
    partial void OnCanDecideChanged(bool value) => NotifyFooterState();
    partial void OnHasDetailChanged(bool value) => NotifyFooterState();

    public bool IsQueueTab => !IsHistoryTab;

    public bool CanChangeSelection => !BatchConfirmOpen && !IsBatchDeciding;

    public bool CanDecideSingle =>
        CanDecide && !HasChecked && !BatchConfirmOpen && !IsBatchDeciding && !IsHistoryTab;

    public bool ShowSingleFooter => CanDecideSingle && HasDetail;
    public bool ShowBatchFooter => HasChecked && !BatchConfirmOpen && !IsHistoryTab;
    public bool ShowBatchConfirm => BatchConfirmOpen;
    public bool ShowHistoryFooter => IsHistoryTab;
    public bool ShowFooterEmpty => !IsHistoryTab && !HasChecked && !CanDecideSingle;

    private void NotifyFooterState()
    {
        OnPropertyChanged(nameof(CanChangeSelection));
        OnPropertyChanged(nameof(CanDecideSingle));
        OnPropertyChanged(nameof(ShowSingleFooter));
        OnPropertyChanged(nameof(ShowBatchFooter));
        OnPropertyChanged(nameof(ShowBatchConfirm));
        OnPropertyChanged(nameof(ShowHistoryFooter));
        OnPropertyChanged(nameof(ShowFooterEmpty));
    }

    private void OnRowCheckedChanged(ProposalRow row) => UpdateBatchState();

    private void UpdateBatchState()
    {
        CheckedCount = QueueRows.Count(row => row.IsChecked);
        HasChecked = CheckedCount > 0;
        BatchText = $"已选 {CheckedCount} 条 · 当前筛选内";
        if (!HasChecked)
        {
            BatchConfirmOpen = false;
            _pendingBatch.Clear();
        }
        NotifyFooterState();
    }

    private void ApplyQueueFilter()
    {
        var previous = Selected?.Id;
        QueueRows.Clear();
        foreach (var row in Proposals)
        {
            if (KindFilter is not null && KindFilter.Value != "all" && row.Kind != KindFilter.Value) continue;
            if (DraftOnly && !row.IsDraft) continue;
            QueueRows.Add(row);
        }

        HasQueueRows = QueueRows.Count > 0;
        FilterSummary = $"{QueueRows.Count} / {Proposals.Count} 条";
        QueueEmptyText = Proposals.Count == 0 ? "队列已清空" : "没有匹配的提案";
        if (IsHistoryTab)
        {
            UpdateBatchState();
            return;
        }

        if (Selected is null || QueueRows.All(row => row.Id != Selected.Id))
        {
            Selected = previous is not null
                ? QueueRows.FirstOrDefault(row => row.Id == previous) ?? QueueRows.FirstOrDefault()
                : QueueRows.FirstOrDefault();
        }
        if (QueueRows.Count == 0)
        {
            Selected = null;
            ClearDetail();
        }
        UpdateBatchState();
    }

    [RelayCommand]
    private void ShowQueue()
    {
        IsHistoryTab = false;
        BatchConfirmOpen = false;
        ApplyQueueFilter();
        Selected = QueueRows.FirstOrDefault();
        if (Selected is null) ClearDetail();
        SetStatus("已切换到待裁决队列");
    }

    [RelayCommand]
    private async Task ShowHistory()
    {
        IsHistoryTab = true;
        BatchConfirmOpen = false;
        foreach (var row in QueueRows) row.IsChecked = false;
        UpdateBatchState();
        await LoadHistoryAsync();
        SetStatus(HistoryStatus == "approved" ? "已切换到已通过历史" : "已切换到已拒绝历史");
    }

    [RelayCommand]
    private async Task SetHistoryStatusAsync(string? status)
    {
        if (status is not ("approved" or "denied")) return;
        HistoryStatus = status;
        HistoryEmptyText = status == "approved" ? "还没有已通过的裁决" : "还没有已拒绝的裁决";
        if (IsHistoryTab) await LoadHistoryAsync();
    }

    private async Task LoadHistoryAsync()
    {
        if (_client is null) return;
        IsHistoryLoading = true;
        HistoryError = "";
        try
        {
            var proposals = await _client.GetProposalsAsync(HistoryStatus);
            History.Clear();
            foreach (var proposal in proposals.Items)
            {
                History.Add(new ProposalRow(
                    proposal.Id,
                    proposal.Kind,
                    Display.KindLabel(proposal.Kind),
                    Display.ProposalTitle(proposal.Payload, proposal.Subject, proposal.Id),
                    Display.RelativeTime(proposal.CreatedAt),
                    proposal.Status,
                    ReviewText(proposal.Reviewer),
                    proposal.IsDraft,
                    Display.KindBrush(proposal.Kind),
                    proposal.DecidedAt is null
                        ? ""
                        : $"{proposal.DecidedBy ?? "—"} · {Display.RelativeTime(proposal.DecidedAt)}"));
            }
            HasHistory = History.Count > 0;
            HistoryCountText = $"{History.Count} 条";
            if (!IsHistoryTab) return;

            var previous = Selected?.Id;
            var target = previous is not null
                ? History.FirstOrDefault(row => row.Id == previous) ?? History.FirstOrDefault()
                : History.FirstOrDefault();
            Selected = target;
            if (target is null) ClearDetail();
        }
        catch (Exception ex)
        {
            HistoryError = ex.Message;
            HasHistory = false;
        }
        finally
        {
            IsHistoryLoading = false;
        }
    }

    [RelayCommand]
    private void SelectAllBatch()
    {
        foreach (var row in QueueRows) row.IsChecked = true;
        UpdateBatchState();
    }

    [RelayCommand]
    private void ClearBatch()
    {
        foreach (var row in QueueRows) row.IsChecked = false;
        UpdateBatchState();
    }

    private void RequestBatch(bool approve)
    {
        var targets = QueueRows.Where(row => row.IsChecked).Select(row => row.Id).ToList();
        if (targets.Count == 0) return;
        _pendingBatch = targets;
        BatchApprove = approve;
        BatchConfirmText = $"{(approve ? "通过" : "拒绝")}选中的 {targets.Count} 条提案？"
                           + "确认前零写，确认后立即生效，当前没有撤销。";
        BatchConfirmOpen = true;
        NotifyFooterState();
    }

    [RelayCommand]
    private void RequestApproveBatch() => RequestBatch(true);

    [RelayCommand]
    private void RequestDenyBatch() => RequestBatch(false);

    [RelayCommand]
    private void CancelBatch()
    {
        _pendingBatch.Clear();
        BatchConfirmOpen = false;
        NotifyFooterState();
    }

    [RelayCommand]
    private async Task ConfirmBatchAsync()
    {
        if (_client is null || _pendingBatch.Count == 0 || IsBatchDeciding) return;
        var targets = _pendingBatch.ToList();
        var approve = BatchApprove;
        var label = approve ? "通过" : "拒绝";
        IsBatchDeciding = true;
        BatchConfirmOpen = false;
        DecisionError = "";
        _statusSink?.SetStatus($"正在批量{label} {targets.Count} 条提案…");
        var ok = 0;
        var errors = new List<string>();
        try
        {
            foreach (var id in targets)
            {
                try
                {
                    await _client.DecideProposalAsync(id, approve);
                    ok++;
                }
                catch (Exception ex)
                {
                    errors.Add($"{Display.ShortId(id, 12)}: {ex.Message}");
                }
            }

            DecisionResult = $"已{label} {ok}/{targets.Count} 条 · 只记录裁决 · 队列已刷新";
            _decisionApprove = approve;
            ApplyDecisionBannerBrushes();
            DispatcherTimer.RunOnce(() => DecisionResult = "", TimeSpan.FromSeconds(8));
            if (errors.Count > 0)
            {
                DecisionError = $"部分失败（{errors.Count} 条）：" + string.Join(" · ", errors);
                _statusSink?.SetStatus($"批量{label}部分失败");
            }
            else
            {
                _statusSink?.SetStatus($"已批量{label} {ok} 条 · 只记录裁决");
            }
        }
        finally
        {
            _pendingBatch.Clear();
            IsBatchDeciding = false;
        }

        await RefreshAsync();
    }
}
