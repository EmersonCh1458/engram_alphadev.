using System.Net;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Threading;
using Engram.App.Services;
using Engram.App.ViewModels;
using Engram.App.Views;
using Xunit;

namespace Engram.App.Tests;

/// <summary>Headless coverage for the M2-10 desktop residuals: stale detail and
/// explanation responses, the palette's hit-test modality, and the episode
/// reader's close/reset contract.</summary>
public sealed class M2DesktopResidualsTests
{
    [AvaloniaFact]
    public void StaleDetailResponseNeverOverwritesTheNewerSelection()
    {
        var slowStarted = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var slowGate = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        CancellationToken slowToken = default;
        var handler = new StubHttpHandler(async (request, ct) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            if (path == "/api/node/slow")
            {
                slowToken = ct;
                slowStarted.TrySetResult(true);
                // Deliberately ignore the token: the response arrives after the
                // selection moved on, which is exactly the stale write we guard.
                await slowGate.Task;
                return StubHttpHandler.Json(NodeJson("slow", "旧节点"));
            }
            if (path == "/api/node/fast")
            {
                return StubHttpHandler.Json(NodeJson("fast", "新节点"));
            }
            return new HttpResponseMessage(HttpStatusCode.NotFound);
        });
        var client = new CoreClient("http://stub", "token", handler);
        var vm = new MemoryViewModel();
        vm.Attach(client);

        try
        {
            vm.Selected = Row("slow");
            Assert.True(PumpUntil(() => slowStarted.Task.IsCompleted), "slow detail never started");

            vm.Selected = Row("fast");
            Assert.True(
                PumpUntil(() => vm.HasDetail && vm.DetailId == "fast"),
                $"new detail not applied: id={vm.DetailId} error={vm.DetailError}");
            Assert.Equal("新节点", vm.DetailTitle);
            Assert.True(PumpUntil(() => slowToken.IsCancellationRequested), "old request not cancelled");

            slowGate.SetResult(true);
            Assert.True(PumpUntil(() => !vm.IsDetailLoading), "detail load never settled");

            Assert.Equal("fast", vm.DetailId);
            Assert.Equal("新节点", vm.DetailTitle);
            Assert.True(vm.HasDetail);
        }
        finally
        {
            slowGate.TrySetResult(true);
            client.Dispose();
        }
    }

    [AvaloniaFact]
    public void StaleExplainResponseNeverOverwritesTheNewerRun()
    {
        var oldExplainStarted = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var oldExplainGate = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var explainCalls = 0;
        var handler = new StubHttpHandler(async (request, ct) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            if (path == "/api/recall")
            {
                return StubHttpHandler.Json(RecallJson());
            }
            if (path == "/api/explain")
            {
                // The first explanation belongs to the abandoned query; every
                // later one belongs to the query the user is now looking at.
                if (Interlocked.Increment(ref explainCalls) == 1)
                {
                    oldExplainStarted.TrySetResult(true);
                    await oldExplainGate.Task;
                    return StubHttpHandler.Json(ExplainJson("old-item"));
                }
                return StubHttpHandler.Json(ExplainJson("new-item"));
            }
            return new HttpResponseMessage(HttpStatusCode.NotFound);
        });
        var client = new CoreClient("http://stub", "token", handler);
        var vm = new RecallViewModel();
        vm.Attach(client);

        try
        {
            vm.Query = "旧问题";
            var oldRun = vm.RunAsync();
            Assert.True(PumpUntil(() => oldExplainStarted.Task.IsCompleted), "old explanation never started");

            vm.Query = "新问题";
            var newRun = vm.RunAsync();
            Assert.True(
                PumpUntil(() => vm.ExplainRows.Count > 0 && vm.ExplainRows[0].Id == "new-item"),
                "new explanation not applied");

            oldExplainGate.SetResult(true);
            Assert.True(PumpUntil(() => oldRun.IsCompleted && newRun.IsCompleted), "runs never settled");
            PumpUntil(() => !vm.IsExplaining);

            Assert.Single(vm.ExplainRows);
            Assert.Equal("new-item", vm.ExplainRows[0].Id);
            Assert.Contains("候选 2", vm.ExplainSummary);
        }
        finally
        {
            oldExplainGate.TrySetResult(true);
            client.Dispose();
        }
    }

    [AvaloniaFact]
    public void ClosingTheEpisodeReaderCancelsTheLoadAndClearsItsContent()
    {
        var started = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var gate = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        CancellationToken requestToken = default;
        var handler = new StubHttpHandler(async (request, ct) =>
        {
            requestToken = ct;
            started.TrySetResult(true);
            // Ignore cancellation: if Close only hid the panel, this response
            // would repopulate the reader after it was dismissed.
            await gate.Task;
            return StubHttpHandler.Json(EpisodeJson("ep_previous"));
        });
        var client = new CoreClient("http://stub", "token", handler);
        var reader = new EpisodeReaderViewModel();
        reader.Attach(client);
        var closed = false;
        reader.Closed += () => closed = true;

        try
        {
            var load = reader.OpenAsync("ep_previous", "\"quote\"");
            Assert.True(PumpUntil(() => started.Task.IsCompleted), "episode load never started");
            Assert.True(reader.IsLoading);
            Assert.Equal("ep_previous", reader.EpisodeId);

            reader.CloseCommand.Execute(null);

            Assert.True(closed);
            Assert.False(reader.IsLoading);
            Assert.Empty(reader.Lines);
            Assert.False(reader.HasLines);
            Assert.Equal("", reader.EpisodeId);
            Assert.Equal("", reader.EpisodeIdShort);
            Assert.Equal("", reader.Meta);
            Assert.Equal("", reader.Warning);
            Assert.Equal("", reader.Error);
            Assert.True(PumpUntil(() => requestToken.IsCancellationRequested), "request not cancelled");

            gate.SetResult(true);
            Assert.True(PumpUntil(() => load.IsCompleted), "dismissed load never completed");
            load.GetAwaiter().GetResult();
            Dispatcher.UIThread.RunJobs();

            Assert.Empty(reader.Lines);
            Assert.False(reader.HasLines);
            Assert.False(reader.IsLoading);
            Assert.Equal("", reader.EpisodeId);
            Assert.Equal("", reader.Meta);
        }
        finally
        {
            gate.TrySetResult(true);
            client.Dispose();
        }
    }

    [AvaloniaFact]
    public void PaletteOpenDisablesTheShellAndCloseRestoresIt()
    {
        var vm = new MainWindowViewModel();
        var window = new MainWindow { DataContext = vm, Width = 1360, Height = 860 };
        try
        {
            window.Show();
            Dispatcher.UIThread.RunJobs();
            var shell = window.FindControl<Grid>("ShellContent");
            var host = window.FindControl<Grid>("PaletteHost");
            Assert.NotNull(shell);
            Assert.NotNull(host);
            Assert.True(shell!.IsHitTestVisible);
            Assert.False(host!.IsVisible);

            vm.PaletteOpen = true;
            Dispatcher.UIThread.RunJobs();
            Assert.True(host.IsVisible);
            Assert.True(host.IsHitTestVisible);
            Assert.False(shell.IsHitTestVisible);

            window.KeyPress(Key.Escape, RawInputModifiers.None, PhysicalKey.Escape, null);
            Dispatcher.UIThread.RunJobs();
            Assert.False(vm.PaletteOpen);
            Assert.True(shell.IsHitTestVisible);
            Assert.False(host.IsHitTestVisible);
        }
        finally
        {
            window.Close();
        }
    }

    private static bool PumpUntil(Func<bool> condition, int timeoutMs = 3000)
    {
        var deadline = Environment.TickCount64 + timeoutMs;
        while (Environment.TickCount64 < deadline)
        {
            Dispatcher.UIThread.RunJobs();
            if (condition()) return true;
            Thread.Sleep(10);
        }
        Dispatcher.UIThread.RunJobs();
        return condition();
    }

    private static MemoryRow Row(string id) =>
        new(
            id,
            "decision",
            "active",
            "决策",
            Brushes.Transparent,
            Brushes.Transparent,
            id,
            "—",
            "刚刚");

    private static string NodeJson(string id, string title) =>
        $$"""{"node":{"id":"{{id}}","type":"decision","status":"active","title":"{{title}}","host":null,"project":null,"scope":null,"created_at":null,"updated_at":null,"body":{"k":"v"},"persona_mode":null,"content_hash":"hash-{{id}}"},"evidence":[],"edges_in":[],"edges_out":[],"allowed_statuses":[]}""";

    private static string EpisodeJson(string id) =>
        """{"episode_id":"__ID__","quote":null,"hit":false,"lines":[{"n":1,"value":{"text":"第一句"}}],"first_line":1,"total_lines":1,"truncated":false}"""
            .Replace("__ID__", id);

    private static string RecallJson() =>
        """{"query":"q","host":null,"text":"注入文本","tokens":10,"budget":800,"dropped":0,"anchor":false,"candidates":1,"candidates_truncated":false,"neighbors":0,"expansion_capped":false,"cards":[]}""";

    private static string ExplainJson(string itemId) =>
        $$"""{"query":"q","candidate_count":2,"candidates":2,"candidates_truncated":false,"neighbors":0,"expansion_capped":false,"items":[{"id":"{{itemId}}","type":"decision","status":"active","score":0.9,"lexical":0.5,"recency":0.4,"via":null,"evidence":[]}]}""";

    private sealed class StubHttpHandler(
        Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> responder)
        : HttpMessageHandler
    {
        public static HttpResponseMessage Json(string body) => new(HttpStatusCode.OK)
        {
            Content = new StringContent(body, Encoding.UTF8, "application/json"),
        };

        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken) => responder(request, cancellationToken);
    }
}
