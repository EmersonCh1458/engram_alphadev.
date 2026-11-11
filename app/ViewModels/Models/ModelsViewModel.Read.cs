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

/// <summary>Read side: load the Core state, browse roots/folders/files, scan the model root.</summary>
public partial class ModelsViewModel
{

    partial void OnRootTextChanged(string value)
    {
        OnPropertyChanged(nameof(ResolvedScanRoot));
        RefreshRootFact();
        ScheduleAutoScan();
    }

    /// <summary>The hint under the root box describes what was *saved*, so a
    /// half-typed directory must not keep claiming the old state.</summary>
    private void RefreshRootFact()
    {
        var typed = RootText.Trim();
        if (typed.Length == 0)
        {
            RootFact = "未设置（继承 config.json 模板）";
            return;
        }
        if (_loaded is null || !typed.Equals((_loaded.Root ?? "").Trim(), StringComparison.OrdinalIgnoreCase))
        {
            RootFact = "保存后按此目录解析相对路径";
            return;
        }
        RootFact = _loaded.RootExists ? "目录存在" : "目录不存在";
    }

    [RelayCommand]
    public async Task LoadAsync()
    {
        if (_client is null) return;
        try
        {
            var state = await _client.GetModelsAsync();
            ResetPlan();
            ResetJob();
            Apply(state);
            Error = "";
            StatusText = "已加载";
            _statusSink?.SetStatus("模型配置已加载");
            // The dropdowns are useless before the first scan, so seed them
            // from the effective root as soon as the page loads.
            if (ResolvedScanRoot.Length > 0) await ScanAsync();
        }
        catch (Exception ex)
        {
            Error = "加载失败：" + ex.Message;
        }
    }

    [RelayCommand]
    public async Task ReloadAsync() => await LoadAsync();

    /// <summary>Same rule as settings: leaving without saving discards the
    /// edits, and the next visit re-reads the Core.</summary>
    public void Revert()
    {
        if (_loaded is null || !IsDirty) return;
        Apply(_loaded);
        // The dropdowns may still list the root the user typed and then
        // reverted; refill them for the root that is effective again.
        if (ResolvedScanRoot.Length > 0 && !SameRoot(ResolvedScanRoot, _scannedRoot))
        {
            _ = ScanAsync();
        }
    }

    private void Apply(ModelStateDto state)
    {
        _loading = true;
        SettingsPath = state.SettingsPath ?? "";
        ConfigPath = state.ConfigPath ?? "";
        CoreReadOnly = state.ReadOnly;
        Available = state.Available;
        Reason = state.Reason ?? "";
        RootText = state.Root ?? "";
        ServerExeText = state.ServerExe ?? "";
        CommonRootText = string.IsNullOrWhiteSpace(state.CommonRoot) ? "—" : state.CommonRoot;
        RootFact = state.Root is null
            ? "未设置（继承 config.json 模板）"
            : state.RootExists ? "目录存在" : "目录不存在";
        ServerFact = state.ServerExe is null
            ? "未设置（继承 config.json 模板）"
            : state.ServerExists ? "程序存在" : "程序不存在";

        Roles.Clear();
        foreach (var role in state.Roles ?? [])
        {
            Roles.Add(new ModelRoleRow(role, OnRoleChanged, ModelCandidates, MmprojCandidates));
        }

        Problems.Clear();
        foreach (var problem in state.Problems ?? [])
        {
            Problems.Add(new ModelProblemRow(problem));
        }
        HasProblems = Problems.Count > 0;
        ProblemSummary = BuildProblemSummary();

        RootEntries.Clear();
        HasRootEntries = false;
        RootEntriesTitle = "";

        _loaded = state;
        _loading = false;
        Validate();
        UpdateDirty();
    }

    private string BuildProblemSummary()
    {
        var errors = Problems.Count(problem => problem.IsError);
        var warnings = Problems.Count(problem => problem.IsWarning);
        if (errors == 0 && warnings == 0) return "没有发现问题";
        var parts = new List<string>();
        if (errors > 0) parts.Add($"{errors} 个错误");
        if (warnings > 0) parts.Add($"{warnings} 个警告");
        return string.Join(" · ", parts);
    }

    // -- browse --------------------------------------------------------

    private async Task PickFolderIntoAsync(Action<string> assign, string? start)
    {
        if (BrowseFolder is null) return;
        try
        {
            var picked = await BrowseFolder(start);
            if (!string.IsNullOrWhiteSpace(picked)) assign(picked);
        }
        catch (Exception ex)
        {
            Error = "浏览目录失败：" + ex.Message;
        }
    }

    private async Task PickFileIntoAsync(Action<string> assign, string? start)
    {
        if (BrowseFile is null) return;
        try
        {
            var picked = await BrowseFile(start);
            if (!string.IsNullOrWhiteSpace(picked)) assign(picked);
        }
        catch (Exception ex)
        {
            Error = "浏览文件失败：" + ex.Message;
        }
    }

    [RelayCommand]
    private async Task BrowseRootAsync() =>
        await PickFolderIntoAsync(picked => RootText = picked, RootText.Trim());

    [RelayCommand]
    private async Task BrowseServerExeAsync() =>
        await PickFileIntoAsync(picked => ServerExeText = picked, ServerExeText.Trim());

    [RelayCommand]
    private async Task BrowseMigrationDestAsync() =>
        await PickFolderIntoAsync(picked => MigrationDestText = picked, MigrationDestText.Trim());

    [RelayCommand]
    private async Task BrowseRolePathAsync(ModelRoleRow? row)
    {
        if (row is null) return;
        await PickFileIntoAsync(picked => row.PathText = picked, row.PathText.Trim());
    }

    [RelayCommand]
    private async Task BrowseRoleMmprojAsync(ModelRoleRow? row)
    {
        if (row is null) return;
        await PickFileIntoAsync(picked => row.MmprojText = picked, row.MmprojText.Trim());
    }

    /// <summary>Lists the `.gguf` files under the current root. The browse
    /// endpoint is read-only, so it stays available in read-only mode.</summary>
    [RelayCommand]
    private async Task RefreshRootEntriesAsync()
    {
        if (_client is null) return;
        var root = RootText.Trim();
        if (root.Length == 0 || !Path.IsPathFullyQualified(root))
        {
            Error = "先填写绝对模型根目录，再查看其中的 .gguf。";
            return;
        }
        try
        {
            var result = await _client.BrowseModelsAsync(root);
            RootEntries.Clear();
            foreach (var entry in result.Entries ?? [])
            {
                if (entry.IsDir) continue;
                RootEntries.Add(new BrowseEntryRow(entry.Name, FormatBytes(entry.SizeBytes), entry.Path));
            }
            RootEntriesTitle = RootEntries.Count == 0
                ? $"{result.Path} · 没有 .gguf 文件"
                : $"{result.Path} · {RootEntries.Count} 个 .gguf";
            HasRootEntries = RootEntries.Count > 0;
            Error = "";
        }
        catch (Exception ex)
        {
            Error = "读取目录失败：" + ex.Message;
        }
    }

    // -- scan ----------------------------------------------------------

    /// <summary>Walks the resolved root on the Core and feeds the role
    /// dropdowns. It only reads, so it stays available in read-only mode; a
    /// newer scan cancels the one in flight and stale answers are dropped.</summary>
    [RelayCommand]
    public async Task ScanAsync()
    {
        if (_client is null || _loading || IsBusy) return;
        var root = ResolvedScanRoot;
        if (root.Length == 0)
        {
            Error = "先填写或选择模型根目录。";
            return;
        }

        var generation = ++_scanGeneration;
        _scanCts?.Cancel();
        var cts = new CancellationTokenSource();
        _scanCts = cts;
        // Stale survivors from another root would resolve relative paths under
        // the wrong directory, so drop them before asking for fresh ones.
        if (!SameRoot(root, _scannedRoot)) ClearScanResults();
        try
        {
            var result = await _client.ScanModelsAsync(root, cts.Token);
            if (generation != _scanGeneration || cts.IsCancellationRequested) return;
            ApplyScan(result);
            Error = "";
        }
        catch (OperationCanceledException)
        {
            // Superseded by a newer scan; that one owns the dropdowns.
        }
        catch (Exception ex)
        {
            // A same-root failure keeps the previous candidates, so a transient
            // error does not wipe what the user was about to pick; a scan of a
            // different root already dropped the stale ones above.
            if (generation == _scanGeneration) Error = "扫描失败：" + ex.Message;
        }
        finally
        {
            if (ReferenceEquals(_scanCts, cts)) _scanCts = null;
            cts.Dispose();
        }
    }

    private void ApplyScan(ModelsScanDto result)
    {
        _scannedRoot = (result.Root ?? "").Trim();
        ScanFiles.Clear();
        ModelCandidates.Clear();
        MmprojCandidates.Clear();
        foreach (var file in result.Files ?? [])
        {
            ScanFiles.Add(file);
            if (file.IsMmproj) MmprojCandidates.Add(file);
            else ModelCandidates.Add(file);
        }
        foreach (var row in Roles) row.RefreshSelection();
        var summary = $"扫描到 {ModelCandidates.Count} 个模型 · {MmprojCandidates.Count} 个投影";
        ScanSummaryText = result.Truncated ? summary + "（结果已截断）" : summary;
    }

    /// <summary>Drops results that belong to a different root. The role text is
    /// untouched, so a manual absolute path survives a scan of another root.</summary>
    private void ClearScanResults()
    {
        ScanFiles.Clear();
        ModelCandidates.Clear();
        MmprojCandidates.Clear();
        _scannedRoot = "";
        ScanSummaryText = "未扫描；填写根目录后点击扫描";
        foreach (var row in Roles) row.RefreshSelection();
    }

    private static bool SameRoot(string left, string right) =>
        string.Equals(
            left.Trim().TrimEnd('\\', '/'),
            right.Trim().TrimEnd('\\', '/'),
            StringComparison.OrdinalIgnoreCase);

    /// <summary>Reacting to every keystroke would scan `C:\`, `C:\m`, …; wait
    /// one beat and only scan something that can be an absolute directory. A
    /// bad path still comes back as a soft Error — RootText is never rewritten.</summary>
    private void ScheduleAutoScan()
    {
        if (_client is null || _loading || IsSaving || IsBusy) return;
        var generation = ++_autoScanGeneration;
        if (!Path.IsPathFullyQualified(RootText.Trim())) return;
        _ = DebounceAutoScanAsync(generation);
    }

    private async Task DebounceAutoScanAsync(int generation)
    {
        // DispatcherTimer never ticks under the headless test pump (same reason
        // the palette hide uses a task delay), so the beat is a plain delay
        // marshalled back to the UI thread.
        await Task.Delay(ScanDebounce).ConfigureAwait(false);
        Dispatcher.UIThread.Post(() =>
        {
            if (generation != _autoScanGeneration) return;
            if (_client is null || _loading || IsSaving || IsBusy) return;
            if (!Path.IsPathFullyQualified(RootText.Trim())) return;
            _ = ScanAsync();
        });
    }
}
