using System.Net;
using System.Text;
using Engram.App.Models;
using Engram.App.Services;
using Xunit;

namespace Engram.App.Tests;

/// <summary>
/// `POST /api/models` answers one flat object (the state, `read_only`, and the
/// changed keys) — a shape the split DTO hid until a real save null-referenced.
/// These tests pin the wire bytes, not the DTO, so the app and the Python core
/// cannot drift apart again.
/// </summary>
public sealed class ModelsWireTests
{
    // Captured from `curl POST /api/models` against the real Core.
    private const string SaveResponse = """
        {
          "settings_path": "C:\\Users\\x\\.engram\\settings.json",
          "config_path": "C:\\engram\\p3b\\config.json",
          "available": true,
          "reason": "",
          "root": "C:\\models",
          "root_exists": true,
          "common_root": null,
          "server_exe": "C:\\llamacpp\\llama-server.exe",
          "server_exists": true,
          "roles": [
            {
              "name": "summarizer",
              "required": true,
              "path": "C:\\models\\lmstudio-community\\Qwen\\Qwen-Q4_K_M.gguf",
              "mmproj": "C:\\models\\lmstudio-community\\Qwen\\mmproj-Qwen.gguf",
              "source": "settings",
              "exists": true,
              "mmproj_exists": true,
              "size_bytes": 2582
            }
          ],
          "problems": [],
          "read_only": false,
          "changes": [
            {
              "key": "models.paths.summarizer.path",
              "before": null,
              "after": "lmstudio-community/Qwen/Qwen-Q4_K_M.gguf"
            }
          ]
        }
        """;

    private sealed class CannedHandler : HttpMessageHandler
    {
        private readonly string _body;

        public CannedHandler(string body)
        {
            _body = body;
        }

        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Calls++;
            Assert.Equal(HttpMethod.Post, request.Method);
            Assert.Equal("/api/models", request.RequestUri!.AbsolutePath);
            var response = new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(_body, Encoding.UTF8, "application/json"),
            };
            return Task.FromResult(response);
        }
    }

    [Fact]
    public async Task SaveReadsTheFlatEnvelopeFromTheWire()
    {
        var handler = new CannedHandler(SaveResponse);
        var client = new CoreClient("http://127.0.0.1:1", "test-token", handler);

        var result = await client.SaveModelsAsync(
            """{"root":"C:\\models"}""", TestContext.Current.CancellationToken);

        Assert.Equal(1, handler.Calls);
        Assert.NotNull(result.State);
        Assert.Equal("C:\\models", result.State.Root);
        Assert.True(result.State.Available);
        Assert.Single(result.State.Roles);
        Assert.Equal("summarizer", result.State.Roles[0].Name);
        Assert.Equal("settings", result.State.Roles[0].Source);
        Assert.Single(result.Changes);
        Assert.Equal("models.paths.summarizer.path", result.Changes[0].Key);
        Assert.False(result.ReadOnly);
    }

    [Fact]
    public void SaveResultWithoutChangesIsStillAParsedState()
    {
        const string flat = """
            {
              "settings_path": "C:\\Users\\x\\.engram\\settings.json",
              "config_path": "C:\\engram\\p3b\\config.json",
              "available": true,
              "reason": "",
              "root": "C:\\models",
              "root_exists": true,
              "common_root": null,
              "server_exe": null,
              "server_exists": false,
              "roles": [],
              "problems": [],
              "read_only": false,
              "changes": []
            }
            """;

        using var document = System.Text.Json.JsonDocument.Parse(flat);
        var result = CoreClient.ParseSaveResult(document.RootElement);

        Assert.Empty(result.Changes);
        Assert.Equal("C:\\models", result.State.Root);
    }
}
