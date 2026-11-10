using System.Text.Json;
using Avalonia.Headless.XUnit;
using Avalonia.Threading;
using Engram.App.Models;
using Engram.App.Services;
using Engram.App.ViewModels;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// The models page under a socket-free client: partial payloads, template
/// inheritance, read-only refusal, and the dry-run -> start -> poll loop.
/// </summary>
public class ModelsViewModelTests
{
    [Fact]
    public async Task LoadPopulatesRolesAndState()
    {
        var state = FakeCoreClient.DefaultModels with
        {
            Problems =
            [
                new ModelProblemDto("root.missing", "warning", "根目录不存在", "primary"),
            ],
        };
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ => Task.FromResult(state),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);

        await vm.LoadAsync();

        Assert.Equal(1, client.GetModelsCalls);
        Assert.Equal("C:\\models", vm.RootText);
        Assert.Equal("C:\\llama\\llama-server.exe", vm.ServerExeText);
        Assert.Equal("C:\\tmp\\engram\\config.json", vm.ConfigPath);
        Assert.True(vm.Available);
        Assert.Collection(
            vm.Roles,
            primary => Assert.Equal("primary", primary.Name),
            secondary => Assert.Equal("secondary", secondary.Name));
        Assert.Equal("C:\\models\\primary.gguf", vm.Roles[0].PathText);
        Assert.Equal("模板", vm.Roles[0].SourceText);
        Assert.Single(vm.Problems);
        Assert.True(vm.HasProblems);
        Assert.False(vm.IsDirty);
        Assert.False(vm.CanSave);
        Assert.Equal("已加载", vm.StatusText);
    }

    [Fact]
    public async Task EditMarksDirtyAndSaveSendsOnlyChangedKeys()
    {
        var client = new FakeCoreClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.RootText = "D:\\models";
        vm.Roles[0].PathText = "D:\\models\\other.gguf";

        Assert.True(vm.IsDirty);
        Assert.Equal(2, vm.DirtyCount);
        Assert.True(vm.CanSave);

        var savedState = FakeCoreClient.DefaultModels with
        {
            Root = "D:\\models",
            Roles =
            [
                FakeCoreClient.DefaultModels.Roles[0] with
                {
                    Path = "D:\\models\\other.gguf",
                    Source = "settings",
                },
                FakeCoreClient.DefaultModels.Roles[1],
            ],
        };
        client.SaveModelsHandler = (json, _) =>
            Task.FromResult(new ModelsSaveResultDto(
                savedState, [new ModelChangeDto("root", null, null)], true));

        await vm.SaveAsync();

        Assert.Equal(1, client.SaveModelsCalls);
        Assert.Equal("", vm.Error);
        Assert.False(vm.IsDirty);
        Assert.False(vm.CanSave);
        Assert.Equal("已保存 · 1 项更改", vm.StatusText);

        var payload = JsonDocument.Parse(client.SavedModelsJson!);
        Assert.Equal("D:\\models", payload.RootElement.GetProperty("root").GetString());
        var paths = payload.RootElement.GetProperty("paths");
        Assert.Equal(
            "D:\\models\\other.gguf",
            paths.GetProperty("primary").GetProperty("path").GetString());
        // Untouched keys are absent, not restated.
        Assert.False(payload.RootElement.TryGetProperty("server_exe", out _));
        Assert.False(paths.TryGetProperty("secondary", out _));
    }

    [Fact]
    public async Task CleanPageCannotSave()
    {
        var client = new FakeCoreClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        Assert.False(vm.CanSave);
        await vm.SaveAsync();

        Assert.Equal(0, client.SaveModelsCalls);
        Assert.Equal("没有变化", vm.StatusText);
    }

    [Fact]
    public async Task ReadOnlyPageCannotSave()
    {
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ =>
                Task.FromResult(FakeCoreClient.DefaultModels with { ReadOnly = true }),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        Assert.True(vm.CoreReadOnly);
        vm.RootText = "D:\\models";
        Assert.False(vm.CanSave);
        Assert.False(vm.CanPlan);

        await vm.SaveAsync();

        Assert.Equal(0, client.SaveModelsCalls);
        Assert.Contains("只读", vm.Error);
    }

    [Fact]
    public async Task FailedSaveKeepsDirtyStateAndSurfacesError()
    {
        var client = new FakeCoreClient
        {
            SaveModelsHandler = (_, _) =>
                throw new InvalidOperationException("400 invalid_models: 根目录不可写"),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.ServerExeText = "D:\\llama\\llama-server.exe";
        Assert.True(vm.IsDirty);

        await vm.SaveAsync();

        Assert.True(vm.HasError);
        Assert.Contains("保存失败", vm.Error);
        Assert.True(vm.IsDirty);
        Assert.True(vm.CanSave);
        Assert.False(vm.IsSaving);
        Assert.NotNull(client.SavedModelsJson);
    }

    [Fact]
    public async Task DryRunPopulatesPlanAndErrors()
    {
        var plan = new MigrationPlanDto(
            "D:\\models",
            "C:\\models",
            [
                new MigrationFileDto(
                    "primary", "path", "C:\\models\\primary.gguf",
                    "D:\\models\\primary.gguf", "primary.gguf", 1000, "copy"),
            ],
            ["目标目录不可写"],
            ["将保留旧目录"],
            1000,
            0,
            10_000_000_000,
            false);
        var client = new FakeCoreClient
        {
            PlanMigrationHandler = (_, _) =>
                Task.FromResult(new MigrationStartDto(true, plan, null, true)),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.MigrationDestText = "D:\\models";
        await vm.PreviewMigrationAsync();

        Assert.Equal(1, client.PlanMigrationCalls);
        Assert.True(vm.HasPlan);
        Assert.Single(vm.PlanFiles);
        Assert.Single(vm.PlanErrors);
        Assert.Single(vm.PlanWarnings);
        Assert.True(vm.HasPlanErrors);
        Assert.False(vm.PlanOk);
        Assert.False(vm.CanStartMigration);
        Assert.Contains("1 个文件", vm.PlanSummary);
        Assert.Contains("1000 B", vm.PlanSummary);

        var requested = JsonDocument.Parse(client.PlannedMigrationJson!);
        Assert.True(requested.RootElement.GetProperty("dry_run").GetBoolean());
        Assert.Equal("D:\\models", requested.RootElement.GetProperty("to").GetString());
    }

    [Fact]
    public async Task StartMigrationPollsUntilDoneAndReloadsState()
    {
        var plan = new MigrationPlanDto(
            "D:\\models", "C:\\models",
            [
                new MigrationFileDto(
                    "primary", "path", "C:\\models\\primary.gguf",
                    "D:\\models\\primary.gguf", "primary.gguf", 1000, "copy"),
            ],
            [], [], 1000, 0, 10_000_000_000, true);
        var movedState = FakeCoreClient.DefaultModels with
        {
            Root = "D:\\models",
            RootExists = true,
        };

        var polls = 0;
        var client = new FakeCoreClient
        {
            PlanMigrationHandler = (_, _) =>
                Task.FromResult(new MigrationStartDto(true, plan, null, true)),
            StartMigrationHandler = (_, _) => Task.FromResult(
                new MigrationStartDto(true, plan, FakeCoreClient.RunningJob("job-7"), false)),
            GetMigrationHandler = (_, _) =>
            {
                polls++;
                return Task.FromResult(polls == 1
                    ? new MigrationStatusDto(true, FakeCoreClient.RunningJob("job-7"), null)
                    : new MigrationStatusDto(true, FakeCoreClient.DoneJob("job-7"), movedState));
            },
        };
        var vm = new ModelsViewModel { PollInterval = TimeSpan.FromMilliseconds(1) };
        vm.Attach(client);
        await vm.LoadAsync();

        vm.MigrationDestText = "D:\\models";
        await vm.PreviewMigrationAsync();
        Assert.True(vm.CanStartMigration);

        vm.RequestMigration();
        Assert.True(vm.MigrationConfirmOpen);
        Assert.Contains("1 个文件", vm.MigrationConfirmText);

        await vm.ConfirmMigrationAsync();

        Assert.Equal(1, client.StartMigrationCalls);
        Assert.Equal(2, client.GetMigrationCalls);
        Assert.Equal("job-7", client.PolledJobIds[0]);
        Assert.False(vm.MigrationConfirmOpen);
        Assert.False(vm.IsMigrating);
        Assert.False(vm.IsBusy);
        Assert.True(vm.HasJob);
        Assert.Equal("已完成", vm.JobStatusText);
        Assert.Equal(100, vm.JobPercent);
        // Done carried a fresh state, so the page reflects the new root.
        Assert.Equal("D:\\models", vm.RootText);
        Assert.Equal("迁移完成", vm.StatusText);
        Assert.False(vm.IsDirty);
    }

    [Fact]
    public async Task ValidationRejectsRelativeRoot()
    {
        var client = new FakeCoreClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.RootText = "relative\\models";

        Assert.True(vm.HasValidationError);
        Assert.Contains("绝对路径", vm.ValidationError);
        Assert.False(vm.CanSave);

        await vm.SaveAsync();

        Assert.Equal(0, client.SaveModelsCalls);

        vm.RootText = "D:\\models";

        Assert.False(vm.HasValidationError);
        Assert.True(vm.CanSave);
    }

    [Fact]
    public async Task RelativeRolePathNeedsARoot()
    {
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ =>
                Task.FromResult(FakeCoreClient.DefaultModels with { Root = null }),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.Roles[0].PathText = "models\\primary.gguf";

        Assert.True(vm.HasValidationError);
        Assert.Contains("primary", vm.ValidationError);
        Assert.False(vm.CanSave);
    }

    [Fact]
    public async Task ClearingMmprojSendsEmptyStringWhileResetPathSendsNull()
    {
        var client = new FakeCoreClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.Roles[0].ClearMmprojCommand.Execute(null);
        vm.Roles[0].ResetPathCommand.Execute(null);

        var payload = JsonDocument.Parse(
            JsonSerializer.Serialize(vm.BuildPayload(), CoreClient.WireOptions));
        var entry = payload.RootElement.GetProperty("paths").GetProperty("primary");
        Assert.Equal(JsonValueKind.Null, entry.GetProperty("path").ValueKind);
        Assert.Equal("", entry.GetProperty("mmproj").GetString());
        Assert.False(payload.RootElement.TryGetProperty("root", out _));
        Assert.False(payload.RootElement.TryGetProperty("server_exe", out _));
    }

    [Fact]
    public void WireContractMatchesSnakeCaseJson()
    {
        const string Json = """
        {
          "settings_path": "/home/x/settings.json",
          "config_path": "/home/x/config.json",
          "available": true,
          "reason": "",
          "root": "/models",
          "root_exists": true,
          "common_root": "/models",
          "server_exe": "/usr/bin/llama-server",
          "server_exists": false,
          "roles": [
            {
              "name": "primary",
              "required": true,
              "path": "main.gguf",
              "mmproj": "",
              "source": "settings",
              "exists": true,
              "mmproj_exists": false,
              "size_bytes": 1234567890
            }
          ],
          "problems": [
            {"id": "role.path", "level": "warning", "message": "路径相对", "role": "primary"}
          ],
          "read_only": true
        }
        """;

        var state = JsonSerializer.Deserialize<ModelStateDto>(Json, CoreClient.WireOptions)!;

        Assert.Equal("/home/x/settings.json", state.SettingsPath);
        Assert.True(state.Available);
        Assert.True(state.RootExists);
        Assert.False(state.ServerExists);
        Assert.True(state.ReadOnly);
        var role = Assert.Single(state.Roles);
        Assert.Equal("primary", role.Name);
        Assert.Equal("", role.Mmproj);
        Assert.False(role.MmprojExists);
        Assert.Equal(1234567890, role.SizeBytes);
        Assert.Equal("warning", Assert.Single(state.Problems).Level);
    }

    [Fact]
    public void WireContractForMigrationShapes()
    {
        const string DryRunJson = """
        {
          "ok": true,
          "dry_run": true,
          "plan": {
            "dest_root": "D:\\models",
            "current_root": "C:\\models",
            "files": [
              {
                "role": "primary", "kind": "path",
                "source": "C:\\models\\a.gguf",
                "target": "D:\\models\\a.gguf",
                "tail": "a.gguf", "size": 100, "action": "copy"
              }
            ],
            "errors": [],
            "warnings": [],
            "total_bytes": 100,
            "skip_bytes": 0,
            "free_bytes": 1000,
            "ok": true
          }
        }
        """;
        const string StatusJson = """
        {
          "ok": true,
          "job": {
            "job_id": "j1",
            "status": "done",
            "move": true,
            "dest_root": "D:\\models",
            "current_root": "C:\\models",
            "files_total": 1,
            "files_done": 1,
            "bytes_total": 100,
            "bytes_done": 100,
            "current": null,
            "started_at": "2026-01-01T00:00:00Z",
            "finished_at": "2026-01-01T00:00:01Z",
            "error": null,
            "report": null
          },
          "state": {
            "settings_path": "/s.json",
            "config_path": "/c.json",
            "available": true,
            "reason": "",
            "root": "D:\\models",
            "root_exists": true,
            "common_root": "D:\\models",
            "server_exe": null,
            "server_exists": false,
            "roles": [],
            "problems": [],
            "read_only": false
          }
        }
        """;

        var start = JsonSerializer.Deserialize<MigrationStartDto>(DryRunJson, CoreClient.WireOptions)!;
        Assert.True(start.Ok);
        Assert.True(start.DryRun);
        Assert.Null(start.Job);
        var plan = Assert.IsType<MigrationPlanDto>(start.Plan);
        Assert.True(plan.Ok);
        Assert.Equal(100, plan.TotalBytes);
        Assert.Equal("copy", Assert.Single(plan.Files).Action);

        var status = JsonSerializer.Deserialize<MigrationStatusDto>(StatusJson, CoreClient.WireOptions)!;
        Assert.True(status.Ok);
        var job = Assert.IsType<MigrationJobDto>(status.Job);
        Assert.Equal("done", job.Status);
        Assert.True(job.Move);
        Assert.Equal(1, job.FilesDone);
        Assert.Equal("D:\\models", Assert.IsType<ModelStateDto>(status.State).Root);
    }

    // -- scan + role dropdowns -----------------------------------------

    /// <summary>A Core whose scan returns two models and one projector, in the
    /// order the backend walks the tree.</summary>
    private static FakeCoreClient ScannedClient() => new()
    {
        ScanModelsHandler = (scannedRoot, _) => Task.FromResult(FakeCoreClient.CannedScan(
            scannedRoot,
            ("lmstudio-community/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q4_K_M.gguf", false),
            ("lmstudio-community/Qwen3.5-4B-GGUF/mmproj-Qwen3.5-4B-f16.gguf", true),
            ("bartowski/Mistral-7B-Instruct-v0.3-GGUF/Mistral-7B-Instruct-v0.3-Q4_K_M.gguf", false))),
    };

    private static bool PumpUntil(Func<bool> condition, int timeoutMs = 900)
    {
        var deadline = Environment.TickCount64 + timeoutMs;
        while (Environment.TickCount64 < deadline)
        {
            Dispatcher.UIThread.RunJobs();
            if (condition()) return true;
            Thread.Sleep(20);
        }
        Dispatcher.UIThread.RunJobs();
        return condition();
    }

    [Fact]
    public async Task ScanFillsCandidatesAndSplitsProjectors()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        // Loading with a state root already scans once.
        Assert.Equal(1, client.ScanModelsCalls);

        await vm.ScanAsync();

        Assert.Equal(2, client.ScanModelsCalls);
        Assert.Equal("C:\\models", client.ScannedRoot);
        Assert.Equal(3, vm.ScanFiles.Count);
        Assert.Equal(2, vm.ModelCandidates.Count);
        Assert.Single(vm.MmprojCandidates);
        Assert.True(vm.MmprojCandidates[0].IsMmproj);
        Assert.Equal("扫描到 2 个模型 · 1 个投影", vm.ScanSummaryText);
        Assert.False(vm.HasError);
    }

    [Fact]
    public async Task FailedScanSurfacesErrorAndKeepsCandidates()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        Assert.Equal(2, vm.ModelCandidates.Count);

        client.ScanModelsHandler = (_, _) => throw new InvalidOperationException("boom");
        await vm.ScanAsync();

        Assert.True(vm.HasError);
        Assert.Contains("扫描失败", vm.Error);
        Assert.Contains("boom", vm.Error);
        // A failed scan keeps what the user was about to pick.
        Assert.Equal(2, vm.ModelCandidates.Count);
        Assert.Equal("扫描到 2 个模型 · 1 个投影", vm.ScanSummaryText);
    }

    [Fact]
    public async Task SelectingModelCandidateWritesRelativePathAndMarksDirty()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        var row = vm.Roles[0];
        var candidate = vm.ModelCandidates[1];

        row.SelectedModel = candidate;

        Assert.Equal(candidate.RelPath, row.PathText);
        Assert.Same(candidate, row.SelectedModel);
        Assert.True(vm.IsDirty);
        Assert.Equal(1, vm.DirtyCount);
        var payload = JsonDocument.Parse(
            JsonSerializer.Serialize(vm.BuildPayload(), CoreClient.WireOptions));
        Assert.Equal(
            candidate.RelPath,
            payload.RootElement.GetProperty("paths").GetProperty("primary").GetProperty("path").GetString());
    }

    [Fact]
    public async Task SelectingMmprojCandidateWritesMmprojText()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        var row = vm.Roles[0];
        var projector = vm.MmprojCandidates[0];

        row.SelectedMmproj = projector;

        Assert.Equal(projector.RelPath, row.MmprojText);
        Assert.Same(projector, row.SelectedMmproj);
        var payload = JsonDocument.Parse(
            JsonSerializer.Serialize(vm.BuildPayload(), CoreClient.WireOptions));
        Assert.Equal(
            projector.RelPath,
            payload.RootElement.GetProperty("paths").GetProperty("primary").GetProperty("mmproj").GetString());
    }

    [Fact]
    public async Task PathTextMatchingCandidateSyncsSelection()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        var row = vm.Roles[0];
        var candidate = vm.ModelCandidates[0];

        row.PathText = candidate.RelPath;
        Assert.Same(candidate, row.SelectedModel);

        // A manually typed absolute path still reflects when it hits a result.
        row.PathText = candidate.Path;
        Assert.Same(candidate, row.SelectedModel);

        row.PathText = "C:\\elsewhere\\x.gguf";
        Assert.Null(row.SelectedModel);
    }

    [AvaloniaFact]
    public async Task RootTextChangeAutoScansAbsolutePaths()
    {
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ => Task.FromResult(FakeCoreClient.DefaultModels with { Root = null }),
            ScanModelsHandler = (scannedRoot, _) => Task.FromResult(FakeCoreClient.CannedScan(
                scannedRoot, ("a/model.gguf", false), ("a/mmproj.gguf", true))),
        };
        var vm = new ModelsViewModel { ScanDebounce = TimeSpan.FromMilliseconds(10) };
        vm.Attach(client);
        await vm.LoadAsync();
        Assert.Equal(0, client.ScanModelsCalls);

        vm.RootText = "D:\\models";

        Assert.True(PumpUntil(() => client.ScanModelsCalls == 1));
        Assert.Equal("D:\\models", client.ScannedRoot);
        Assert.Equal("扫描到 1 个模型 · 1 个投影", vm.ScanSummaryText);
    }

    [AvaloniaFact]
    public async Task RelativeRootTextDoesNotAutoScan()
    {
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ => Task.FromResult(FakeCoreClient.DefaultModels with { Root = null }),
        };
        var vm = new ModelsViewModel { ScanDebounce = TimeSpan.FromMilliseconds(10) };
        vm.Attach(client);
        await vm.LoadAsync();

        vm.RootText = "relative\\models";

        Assert.False(PumpUntil(() => client.ScanModelsCalls > 0, 250));
        Assert.True(vm.HasValidationError);
    }

    [Fact]
    public async Task ScanWithoutRootShowsFriendlyError()
    {
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ => Task.FromResult(FakeCoreClient.DefaultModels with { Root = null }),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        await vm.ScanAsync();

        Assert.Equal(0, client.ScanModelsCalls);
        Assert.Equal("先填写或选择模型根目录。", vm.Error);
        Assert.Equal("未扫描；填写根目录后点击扫描", vm.ScanSummaryText);
    }

    [Fact]
    public async Task ResolvedScanRootFallsBackToStateRoot()
    {
        var client = new FakeCoreClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.RootText = "";
        Assert.Equal("C:\\models", vm.ResolvedScanRoot);

        vm.RootText = "D:\\models";
        Assert.Equal("D:\\models", vm.ResolvedScanRoot);

        // A non-absolute edit is not a scan target; the loaded root stands in.
        vm.RootText = "relative\\models";
        Assert.Equal("C:\\models", vm.ResolvedScanRoot);
    }

    [Fact]
    public async Task StaleScanResultDoesNotOverwriteNewerScan()
    {
        var slow = new TaskCompletionSource<ModelsScanDto>();
        var client = new FakeCoreClient
        {
            GetModelsHandler = _ => Task.FromResult(FakeCoreClient.DefaultModels with { Root = null }),
            ScanModelsHandler = (root, _) => root == "C:\\slow"
                ? slow.Task
                : Task.FromResult(FakeCoreClient.CannedScan(root, ("fast.gguf", false))),
        };
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();

        vm.RootText = "C:\\slow";
        var slowScan = vm.ScanAsync();
        vm.RootText = "C:\\fast";
        await vm.ScanAsync();
        Assert.Single(vm.ModelCandidates);
        Assert.Equal("fast.gguf", vm.ModelCandidates[0].RelPath);

        slow.SetResult(FakeCoreClient.CannedScan("C:\\slow", ("slow.gguf", false)));
        await slowScan;

        Assert.Single(vm.ModelCandidates);
        Assert.Equal("fast.gguf", vm.ModelCandidates[0].RelPath);
    }

    [Fact]
    public async Task ScanOfAnotherRootDropsStaleCandidates()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        Assert.Equal(2, vm.ModelCandidates.Count);

        // The typed root does not exist on the Core: the previous root's files
        // must not stay pickable, since their relative paths would resolve here.
        client.ScanModelsHandler = (_, _) => throw new InvalidOperationException("nope");
        vm.RootText = "D:\\models";
        await vm.ScanAsync();

        Assert.True(vm.HasError);
        Assert.Empty(vm.ModelCandidates);
        Assert.Equal("未扫描；填写根目录后点击扫描", vm.ScanSummaryText);
    }

    [Fact]
    public async Task RevertRefillsDropdownsForTheRestoredRoot()
    {
        var client = ScannedClient();
        var vm = new ModelsViewModel();
        vm.Attach(client);
        await vm.LoadAsync();
        vm.RootText = "D:\\models";
        await vm.ScanAsync();
        Assert.Equal("D:\\models", client.ScannedRoot);

        vm.Revert();

        Assert.Equal("C:\\models", vm.RootText);
        Assert.Equal("C:\\models", client.ScannedRoot);
        Assert.Equal(3, vm.ScanFiles.Count);
    }

    [Fact]
    public void WireContractForScanShapes()
    {
        const string json = """
        {"root":"C:\\models","truncated":true,"files":[
          {"path":"C:\\models\\a\\Q4_K_M.gguf","rel_path":"a/Q4_K_M.gguf","name":"Q4_K_M.gguf","size_bytes":2500000000,"is_mmproj":false},
          {"path":"C:\\models\\a\\mmproj-f16.gguf","rel_path":"a/mmproj-f16.gguf","name":"mmproj-f16.gguf","size_bytes":1024,"is_mmproj":true}]}
        """;

        var scan = JsonSerializer.Deserialize<ModelsScanDto>(json, CoreClient.WireOptions)!;

        Assert.Equal("C:\\models", scan.Root);
        Assert.True(scan.Truncated);
        Assert.Equal(2, scan.Files.Count);
        Assert.Equal("a/Q4_K_M.gguf", scan.Files[0].RelPath);
        Assert.Equal("Q4_K_M.gguf", scan.Files[0].Name);
        Assert.Equal(2_500_000_000, scan.Files[0].SizeBytes);
        Assert.False(scan.Files[0].IsMmproj);
        Assert.Equal("a/mmproj-f16.gguf", scan.Files[1].RelPath);
        Assert.True(scan.Files[1].IsMmproj);
    }
}
