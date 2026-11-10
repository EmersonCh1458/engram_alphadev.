using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;
using Avalonia.Media;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Engram.App.Models;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>Write side: form validation, save payload, migration plan / confirm / poll.</summary>
public partial class ModelsViewModel
{

    partial void OnStatusTextChanged(string value) => OnPropertyChanged(nameof(HasStatus));

    partial void OnReasonChanged(string value) => OnPropertyChanged(nameof(HasReason));

    partial void OnMigrationConfirmOpenChanged(bool value)
    {
        OnPropertyChanged(nameof(ShowMigrationConfirm));
        RecomputeActions();
    }

    partial void OnValidationErrorChanged(string value)
    {
        HasValidationError = !string.IsNullOrWhiteSpace(value);
        RecomputeActions();
    }

    partial void OnIsSavingChanged(bool value) => RecomputeActions();

    protected override void OnBusyChanged(bool value) => RecomputeActions();

    partial void OnIsPlanningChanged(bool value) => RecomputeActions();

    partial void OnPlanOkChanged(bool value) => RecomputeActions();

    partial void OnIsMigratingChanged(bool value) => RecomputeActions();

    private void OnRoleChanged()
    {
        if (_loading) return;
        Validate();
        UpdateDirty();
    }

    private void OnPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (_loading || e.PropertyName is null) return;
        if (e.PropertyName is nameof(MigrationDestText) or nameof(MigrationMove) or nameof(MigrationOverwrite))
        {
            // A plan belongs to one destination/flags combination; editing any
            // of them makes the dry run stale rather than dirty.
            ResetPlan();
            return;
        }
        if (!FormProperties.Contains(e.PropertyName)) return;
        Validate();
        UpdateDirty();
    }

    private void Validate()
    {
        string? error = null;
        var root = RootText.Trim();
        var server = ServerExeText.Trim();

        if (root.Length > 0 && !Path.IsPathFullyQualified(root))
        {
            error = "模型根目录必须写成绝对路径，例如 C:\\models。";
        }
        else if (server.Length > 0 && !Path.IsPathFullyQualified(server))
        {
            error = "llama-server 程序必须写成绝对路径，例如 C:\\llama\\llama-server.exe。";
        }
        else
        {
            foreach (var row in Roles)
            {
                var path = row.PathText.Trim();
                if (path.Length > 0 && !Path.IsPathFullyQualified(path) && root.Length == 0)
                {
                    error = $"「{row.Name}」的模型路径是相对路径，但没有设置模型根目录。";
                    break;
                }
                var mmproj = row.MmprojText.Trim();
                if (mmproj.Length > 0 && !Path.IsPathFullyQualified(mmproj) && root.Length == 0)
                {
                    error = $"「{row.Name}」的投影文件是相对路径，但没有设置模型根目录。";
                    break;
                }
            }
        }

        ValidationError = error ?? "";
    }

    private void UpdateDirty()
    {
        if (_loaded is null)
        {
            IsDirty = false;
            DirtyCount = 0;
            DirtyText = "没有未保存的更改";
            RecomputeActions();
            return;
        }

        var changes = 0;
        if (RootText.Trim() != (_loaded.Root ?? "")) changes++;
        if (ServerExeText.Trim() != (_loaded.ServerExe ?? "")) changes++;
        foreach (var row in Roles)
        {
            if (row.PathText.Trim() != row.LoadedPath) changes++;
            if (row.MmprojText.Trim() != row.LoadedMmproj) changes++;
        }

        IsDirty = changes > 0;
        DirtyCount = changes;
        DirtyText = changes == 0 ? "没有未保存的更改" : $"未保存的更改 · {changes} 项";
        RecomputeActions();
    }

    private void RecomputeActions()
    {
        CanSave = _loaded is not null && !CoreReadOnly && IsDirty &&
                  !HasValidationError && !IsSaving && !IsBusy;
        CanPlan = _loaded is not null && !CoreReadOnly && !IsBusy && !IsPlanning &&
                  !IsMigrating && Path.IsPathFullyQualified(MigrationDestText.Trim());
        CanStartMigration = CanPlan && HasPlan && PlanOk && !MigrationConfirmOpen &&
                            !IsSaving;
    }

    // -- save ----------------------------------------------------------

    /// <summary>Only touched keys are present. `root`/`server_exe` become
    /// `null` when emptied (inherit), while a cleared role path is sent as
    /// `null` and a cleared projector as `""` (the server distinguishes them).</summary>
    internal Dictionary<string, object?> BuildPayload()
    {
        var payload = new Dictionary<string, object?>();
        if (_loaded is null) return payload;

        var root = RootText.Trim();
        if (root != (_loaded.Root ?? ""))
        {
            payload["root"] = root.Length == 0 ? null : root;
        }
        var server = ServerExeText.Trim();
        if (server != (_loaded.ServerExe ?? ""))
        {
            payload["server_exe"] = server.Length == 0 ? null : server;
        }

        var paths = new Dictionary<string, object?>();
        foreach (var row in Roles)
        {
            var entry = new Dictionary<string, object?>();
            var path = row.PathText.Trim();
            if (path != row.LoadedPath)
            {
                entry["path"] = path.Length == 0 ? null : path;
            }
            var mmproj = row.MmprojText.Trim();
            if (mmproj != row.LoadedMmproj)
            {
                entry["mmproj"] = mmproj;
            }
            if (entry.Count > 0) paths[row.Name] = entry;
        }
        if (paths.Count > 0) payload["paths"] = paths;
        return payload;
    }

    [RelayCommand]
    public async Task SaveAsync()
    {
        if (_client is null || _loaded is null) return;
        if (CoreReadOnly)
        {
            Error = "Core 处于只读模式，模型配置不可写。";
            return;
        }

        Validate();
        if (HasValidationError)
        {
            StatusText = "";
            return;
        }

        var payload = BuildPayload();
        if (payload.Count == 0)
        {
            StatusText = "没有变化";
            return;
        }

        var json = JsonSerializer.Serialize(payload, CoreClient.WireOptions);
        IsSaving = true;
        Error = "";
        try
        {
            var result = await _client.SaveModelsAsync(json);
            if (result.State is { } saved) Apply(saved);
            StatusText = result.Changes is { Count: > 0 }
                ? $"已保存 · {result.Changes.Count} 项更改"
                : "已保存";
            _statusSink?.SetStatus(StatusText);
        }
        catch (Exception ex)
        {
            // Keep the edits: a rejected save must not look like a successful
            // one, and the user needs to fix the field the Core complained about.
            Error = "保存失败：" + ex.Message;
            _statusSink?.SetStatus("模型配置保存失败");
        }
        finally
        {
            IsSaving = false;
        }
    }

    // -- migration -----------------------------------------------------

    private Dictionary<string, object?> MigrationPayload(bool dryRun) => new()
    {
        ["to"] = MigrationDestText.Trim(),
        ["move"] = MigrationMove,
        ["overwrite"] = MigrationOverwrite,
        ["dry_run"] = dryRun,
    };

    [RelayCommand]
    public async Task PreviewMigrationAsync()
    {
        if (_client is null) return;
        var dest = MigrationDestText.Trim();
        if (dest.Length == 0 || !Path.IsPathFullyQualified(dest))
        {
            Error = "迁移目标必须是绝对路径。";
            return;
        }

        IsPlanning = true;
        Error = "";
        try
        {
            var json = JsonSerializer.Serialize(MigrationPayload(dryRun: true), CoreClient.WireOptions);
            var result = await _client.PlanMigrationAsync(json);
            ApplyPlan(result.Plan);
            if (result.Plan is null)
            {
                Error = "Core 没有返回迁移计划。";
            }
            else if (!result.Plan.Ok)
            {
                StatusText = "计划有问题，修正后再迁移";
            }
            else
            {
                StatusText = "计划已生成";
            }
        }
        catch (Exception ex)
        {
            ApplyPlan(null);
            Error = "预览失败：" + ex.Message;
        }
        finally
        {
            IsPlanning = false;
        }
    }

    private void ApplyPlan(MigrationPlanDto? plan)
    {
        PlanFiles.Clear();
        PlanErrors.Clear();
        PlanWarnings.Clear();
        if (plan is null)
        {
            HasPlan = false;
            PlanOk = false;
            PlanSummary = "";
            HasPlanErrors = false;
            HasPlanWarnings = false;
            RecomputeActions();
            return;
        }

        foreach (var file in plan.Files ?? [])
        {
            PlanFiles.Add(new MigrationFileRow(file));
        }
        foreach (var error in plan.Errors ?? []) PlanErrors.Add(error);
        foreach (var warning in plan.Warnings ?? []) PlanWarnings.Add(warning);

        HasPlan = true;
        _planTotalBytes = plan.TotalBytes;
        PlanOk = plan.Ok && PlanErrors.Count == 0;
        HasPlanErrors = PlanErrors.Count > 0;
        HasPlanWarnings = PlanWarnings.Count > 0;
        PlanSummary = $"{PlanFiles.Count} 个文件 · 合计 {FormatBytes(plan.TotalBytes)}" +
                      $" · 可跳过 {FormatBytes(plan.SkipBytes)}" +
                      $" · 目标剩余 {(plan.FreeBytes is null ? "未知" : FormatBytes(plan.FreeBytes.Value))}";
        RecomputeActions();
    }

    private void ResetPlan()
    {
        PlanFiles.Clear();
        PlanErrors.Clear();
        PlanWarnings.Clear();
        HasPlan = false;
        _planTotalBytes = 0;
        PlanOk = false;
        PlanSummary = "";
        HasPlanErrors = false;
        HasPlanWarnings = false;
        RecomputeActions();
    }

    private void ResetJob()
    {
        HasJob = false;
        IsMigrating = false;
        JobStatusText = "";
        JobProgressText = "";
        JobCurrent = "";
        JobPercent = 0;
        RecomputeActions();
    }

    /// <summary>Inline confirmation, matching the sleep page: the app has no
    /// modal dialog vocabulary.</summary>
    [RelayCommand]
    public void RequestMigration()
    {
        if (!CanStartMigration) return;
        var dest = MigrationDestText.Trim();
        var move = MigrationMove ? "源文件会被移动（删除源）。" : "源文件保留，只复制。";
        MigrationConfirmText =
            $"把 {PlanFiles.Count} 个文件（{FormatBytes(_planTotalBytes)}）迁移到 {dest}？{move}";
        MigrationConfirmOpen = true;
    }

    [RelayCommand]
    public async Task ConfirmMigrationAsync()
    {
        if (_client is null || !MigrationConfirmOpen) return;
        var payload = MigrationPayload(dryRun: false);
        Error = "";
        await RunBusyAsync(async () =>
        {
            try
            {
                var result = await _client.StartMigrationAsync(
                    JsonSerializer.Serialize(payload, CoreClient.WireOptions));
                if (result.Job is null)
                {
                    Error = "Core 没有返回迁移任务。";
                    return;
                }
                MigrationConfirmOpen = false;
                ApplyJob(result.Job);
                await PollMigrationAsync(result.Job.JobId);
            }
            catch
            {
                // The job is not running if the start/poll call threw; the
                // shared helper writes the message, this page still owns the flag.
                IsMigrating = false;
                throw;
            }
        }, "迁移失败");
    }

    [RelayCommand]
    private void CancelMigration() => MigrationConfirmOpen = false;

    private async Task PollMigrationAsync(string jobId)
    {
        if (_client is null) return;
        while (true)
        {
            await Task.Delay(PollInterval);
            MigrationStatusDto status;
            try
            {
                status = await _client.GetMigrationAsync(jobId);
            }
            catch (Exception ex)
            {
                Error = "查询迁移进度失败：" + ex.Message;
                IsMigrating = false;
                return;
            }

            if (status.Job is not null) ApplyJob(status.Job);
            var jobStatus = status.Job?.Status ?? "";

            if (jobStatus == "done")
            {
                if (status.State is not null) Apply(status.State);
                IsMigrating = false;
                StatusText = "迁移完成";
                _statusSink?.SetStatus("模型迁移完成");
                return;
            }
            if (jobStatus == "failed")
            {
                Error = "迁移失败：" + (status.Job?.Error ?? "未知原因");
                IsMigrating = false;
                return;
            }
        }
    }

    private void ApplyJob(MigrationJobDto job)
    {
        HasJob = true;
        IsMigrating = job.Status == "running";
        JobStatusText = job.Status switch
        {
            "running" => "迁移中",
            "done" => "已完成",
            "failed" => "失败",
            _ => job.Status,
        };
        JobProgressText =
            $"{job.FilesDone}/{job.FilesTotal} 个文件 · {FormatBytes(job.BytesDone)} / {FormatBytes(job.BytesTotal)}" +
            (job.Move ? " · 移动" : " · 复制");
        JobCurrent = job.Current ?? "";
        JobPercent = job.BytesTotal > 0
            ? Math.Clamp(job.BytesDone * 100.0 / job.BytesTotal, 0, 100)
            : job.FilesTotal > 0
                ? Math.Clamp(job.FilesDone * 100.0 / job.FilesTotal, 0, 100)
                : 0;
        RecomputeActions();
    }
}
