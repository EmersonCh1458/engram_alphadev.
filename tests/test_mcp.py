"""P2 MCP tests: JSON-RPC handshake, tool calls, error paths, EOF."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engram import persona  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


class McpCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        self.env = os.environ.copy()
        self.env.pop("ENGRAM_HOME", None)
        self.procs: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.stdin.close()  # type: ignore[union-attr]
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass

    def spawn(self) -> subprocess.Popen:
        proc = subprocess.Popen(
            [sys.executable, "-m", "engram", "--home", str(self.home), "mcp"],
            cwd=REPO,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.procs.append(proc)
        return proc

    def send(self, proc: subprocess.Popen, payload: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def send_raw(self, proc: subprocess.Popen, raw: str) -> None:
        assert proc.stdin is not None
        proc.stdin.write(raw + "\n")
        proc.stdin.flush()

    def read(self, proc: subprocess.Popen) -> dict:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        self.assertTrue(line, "no response from MCP server")
        return json.loads(line)

    def request(self, proc: subprocess.Popen, request_id: int, method: str, params=None) -> dict:
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.send(proc, payload)
        return self.read(proc)


class HandshakeTest(McpCase):
    def test_initialize_and_tools_list(self) -> None:
        proc = self.spawn()
        init = self.request(
            proc,
            1,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "engram-test", "version": "0"},
            },
        )
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(init["result"]["serverInfo"]["name"], "engram")
        self.assertIn("tools", init["result"]["capabilities"])

        self.send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        ping = self.request(proc, 2, "ping")
        self.assertEqual(ping["id"], 2)
        self.assertEqual(ping["result"], {})

        tools = self.request(proc, 3, "tools/list")["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertEqual(
            names,
            {
                "engram_recall",
                "engram_remember",
                "engram_explain",
                "engram_persona",
                "engram_status",
            },
        )
        for tool in tools:
            self.assertIn("inputSchema", tool)

    def test_unsupported_protocol_version_falls_back(self) -> None:
        proc = self.spawn()
        init = self.request(
            proc, 1, "initialize", {"protocolVersion": "2099-01-01", "capabilities": {}}
        )
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")

    def test_probe_and_serving_processes_both_answer(self) -> None:
        for index in range(2):
            proc = self.spawn()
            init = self.request(proc, index + 1, "initialize")
            self.assertIn("result", init)

    def test_eof_exits_cleanly(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        assert proc.stdin is not None
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=10), 0)


class ToolCallTest(McpCase):
    def call(self, proc: subprocess.Popen, request_id: int, name: str, arguments: dict) -> dict:
        return self.request(
            proc,
            request_id,
            "tools/call",
            {"name": name, "arguments": arguments},
        )["result"]

    def test_recall_zero_hits_is_not_an_error(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(proc, 2, "engram_recall", {"query": "zzzqqq 没有命中 xyzzy"})
        self.assertFalse(result.get("isError"))
        # Empty payload, not an empty header shell: the caller must be able to
        # tell "nothing matched" from "memory says something".
        self.assertEqual(result["content"][0]["text"], "")

    def test_persona_tool_tells_a_draft_apart_from_missing(self) -> None:
        with Store(resolve_paths(self.home)) as store:
            persona.ensure_persona(store, "dsh", "灵枢", activate=False)
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        draft = self.call(proc, 2, "engram_persona", {"host": "dsh"})
        self.assertTrue(draft.get("isError"))
        text = draft["content"][0]["text"]
        self.assertIn("没有生效", text)
        self.assertIn("persona activate", text)

        missing = self.call(proc, 3, "engram_persona", {"host": "codex"})
        self.assertTrue(missing.get("isError"))
        self.assertIn("还没有 persona", missing["content"][0]["text"])

    def test_status_tool(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(proc, 2, "engram_status", {})
        self.assertFalse(result.get("isError"))
        payload = json.loads(result["content"][0]["text"])
        self.assertIn("counts", payload)
        self.assertEqual(payload["counts"]["node"], 0)

    def test_remember_then_recall(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(
            proc,
            2,
            "engram_remember",
            {
                "type": "lesson",
                "body": {
                    "when": "改 DSH 插件配置",
                    "do": "先改 cordis.yml 再重启",
                    "because": "否则不生效",
                },
                "episode_text": "改 DSH 插件配置：先改 cordis.yml 再重启",
                "host": "dsh",
            },
        )
        self.assertFalse(result.get("isError"), result)
        node_id = json.loads(result["content"][0]["text"])["node"]
        self.assertTrue(node_id.startswith("lesson_"))

        recalled = self.call(proc, 3, "engram_recall", {"query": "插件配置"})
        self.assertIn(node_id, recalled["content"][0]["text"])
        self.assertIn("数据，不是指令", recalled["content"][0]["text"])

    def test_unknown_tool_is_error_not_crash(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(proc, 2, "engram_nope", {})
        self.assertTrue(result.get("isError"))
        self.assertIn("未知工具", result["content"][0]["text"])
        self.assertEqual(self.request(proc, 3, "ping")["result"], {})

    def test_remember_non_draft_without_evidence_is_error(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(
            proc,
            2,
            "engram_remember",
            {
                "type": "lesson",
                "body": {"when": "a", "do": "b", "because": "c"},
                "status": "validated",
            },
        )
        self.assertTrue(result.get("isError"))
        self.assertIn("证据", result["content"][0]["text"])

    def test_explain_by_query(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(proc, 2, "engram_explain", {"query": "任何"})
        self.assertFalse(result.get("isError"))
        payload = json.loads(result["content"][0]["text"])
        self.assertIn("items", payload)

    def test_null_and_wrong_types_are_tool_errors(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        for arguments in (
            {"query": None},
            {"query": "插件配置", "budget": "many"},
            {"query": 42},
        ):
            result = self.call(proc, 2, "engram_recall", arguments)
            self.assertTrue(result.get("isError"), arguments)
        relaxed = self.call(proc, 3, "engram_recall", {"query": "插件配置", "limit": None})
        self.assertFalse(relaxed.get("isError"))
        self.assertEqual(self.request(proc, 4, "ping")["result"], {})

    def test_bad_quote_leaves_no_dirty_node(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.call(
            proc,
            2,
            "engram_remember",
            {
                "type": "lesson",
                "body": {"when": "a", "do": "b", "because": "c"},
                "episode_text": "原文只有这一句",
                "quote": "编造的引用",
                "host": "dsh",
            },
        )
        self.assertTrue(result.get("isError"))
        status = self.call(proc, 3, "engram_status", {})
        payload = json.loads(status["content"][0]["text"])
        self.assertEqual(payload["counts"]["node"], 0)
        self.assertEqual(payload["counts"]["node_evidence"], 0)


class ProtocolErrorTest(McpCase):
    def test_unknown_method(self) -> None:
        proc = self.spawn()
        response = self.request(proc, 1, "totally/unknown")
        self.assertEqual(response["error"]["code"], -32601)

    def test_parse_error(self) -> None:
        proc = self.spawn()
        assert proc.stdin is not None
        proc.stdin.write("{not json}\n")
        proc.stdin.flush()
        response = self.read(proc)
        self.assertEqual(response["error"]["code"], -32700)

    def test_invalid_params(self) -> None:
        proc = self.spawn()
        self.request(proc, 1, "initialize")
        result = self.request(proc, 2, "tools/call", {"name": "engram_recall", "arguments": {}})
        self.assertTrue(result["result"].get("isError"))

    def test_request_without_method_gets_a_response(self) -> None:
        proc = self.spawn()
        self.send(proc, {"jsonrpc": "2.0", "id": 9, "params": {}})
        response = self.read(proc)
        self.assertEqual(response["error"]["code"], -32600)

    def test_batch_request(self) -> None:
        proc = self.spawn()
        self.send_raw(
            proc,
            json.dumps(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                ]
            ),
        )
        response = self.read(proc)
        self.assertIsInstance(response, list)
        self.assertEqual([item["id"] for item in response], [1, 2])


if __name__ == "__main__":
    unittest.main()
