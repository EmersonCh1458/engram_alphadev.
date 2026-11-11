"""Console HTTP surface: routing, auth, pagination, provenance, read-only mode.

The tests boot the real stdlib server on an ephemeral port against a temp home;
nothing here shells out to a browser.
"""

from __future__ import annotations

import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import serve  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402

TOKEN = "test-token"


def call(server, method: str, path: str, body=None, token: str | None = None) -> tuple[int, dict]:
    url = f"http://127.0.0.1:{server.port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header(serve.TOKEN_HEADER, token)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = response.read()
            return response.status, json.loads(payload or b"{}")
    except urllib.error.HTTPError as error:
        payload = error.read()
        try:
            return error.code, json.loads(payload or b"{}")
        except ValueError:
            return error.code, {"raw": payload.decode("utf-8", "replace")}


class ConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        cls.paths = resolve_paths(cls.home)
        with Store(cls.paths) as store:
            cls.episode = store.episodes.put_text(
                json.dumps({"kind": "note", "text": "改完插件配置必须重启 DSH"}, ensure_ascii=False) + "\n"
            )
            cls.claim_a = store.add_node(
                "claim", {"subject": "agent", "predicate": "kind", "object": "o1"},
                host="dsh", status="draft",
            )
            store.add_evidence(cls.claim_a, cls.episode, "改完插件配置必须重启 DSH")
            store.set_status(cls.claim_a, "current")
            cls.claim_b = store.add_node(
                "claim", {"subject": "agent", "predicate": "kind", "object": "o2"},
                host="dsh", status="draft",
            )
            store.add_evidence(cls.claim_b, cls.episode, "改完插件配置必须重启 DSH")
            store.set_status(cls.claim_b, "current")
            store.add_edge(cls.claim_b, "contradicts", cls.claim_a)
        cls.server = serve.ConsoleServer(("127.0.0.1", 0), cls.paths, token=TOKEN)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def test_health(self) -> None:
        status, payload = call(self.server, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["stats"]["counts"]["node"], 2)
        self.assertFalse(payload["read_only"])

    def test_nodes_pagination_and_search(self) -> None:
        status, payload = call(self.server, "GET", "/api/nodes?limit=1&offset=0")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["items"]), 1)
        self.assertTrue(payload["has_more"])
        status, payload = call(self.server, "GET", "/api/nodes?limit=1&offset=1")
        self.assertEqual(len(payload["items"]), 1)
        self.assertFalse(payload["has_more"])
        status, payload = call(self.server, "GET", "/api/nodes?q=agent&type=claim")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mode"], "search")
        self.assertEqual(payload["total"], 2)

    def test_node_detail_has_provenance_and_statuses(self) -> None:
        status, payload = call(self.server, "GET", f"/api/node/{self.claim_a}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["node"]["id"], self.claim_a)
        self.assertEqual(payload["evidence"][0]["episode_id"], self.episode)
        self.assertIn("current", payload["allowed_statuses"])
        self.assertEqual(payload["edges_in"][0]["src"], self.claim_b)

    def test_unknown_node_is_404_not_500(self) -> None:
        status, payload = call(self.server, "GET", "/api/node/claim_missing")
        self.assertEqual(status, 404)
        self.assertIn("不存在", payload["error"])

    def test_unknown_run_is_404(self) -> None:
        status, payload = call(self.server, "GET", "/api/sleep/sleep_missing")
        self.assertEqual(status, 404)
        self.assertIn("不存在", payload["error"])

    def test_unknown_episode_is_404_like_an_unknown_node(self) -> None:
        # A well-formed but absent episode is a missing resource, not a bad
        # request: the console shows "找不到" for 404 and "出错了" for 400.
        status, payload = call(self.server, "GET", "/api/episode/ep_0000000000000000")
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "not_found")
        self.assertIn("不存在", payload["error"])

    def test_facets_endpoint(self) -> None:
        status, payload = call(self.server, "GET", "/api/facets")
        self.assertEqual(status, 200)
        self.assertEqual(payload["facets"]["types"], ["claim"])
        self.assertIn("dsh", payload["facets"]["hosts"])

    def test_hosts_matrix_is_read_only(self) -> None:
        status, payload = call(self.server, "GET", "/api/hosts")
        self.assertEqual(status, 200)
        rows = {row["host"]: row for row in payload["hosts"]}
        self.assertEqual(rows["dsh"]["maturity"], "verified")
        self.assertEqual(rows["dsh"]["mcp"]["format"], "yaml")
        self.assertFalse(rows["dsh"]["installed"])  # temp home has no install.json
        self.assertIn("engram install --host dsh", rows["dsh"]["command"])
        self.assertIsNone(rows["hermes"]["md"])

    def test_episode_returns_highlight_target(self) -> None:
        query = urllib.parse.urlencode({"quote": "重启"})
        status, payload = call(self.server, "GET", f"/api/episode/{self.episode}?{query}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["hit"])
        self.assertEqual(payload["lines"][0]["n"], 1)

    def test_episode_rejects_non_episode_id(self) -> None:
        status, _ = call(self.server, "GET", "/api/episode/../../etc/passwd")
        self.assertIn(status, (400, 404))

    def test_rejected_write_closes_the_connection(self) -> None:
        # The body was never read, so the socket must not be reused: otherwise
        # the next keep-alive request line is parsed out of the leftover JSON.
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        connection.request(
            "POST",
            f"/api/node/{self.claim_a}/status",
            body=json.dumps({"status": "draft"}),
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        response.read()
        self.assertEqual(response.status, 401)
        self.assertEqual((response.getheader("Connection") or "").lower(), "close")
        connection.close()

    def test_write_requires_token(self) -> None:
        status, payload = call(self.server, "POST", f"/api/node/{self.claim_a}/status", {"status": "draft"})
        self.assertEqual(status, 401)
        self.assertEqual(payload["code"], "bad_token")
        with Store(self.paths) as store:
            self.assertEqual(store.require_node(self.claim_a)["status"], "current")

    def test_write_with_token_changes_state(self) -> None:
        status, payload = call(
            self.server, "POST", f"/api/node/{self.claim_b}/status",
            {"status": "draft", "reason": "console test"}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "draft")
        with Store(self.paths) as store:
            self.assertEqual(store.require_node(self.claim_b)["status"], "draft")
        # Put it back so later tests see the seeded contradiction state.
        with Store(self.paths) as store:
            store.set_status(self.claim_b, "current")

    def test_forget_needs_confirmation_for_purge(self) -> None:
        status, payload = call(
            self.server, "POST", f"/api/node/{self.claim_a}/forget",
            {"purge": True, "confirm": False}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "needs_confirmation")
        self.assertEqual(payload["impact"]["node"], self.claim_a)
        with Store(self.paths) as store:
            self.assertIsNotNone(store.get_node(self.claim_a))

    def test_publish_plan_requires_token(self) -> None:
        # Reading a publish target returns that file's bytes; the token is the
        # boundary, not the browser's same-origin policy.
        status, payload = call(
            self.server, "GET", "/api/publish/plan?host=dsh&target=C:/Windows/win.ini"
        )
        self.assertEqual(status, 401)
        self.assertEqual(payload["code"], "bad_token")

    def test_foreign_host_header_is_rejected(self) -> None:
        # DNS rebinding sends a non-loopback Host to a 127.0.0.1 socket.
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        connection.request("GET", "/api/health", headers={"Host": "evil.example"})
        response = connection.getresponse()
        body = response.read()
        connection.close()
        self.assertEqual(response.status, 403)
        self.assertIn(b"bad_host", body)

    def test_cross_site_origin_is_rejected_for_token_routes(self) -> None:
        url = f"http://127.0.0.1:{self.server.port}/api/publish/plan?host=dsh"
        request = urllib.request.Request(url, method="GET")
        request.add_header(serve.TOKEN_HEADER, TOKEN)
        request.add_header("Origin", "https://evil.example")
        try:
            urllib.request.urlopen(request, timeout=10)
            self.fail("expected 403")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 403)

    def test_soft_forget_needs_confirmation(self) -> None:
        with Store(self.paths) as store:
            node = store.add_node(
                "claim", {"subject": "soft", "predicate": "p", "object": "o"},
                host="dsh", status="draft",
            )
            store.add_evidence(node, self.episode, "改完插件配置必须重启 DSH")
            store.set_status(node, "current")
        status, payload = call(
            self.server, "POST", f"/api/node/{node}/forget",
            {"purge": False, "confirm": False}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "needs_confirmation")
        self.assertFalse(payload["purge"])
        self.assertIn("impact", payload)
        with Store(self.paths) as store:
            self.assertEqual(store.require_node(node)["status"], "current")
        status, payload = call(
            self.server, "POST", f"/api/node/{node}/forget",
            {"purge": False, "confirm": True}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        with Store(self.paths) as store:
            self.assertNotEqual(store.require_node(node)["status"], "current")

    def test_flow_dump_keeps_the_hand_written_style(self) -> None:
        # Saving the current flow must not churn the file: short lists stay
        # inline, so a canvas save only shows the real edit in a diff.
        repo_flow = Path(__file__).resolve().parents[1] / "p3b" / "flow.json"
        raw = repo_flow.read_text(encoding="utf-8")
        self.assertEqual(serve._dump_flow(json.loads(raw)), raw)

    def test_flow_dump_roundtrips_awkward_values(self) -> None:
        payload = {
            "version": 1,
            "nodes": [
                {"id": "a", "kind": "tag", "note": ["x,y", "z]"], "pos": [1, 2]},
                {"id": "b", "kind": "tag", "nested": {"deep": [1, 2, 3]}},
            ],
        }
        text = serve._dump_flow(payload)
        self.assertEqual(json.loads(text), payload)
        self.assertIn('["x,y", "z]"]', text)

    def test_corrupt_flow_is_reported_not_silently_emptied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "flow.json"
            target.write_text("{not json", encoding="utf-8")
            with mock.patch("engram.flow.default_path", return_value=target):
                status, payload = call(self.server, "GET", "/api/flow")
                self.assertEqual(status, 400)
                self.assertIn("JSON", payload["error"])
                valid = {"version": 1, "nodes": [{"id": "decay", "kind": "decay"}]}
                status, payload = call(
                    self.server, "POST", "/api/flow", {"flow": valid}, token=TOKEN
                )
                self.assertEqual(status, 409)
                self.assertEqual(payload["code"], "flow_corrupt")
                self.assertEqual(target.read_text(encoding="utf-8"), "{not json")

    def test_flow_endpoints_use_the_repo_file(self) -> None:
        flow = {"version": 1, "nodes": [
            {"id": "decay", "kind": "decay", "pos": [0, 0]},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "flow.json"
            target.write_text(
                '{"version":1,"nodes":[{"id":"decay","kind":"decay","pos":[0,0]}]}',
                encoding="utf-8",
            )
            canvas = Path(tmp) / "canvas"
            with mock.patch("engram.flow.default_path", return_value=target), \
                 mock.patch.object(serve, "CANVAS_DIR", canvas):
                status, payload = call(self.server, "GET", "/api/flow")
                self.assertEqual(status, 200)
                self.assertTrue(payload["ok"])
                status, payload = call(
                    self.server, "POST", "/api/flow",
                    {"flow": {"version": 1, "nodes": [{"id": "x", "kind": "not-a-kind"}]}},
                    token=TOKEN,
                )
                self.assertEqual(status, 200)
                self.assertFalse(payload["ok"])
                self.assertFalse(payload["written"])
                status, payload = call(self.server, "POST", "/api/flow", {"flow": flow}, token=TOKEN)
                self.assertEqual(status, 200)
                self.assertTrue(payload["written"])
                self.assertEqual(json.loads(target.read_text(encoding="utf-8")), flow)

    def test_static_index_injects_token(self) -> None:
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.port}/")
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
            html = response.read().decode("utf-8")
        self.assertIn(f'content="{TOKEN}"', html)
        self.assertNotIn("__ENGRAM_TOKEN__", html)

    def test_static_html_responses_deny_framing(self) -> None:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.server.port}/", timeout=10
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY")
            self.assertIn(
                "frame-ancestors 'none'", response.getheader("Content-Security-Policy") or ""
            )
            html = response.read().decode("utf-8")
        # The page's own meta CSP must stay intact: the header only adds
        # frame-ancestors, it does not replace the document policy.
        self.assertIn('http-equiv="Content-Security-Policy"', html)

    def test_static_flow_canvas_may_be_framed(self) -> None:
        # The console embeds the canvas via <iframe src="/flow/">; same-origin
        # framing is the only allowed case, everything else stays DENY.
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.server.port}/flow/", timeout=10
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("X-Frame-Options"), "SAMEORIGIN")
            self.assertIn(
                "frame-ancestors 'self'", response.getheader("Content-Security-Policy") or ""
            )
            html = response.read().decode("utf-8")
        self.assertNotIn("__ENGRAM_TOKEN__", html)

    def test_static_path_traversal_is_rejected(self) -> None:
        status, _ = call(self.server, "GET", "/css/../../engram/serve.py")
        self.assertEqual(status, 404)

    def test_unknown_api_and_method(self) -> None:
        status, _ = call(self.server, "GET", "/api/nope")
        self.assertEqual(status, 404)
        status, _ = call(self.server, "PUT", "/api/health")
        self.assertEqual(status, 405)

    def test_malformed_json_is_400(self) -> None:
        url = f"http://127.0.0.1:{self.server.port}/api/node/claim_a/status"
        request = urllib.request.Request(url, data=b"{not json", method="POST")
        request.add_header("Content-Type", "application/json")
        request.add_header(serve.TOKEN_HEADER, TOKEN)
        try:
            urllib.request.urlopen(request, timeout=10)
            self.fail("expected 400")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 400)


def raw_exchange(port: int, payload: bytes, timeout: float = 10.0) -> tuple[int, bytes]:
    """Send one raw request and read the response until the server closes."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(payload)
        chunks = []
        while True:
            piece = sock.recv(65536)
            if not piece:
                break
            chunks.append(piece)
    raw = b"".join(chunks)
    head, _, body = raw.partition(b"\r\n\r\n")
    status = int(head.split(b"\r\n", 1)[0].split()[1])
    return status, body


    def test_index_injects_the_saved_theme(self) -> None:
        def fetch_index() -> str:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{self.server.port}/", timeout=10
            ) as response:
                return response.read().decode("utf-8")

        self.assertIn('data-theme="dark"', fetch_index())
        status, payload = call(
            self.server,
            "POST",
            "/api/settings",
            {"settings": {"appearance": {"theme": "light"}}},
            token=TOKEN,
        )
        self.assertEqual(200, status, payload)
        html = fetch_index()
        self.assertIn('data-theme="light"', html)
        self.assertNotIn("__ENGRAM_THEME__", html)
        self.assertNotIn("__ENGRAM_TOKEN__", html)


class HttpEdgeTest(unittest.TestCase):
    """M2-08: malformed/edge requests must fail cleanly, not desync or leak."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        cls.paths = resolve_paths(cls.home)
        with Store(cls.paths) as store:
            store.episodes.put_text(
                json.dumps({"text": "边界测试"}, ensure_ascii=False) + "\n"
            )
        cls.server = serve.ConsoleServer(("127.0.0.1", 0), cls.paths, token=TOKEN)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def test_empty_host_header_is_rejected(self) -> None:
        # Only a *mismatched* Host was rejected before, so `Host: ` bypassed the
        # DNS-rebinding guard entirely.
        status, body = raw_exchange(
            self.server.port,
            b"GET /api/health HTTP/1.1\r\nHost: \r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(status, 403)
        self.assertIn(b"bad_host", body)

    def test_missing_host_header_is_rejected(self) -> None:
        status, body = raw_exchange(
            self.server.port, b"GET /api/health HTTP/1.0\r\n\r\n"
        )
        self.assertEqual(status, 403)
        self.assertIn(b"bad_host", body)

    def test_non_numeric_content_length_is_400(self) -> None:
        host = f"127.0.0.1:{self.server.port}".encode()
        status, body = raw_exchange(
            self.server.port,
            b"POST /api/persona/preview HTTP/1.1\r\nHost: " + host
            + b"\r\nContent-Length: nope\r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(status, 400)
        self.assertIn(b"bad_content_length", body)

    def test_405_drains_the_body_and_keeps_the_connection(self) -> None:
        # The 405 used to answer with the request body still unread: the next
        # keep-alive request on that socket was parsed out of the leftover
        # bytes. Draining makes the connection reusable instead of closing it.
        host = f"127.0.0.1:{self.server.port}".encode()
        payload = (
            b"PUT /api/health HTTP/1.1\r\nHost: " + host
            + b"\r\nContent-Length: 5\r\n\r\nhello"
            + b"GET /api/health HTTP/1.1\r\nHost: " + host
            + b"\r\nConnection: close\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=10) as sock:
            sock.sendall(payload)
            chunks = []
            while True:
                piece = sock.recv(65536)
                if not piece:
                    break
                chunks.append(piece)
        raw = b"".join(chunks)
        self.assertIn(b"HTTP/1.1 405", raw)
        self.assertIn(b"HTTP/1.1 200", raw)
        # No "bad request" parse error from the leftover payload.
        self.assertNotIn(b"Bad request version", raw)

    def test_503_does_not_leak_the_sqlite_path(self) -> None:
        boom = sqlite3.OperationalError(
            f"unable to open database file: {self.paths.db}"
        )
        with mock.patch.object(serve, "Store", side_effect=boom):
            status, payload = call(self.server, "GET", "/api/health")
        self.assertEqual(status, 503)
        self.assertEqual(payload["code"], "db_busy")
        encoded = json.dumps(payload)
        self.assertNotIn(str(self.paths.db), encoded)
        self.assertNotIn("engram.db", encoded)


class TokenEscapeTest(unittest.TestCase):
    def test_custom_token_is_html_escaped_but_still_authenticates(self) -> None:
        # A hand-supplied token must not break out of the meta attribute, while
        # the DOM (and therefore the header) still carries the raw value.
        nasty = 'a"b<c&d'
        with tempfile.TemporaryDirectory() as tmp:
            paths = resolve_paths(Path(tmp) / "home")
            with Store(paths):
                pass
            server = serve.ConsoleServer(("127.0.0.1", 0), paths, token=nasty)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                request = urllib.request.Request(f"http://127.0.0.1:{server.port}/")
                with urllib.request.urlopen(request, timeout=10) as response:
                    html = response.read().decode("utf-8")
                self.assertIn("a&quot;b&lt;c&amp;d", html)
                self.assertNotIn(nasty, html)
                status, payload = call(server, "POST", "/api/pool/tags", {"items": []}, token=nasty)
                # The body is invalid (empty batch), but the token was accepted:
                # the request must fail on content, not on authentication.
                self.assertNotEqual(status, 401)
                self.assertNotEqual(payload.get("code"), "bad_token")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


class ReadOnlyConsoleTest(unittest.TestCase):
    def test_read_only_rejects_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = resolve_paths(Path(tmp) / "home")
            with Store(paths):
                pass
            server = serve.ConsoleServer(("127.0.0.1", 0), paths, token=TOKEN, read_only=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                status, payload = call(server, "GET", "/api/health")
                self.assertEqual(status, 200)
                self.assertTrue(payload["read_only"])
                status, payload = call(server, "POST", "/api/pool/tags", {"items": []}, token=TOKEN)
                self.assertEqual(status, 403)
                self.assertEqual(payload["code"], "read_only")
                # Verification and publish preview only read a target: they stay
                # available in read-only mode (they must not fail as read_only).
                status, payload = call(server, "POST", "/api/publish/verify", {"host": "dsh"}, token=TOKEN)
                self.assertNotEqual(payload.get("code"), "read_only")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


class EffectiveReadOnlyTest(unittest.TestCase):
    """`advanced.read_only` applies live; `--read-only` stays a hard override."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = resolve_paths(Path(self.tmp.name) / "home")
        with Store(self.paths):
            pass

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _server(self, **kwargs) -> serve.ConsoleServer:
        server = serve.ConsoleServer(("127.0.0.1", 0), self.paths, token=TOKEN, **kwargs)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def _set_read_only(self, server, value: bool) -> tuple[int, dict]:
        return call(
            server,
            "POST",
            "/api/settings",
            {"settings": {"advanced": {"read_only": value}}},
            token=TOKEN,
        )

    def test_settings_toggle_applies_without_restart(self) -> None:
        server = self._server()
        status, core = call(server, "GET", "/api/core")
        self.assertEqual(status, 200)
        self.assertFalse(core["read_only"])

        status, _ = self._set_read_only(server, True)
        self.assertEqual(status, 200)
        status, core = call(server, "GET", "/api/core")
        self.assertTrue(core["read_only"])

        status, payload = call(server, "POST", "/api/pool/tags", {"items": []}, token=TOKEN)
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "read_only")

        # The settings save is the one write that must keep working, otherwise
        # the person could never turn read-only off again.
        status, _ = self._set_read_only(server, False)
        self.assertEqual(status, 200)
        status, core = call(server, "GET", "/api/core")
        self.assertFalse(core["read_only"])
        status, payload = call(server, "POST", "/api/pool/tags", {"items": []}, token=TOKEN)
        self.assertNotEqual(payload.get("code"), "read_only")

    def test_cli_flag_is_a_hard_override(self) -> None:
        server = self._server(read_only=True)
        # Settings say writable; the flag still wins.
        status, _ = self._set_read_only(server, False)
        self.assertEqual(status, 200)
        status, core = call(server, "GET", "/api/core")
        self.assertTrue(core["read_only"])
        status, payload = call(server, "POST", "/api/pool/tags", {"items": []}, token=TOKEN)
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "read_only")


class CoreApiTest(unittest.TestCase):
    """The native app's contract: identity, settings, events, install/doctor."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = resolve_paths(Path(self.tmp.name) / "home")
        with Store(self.paths) as store:
            store.add_node("claim", {"subject": "a", "predicate": "b", "object": "c"}, host="dsh")
        self.server = serve.ConsoleServer(("127.0.0.1", 0), self.paths, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def test_core_identity(self) -> None:
        status, payload = call(self.server, "GET", "/api/core")
        self.assertEqual(status, 200)
        self.assertEqual(payload["api_version"], serve.API_VERSION)
        self.assertEqual(payload["counts"]["node"], 1)
        self.assertEqual(payload["port"], self.server.port)
        self.assertTrue(payload["settings_path"].endswith("settings.json"))

    def test_settings_roundtrip(self) -> None:
        status, payload = call(self.server, "GET", "/api/settings")
        self.assertEqual(status, 200)
        self.assertEqual(payload["settings"]["recall"]["budget"], 800)
        # Write requires the token.
        status, payload = call(
            self.server, "POST", "/api/settings", {"settings": {"recall": {"budget": 1200}}}
        )
        self.assertEqual(status, 401)
        status, payload = call(
            self.server, "POST", "/api/settings", {"settings": {"recall": {"budget": 1200}}}, token=TOKEN
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["saved"])
        self.assertIn(("recall.budget", 800, 1200), [(c["key"], c["before"], c["after"]) for c in payload["changes"]])
        saved = json.loads((self.paths.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["recall"]["budget"], 1200)
        status, payload = call(self.server, "GET", "/api/settings")
        self.assertEqual(payload["settings"]["recall"]["budget"], 1200)

    def test_settings_rejects_invalid(self) -> None:
        status, payload = call(
            self.server, "POST", "/api/settings", {"settings": {"recall": {"budget": 5}}}, token=TOKEN
        )
        self.assertEqual(status, 400)
        self.assertIn("400", str(status))

    def test_settings_save_merges_partial_documents(self) -> None:
        status, _ = call(
            self.server, "POST", "/api/settings",
            {"settings": {
                "recall": {"limit": 7},
                "advanced": {"read_only": True},
                "publish": {"default_target": "dsh"},
            }},
            token=TOKEN,
        )
        self.assertEqual(status, 200)
        # A partial save (the desktop app sends only what changed) must not
        # reset the omitted sections to DEFAULTS.
        status, payload = call(
            self.server, "POST", "/api/settings",
            {"settings": {"appearance": {"motion": "reduced"}}},
            token=TOKEN,
        )
        self.assertEqual(status, 200)
        saved = json.loads((self.paths.home / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["appearance"]["motion"], "reduced")
        self.assertEqual(saved["recall"]["limit"], 7)
        self.assertEqual(saved["recall"]["budget"], 800)
        self.assertTrue(saved["advanced"]["read_only"])
        self.assertEqual(saved["publish"]["default_target"], "dsh")

    def test_install_unknown_host(self) -> None:
        status, payload = call(self.server, "POST", "/api/install", {"host": "nope"}, token=TOKEN)
        self.assertEqual(status, 400)
        self.assertIn("未知宿主", payload["error"])

    def test_doctor_returns_checks(self) -> None:
        status, payload = call(self.server, "POST", "/api/doctor", {"host": "hermes"}, token=TOKEN)
        self.assertEqual(status, 200)
        self.assertTrue(any(check["id"] == "host" for check in payload["checks"]))
        # Doctor needs the token but works in read-only mode (it only reads).
        status, payload = call(self.server, "POST", "/api/doctor", {"host": "hermes"})
        self.assertEqual(status, 401)

    def test_events_stream_starts_and_pushes(self) -> None:
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        connection.request("GET", "/api/events")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type").split(";")[0], "text/event-stream")
        first = response.fp.readline()
        self.assertIn(b"retry:", first)
        # Drain the blank line + connected comment before the first event.
        self.server.publish({"type": "settings", "changes": []})
        chunks = []
        for _ in range(10):
            line = response.fp.readline()
            if not line:
                break
            chunks.append(line)
            joined = b"".join(chunks)
            if b"event: settings" in joined and b"data:" in joined:
                break
        joined = b"".join(chunks)
        self.assertIn(b"event: settings", joined)
        self.assertIn(b"data:", joined)
        connection.close()


class PersonaAuthorTest(unittest.TestCase):
    """Console authoring: create lands as a draft, activate is the user's step."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        cls.paths = resolve_paths(cls.home)
        cls.server = serve.ConsoleServer(("127.0.0.1", 0), cls.paths, token=TOKEN)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    # Each test owns its host: "one persona per host" is the product rule, so
    # tests must not compete for the same host either.
    def test_create_requires_token_and_writes_nothing(self) -> None:
        status, payload = call(self.server, "POST", "/api/persona", {"host": "cursor", "name": "灵枢"})
        self.assertEqual(status, 401)
        self.assertEqual(payload["code"], "bad_token")
        with Store(self.paths) as store:
            self.assertEqual(store.list_nodes(node_type="persona", host="cursor"), [])

    def test_create_edit_activate_roundtrip(self) -> None:
        status, created = call(
            self.server, "POST", "/api/persona",
            {"host": "dsh", "name": "灵枢", "role": "助手"}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(created["status"], "draft")

        # A draft is visible to the author but never rendered into a prompt.
        status, listing = call(self.server, "GET", "/api/persona")
        self.assertEqual(status, 200)
        row = listing["personas"][0]
        self.assertEqual(row["status"], "draft")
        self.assertIn("没有生效", row.get("error", ""))
        # The invariant is "a draft is never rendered", not the wording of the
        # message: assert the absence of the render surface itself.
        self.assertNotIn("rendered", row)
        self.assertNotIn("version", row)

        body = {
            "identity": {"name": "灵枢", "role": "审稿人"},
            "voice": {"tone": "direct", "language": "zh", "verbosity": "concise"},
            "working_style": {"autonomy": "confirm", "verification": "verify", "plan_first": True},
            "values": ["先给证据"],
            "boundaries": ["不改用户仓库以外的文件"],
        }
        status, edited = call(
            self.server, "POST", "/api/persona/dsh", {"body": body, "reason": "console test"}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(edited["version"], 2)

        status, activated = call(self.server, "POST", "/api/persona/dsh/activate", {}, token=TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(activated["status"], "active")

        status, listing = call(self.server, "GET", "/api/persona")
        row = listing["personas"][0]
        self.assertNotIn("error", row)
        self.assertEqual(row["status"], "active")
        self.assertIn("审稿人", row["rendered"])
        self.assertIn("先给证据", row["rendered"])
        self.assertEqual(row["version"], activated["version"])

    def test_retire_and_restore_roundtrip(self) -> None:
        call(self.server, "POST", "/api/persona", {"host": "cursor", "name": "灵枢"}, token=TOKEN)
        call(self.server, "POST", "/api/persona/cursor/activate", {}, token=TOKEN)

        status, retired = call(
            self.server, "POST", "/api/persona/cursor/retire", {"reason": "test"}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(retired["status"], "deprecated")

        status, listing = call(self.server, "GET", "/api/persona")
        row = next(item for item in listing["personas"] if item.get("host") == "cursor")
        self.assertEqual(row["status"], "deprecated")
        self.assertNotIn("rendered", row)          # a retired persona renders nothing
        self.assertIn("没有生效", row.get("error", ""))

        status, restored = call(self.server, "POST", "/api/persona/cursor/restore", {}, token=TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(restored["status"], "draft")

        status, listing = call(self.server, "GET", "/api/persona")
        row = next(item for item in listing["personas"] if item.get("host") == "cursor")
        self.assertEqual(row["status"], "draft")

    def test_preview_renders_without_saving(self) -> None:
        status, preview = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "mimo", "mode": "work", "body": {
                "identity": {"name": "灵枢", "role": "审稿人"},
                "voice": {"tone": "direct", "language": "zh", "verbosity": "concise"},
                "working_style": {"autonomy": "confirm", "verification": "verify", "plan_first": True},
                "values": ["先给证据"], "boundaries": ["不碰用户仓库以外的文件"],
            }},
        )
        self.assertEqual(status, 200)
        self.assertTrue(preview["preview"])
        self.assertIn("name=灵枢", preview["text"])
        self.assertIn("先给证据", preview["text"])
        self.assertGreater(preview["tokens"], 0)
        # Preview must not create a persona row for the previewed host.
        status, listing = call(self.server, "GET", "/api/persona")
        self.assertFalse([row for row in listing["personas"] if row.get("host") == "mimo"])

    def test_preview_rejects_a_body_the_save_would_reject(self) -> None:
        status, payload = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "dsh", "body": {"identity": {"name": "", "role": "x"}}},
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "engram_error")
        self.assertIn("identity.name", payload["error"])

    def _preview_body(self, *, values: list[str] | None = None) -> dict:
        return {
            "identity": {"name": "灵枢", "role": "审稿人"},
            "voice": {"tone": "direct", "language": "zh", "verbosity": "concise"},
            "working_style": {"autonomy": "confirm", "verification": "verify", "plan_first": True},
            "values": values or ["先给证据"],
            "boundaries": ["不碰用户仓库以外的文件"],
        }

    def test_preview_is_byte_identical_to_the_save_it_predicts(self) -> None:
        """Preview is "what will be saved": v1 on a fresh host, v2 after a draft."""
        body = self._preview_body()
        # Fresh host: the save would consume v1.
        status, preview = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "hermes", "mode": "roleplay", "body": body},
        )
        self.assertEqual(status, 200)
        self.assertEqual(preview["version"], 1)
        self.assertEqual(preview["text"].count("· v1 ·"), 1)
        self.assertNotIn("roleplay", preview["text"].split("\n", 1)[0])

        status, created = call(
            self.server, "POST", "/api/persona",
            {"host": "hermes", "name": "灵枢", "role": "审稿人", "body": body},
            token=TOKEN,
        )
        self.assertEqual(status, 200)
        with Store(self.paths) as store:
            saved_v1 = store.persona_version(created["id"], 1)["rendered"]
        self.assertEqual(preview["text"], saved_v1)

        edited = self._preview_body(values=["先给证据", "再给反例"])
        status, preview2 = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "hermes", "body": edited},
        )
        self.assertEqual(status, 200)
        self.assertEqual(preview2["version"], 2)
        status, saved = call(
            self.server, "POST", "/api/persona/hermes", {"body": edited, "reason": "test"}, token=TOKEN,
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved["version"], 2)
        with Store(self.paths) as store:
            saved_v2 = store.persona_version(created["id"], 2)["rendered"]
        self.assertEqual(preview2["text"], saved_v2)

    def test_preview_of_roleplay_without_overlay_fails_like_the_save(self) -> None:
        status, created = call(
            self.server, "POST", "/api/persona",
            {"host": "gemini-cli", "name": "灵枢", "role": "审稿人", "body": self._preview_body()},
            token=TOKEN,
        )
        self.assertEqual(status, 200)
        # Mode is normally set through persona.set_mode, which refuses roleplay
        # without an overlay; set the stored mode directly to exercise preview.
        with Store(self.paths) as store:
            store.set_persona_mode(created["id"], "roleplay")
            before_versions = len(store.persona_versions(created["id"]))
            before_latest = store.latest_persona_version(created["id"])["version"]

        expected = (
            "roleplay 模式需要先 apply 扮演层："
            "engram persona overlay apply --host <host> --overlay <id>"
        )
        status, payload = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "gemini-cli", "mode": "work", "body": self._preview_body()},
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "engram_error")
        self.assertEqual(payload["error"], expected)

        status, saved = call(
            self.server, "POST", "/api/persona/gemini-cli",
            {"body": self._preview_body(values=["别的价值"]), "reason": "test"}, token=TOKEN,
        )
        self.assertEqual(status, 400)
        self.assertEqual(saved["error"], expected)

        with Store(self.paths) as store:
            self.assertEqual(len(store.persona_versions(created["id"])), before_versions)
            self.assertEqual(store.latest_persona_version(created["id"])["version"], before_latest)

    def test_preview_writes_nothing_and_consumes_no_version(self) -> None:
        body = self._preview_body()
        with Store(self.paths) as store:
            found = [n for n in store.list_nodes(node_type="persona") if n.get("host") == "hermes"]
            if found:
                versions_before = store.persona_versions(found[0]["id"])
                expected_version = versions_before[-1]["version"] + 1
            else:
                versions_before = []
                expected_version = 1
        status, preview = call(
            self.server, "POST", "/api/persona/preview",
            {"host": "hermes", "body": body},
        )
        self.assertEqual(status, 200)
        self.assertEqual(preview["version"], expected_version)
        with Store(self.paths) as store:
            found = [n for n in store.list_nodes(node_type="persona") if n.get("host") == "hermes"]
            self.assertEqual(len(found), 1 if versions_before else 0)
            if found:
                self.assertEqual(store.persona_versions(found[0]["id"]), versions_before)

    def test_activate_without_persona_reports_the_next_step(self) -> None:
        status, payload = call(self.server, "POST", "/api/persona/codex/activate", {}, token=TOKEN)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "engram_error")
        self.assertIn("还没有 persona", payload["error"])

    def test_edit_rejects_a_missing_body(self) -> None:
        call(self.server, "POST", "/api/persona", {"host": "claude-code", "name": "Claude"}, token=TOKEN)
        status, payload = call(
            self.server, "POST", "/api/persona/claude-code", {"reason": "x"}, token=TOKEN
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "missing_parameter")


class RequestLogPrivacyTests(unittest.TestCase):
    """Failed-request lines must never echo the query string."""

    @staticmethod
    def _log(fmt: str, *args: object) -> str:
        handler = object.__new__(serve.ConsoleHandler)
        buffer = io.StringIO()
        with mock.patch("engram.serve.sys.stderr", buffer):
            handler.log_message(fmt, *args)
        return buffer.getvalue()

    def test_4xx_line_redacts_query(self) -> None:
        text = self._log(
            '"%s" %s %s',
            "GET /api/recall?q=%E7%A7%98%E5%AF%86&limit=8 HTTP/1.1",
            404,
            0,
        )
        self.assertIn("engram serve:", text)
        self.assertIn("?<redacted>", text)
        self.assertNotIn("%E7%A7%98", text)

    def test_2xx_line_is_quiet(self) -> None:
        self.assertEqual(
            self._log('"%s" %s %s', "GET /api/overview HTTP/1.1", 200, 512),
            "",
        )

    def test_string_status_is_understood(self) -> None:
        text = self._log('"%s" %s %s', "POST /api/settings HTTP/1.1", "503", 0)
        self.assertIn("503", text)


class ModelsConsoleTest(unittest.TestCase):
    """The local-model surface: read state, save overrides, browse, migrate."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.paths = resolve_paths(self.home)
        self.models_dir = base / "models"
        self.models_dir.mkdir()
        for name in ("summarizer.gguf", "mmproj.gguf", "reflector.gguf", "tagger.gguf"):
            (self.models_dir / name).write_bytes(b"g" * 4)
        self.server_exe = self.models_dir / "llama-server.exe"
        self.server_exe.write_bytes(b"bin")
        self.config = base / "p3b" / "config.json"
        self.config.parent.mkdir()
        self.config.write_text(
            json.dumps(
                {
                    "server": {"exe": str(self.server_exe)},
                    "models": {
                        "summarizer": {
                            "path": str(self.models_dir / "summarizer.gguf"),
                            "mmproj": str(self.models_dir / "mmproj.gguf"),
                        },
                        "reflector": {"path": str(self.models_dir / "reflector.gguf")},
                        "tagger": {"path": str(self.models_dir / "tagger.gguf")},
                    },
                }
            ),
            encoding="utf-8",
        )
        env = mock.patch.dict(os.environ, {"ENGRAM_P3B_CONFIG": str(self.config)}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        with Store(self.paths):
            pass
        self.server = serve.ConsoleServer(("127.0.0.1", 0), self.paths, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _wait_job(self, job_id: str, timeout: float = 15.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, payload = call(self.server, "GET", f"/api/models/migrate/{job_id}")
            self.assertEqual(status, 200, payload)
            if payload["job"]["status"] != "running":
                return payload
            time.sleep(0.05)
        self.fail("migration job did not settle")

    def test_state_is_public_and_merges_the_template(self) -> None:
        status, payload = call(self.server, "GET", "/api/models")
        self.assertEqual(status, 200, payload)
        self.assertIn("roles", payload)
        self.assertIn("problems", payload)
        self.assertFalse(payload["read_only"])
        names = [role["name"] for role in payload["roles"]]
        self.assertEqual(names, ["summarizer", "reflector", "tagger"])
        self.assertTrue(payload["roles"][0]["exists"], payload["roles"][0])
        self.assertTrue(payload["available"], payload["problems"])

    def test_save_needs_token_and_reports_changes(self) -> None:
        status, payload = call(self.server, "POST", "/api/models", {"root": str(self.models_dir)})
        self.assertEqual(status, 401)
        new_dir = Path(self.tmp.name) / "moved"
        new_dir.mkdir()
        (new_dir / "s.gguf").write_bytes(b"g" * 4)
        status, payload = call(
            self.server,
            "POST",
            "/api/models",
            {"root": str(new_dir), "paths": {"summarizer": {"path": "s.gguf"}}},
            token=TOKEN,
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["changes"])
        self.assertEqual(payload["root"], str(new_dir))
        self.assertEqual(payload["roles"][0]["source"], "settings")
        status, after = call(self.server, "GET", "/api/models")
        self.assertEqual(after["roles"][0]["path"], str(new_dir / "s.gguf"))

    def test_save_rejects_unknown_shapes(self) -> None:
        status, payload = call(self.server, "POST", "/api/models", {"paths": []}, token=TOKEN)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "bad_parameter")
        status, payload = call(
            self.server,
            "POST",
            "/api/models",
            {"paths": {"summarizer": {"path": "relative.gguf"}}},
            token=TOKEN,
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_models")

    def test_browse_needs_token_and_lists_dirs_and_gguf(self) -> None:
        query = urllib.parse.quote(str(self.models_dir))
        status, payload = call(self.server, "GET", f"/api/models/browse?path={query}")
        self.assertEqual(status, 401)
        status, payload = call(
            self.server, "GET", f"/api/models/browse?path={query}", token=TOKEN
        )
        self.assertEqual(status, 200, payload)
        names = [entry["name"] for entry in payload["entries"]]
        self.assertIn("summarizer.gguf", names)
        self.assertNotIn("llama-server.exe", names)  # not .gguf: filtered out
        self.assertTrue(payload["roots"])
        self.assertEqual(payload["parent"], str(self.models_dir.parent))

    def test_browse_rejects_missing_and_relative_paths(self) -> None:
        status, payload = call(
            self.server, "GET", "/api/models/browse?path=" + urllib.parse.quote("rel"), token=TOKEN
        )
        self.assertEqual(status, 400)
        missing = urllib.parse.quote(str(Path(self.tmp.name) / "nope"))
        status, payload = call(self.server, "GET", f"/api/models/browse?path={missing}", token=TOKEN)
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "bad_path")

    def test_migrate_dry_run_returns_a_plan(self) -> None:
        dest = Path(self.tmp.name) / "dry-dest"
        status, payload = call(
            self.server,
            "POST",
            "/api/models/migrate",
            {"to": str(dest), "dry_run": True},
            token=TOKEN,
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["dry_run"])
        self.assertTrue(payload["plan"]["files"])
        self.assertFalse(dest.exists())

    def test_migrate_copies_files_and_repoints_settings(self) -> None:
        dest = Path(self.tmp.name) / "real-dest"
        status, payload = call(
            self.server,
            "POST",
            "/api/models/migrate",
            {"to": str(dest)},
            token=TOKEN,
        )
        self.assertEqual(status, 200, payload)
        job_id = payload["job"]["job_id"]
        settled = self._wait_job(job_id)
        self.assertEqual(settled["job"]["status"], "done", settled["job"]["error"])
        self.assertTrue((dest / "summarizer.gguf").exists())
        self.assertEqual(settled["state"]["root"], str(dest))
        status, payload = call(self.server, "GET", f"/api/models/migrate/{job_id}")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

    def test_migrate_status_unknown_job_is_404(self) -> None:
        status, payload = call(self.server, "GET", "/api/models/migrate/deadbeef")
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "not_found")

    def test_migrate_reports_plan_errors_as_400(self) -> None:
        status, payload = call(
            self.server,
            "POST",
            "/api/models/migrate",
            {"to": str(self.models_dir)},
            token=TOKEN,
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "migration_plan")


    def test_browse_lists_only_gguf_files(self) -> None:
        (self.models_dir / "notes.txt").write_text("x", encoding="utf-8")
        query = urllib.parse.quote(str(self.models_dir))
        status, payload = call(self.server, "GET", f"/api/models/browse?path={query}", token=TOKEN)
        self.assertEqual(status, 200, payload)
        names = [entry["name"] for entry in payload["entries"]]
        self.assertIn("summarizer.gguf", names)
        self.assertNotIn("notes.txt", names)
        self.assertFalse(any(entry["is_dir"] for entry in payload["entries"]))
        self.assertEqual(payload["parent"], str(self.models_dir.parent))
        self.assertTrue(payload["roots"])

    def test_browse_needs_token(self) -> None:
        query = urllib.parse.quote(str(self.models_dir))
        status, _ = call(self.server, "GET", f"/api/models/browse?path={query}")
        self.assertEqual(status, 401)

    def test_browse_rejects_relative_and_missing_paths(self) -> None:
        status, payload = call(self.server, "GET", "/api/models/browse?path=relative", token=TOKEN)
        self.assertEqual(status, 400)
        missing = urllib.parse.quote(str(Path(self.tmp.name) / "nope"))
        status, payload = call(self.server, "GET", f"/api/models/browse?path={missing}", token=TOKEN)
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "bad_path")

    def test_scan_needs_token_and_lists_relative_paths(self) -> None:
        query = urllib.parse.quote(str(self.models_dir))
        status, _ = call(self.server, "GET", f"/api/models/scan?root={query}")
        self.assertEqual(status, 401)
        status, payload = call(self.server, "GET", f"/api/models/scan?root={query}", token=TOKEN)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["root"], str(self.models_dir))
        rels = [item["rel_path"] for item in payload["files"]]
        self.assertEqual(rels, ["mmproj.gguf", "reflector.gguf", "summarizer.gguf", "tagger.gguf"])
        self.assertEqual(
            [item["is_mmproj"] for item in payload["files"]],
            [True, False, False, False],
        )
        self.assertFalse(payload["truncated"])

    def test_scan_rejects_relative_and_missing_roots(self) -> None:
        status, payload = call(self.server, "GET", "/api/models/scan?root=relative", token=TOKEN)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "bad_parameter")
        missing = urllib.parse.quote(str(Path(self.tmp.name) / "nope"))
        status, payload = call(self.server, "GET", f"/api/models/scan?root={missing}", token=TOKEN)
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "bad_path")


class ModelsReadOnlyTest(unittest.TestCase):
    def test_read_only_keeps_models_readable_but_not_writable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            paths = resolve_paths(home)
            server_exe = base / "server.exe"
            server_exe.write_bytes(b"bin")
            model = base / "a.gguf"
            model.write_bytes(b"g" * 4)
            config = base / "config.json"
            config.write_text(
                json.dumps(
                    {
                        "server": {"exe": str(server_exe)},
                        "models": {"summarizer": {"path": str(model)}},
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"ENGRAM_P3B_CONFIG": str(config)}):
                with Store(paths):
                    pass
                server = serve.ConsoleServer(("127.0.0.1", 0), paths, token=TOKEN, read_only=True)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    status, payload = call(server, "GET", "/api/models")
                    self.assertEqual(status, 200)
                    self.assertTrue(payload["read_only"])
                    status, payload = call(
                        server, "POST", "/api/models", {"root": tmp}, token=TOKEN
                    )
                    self.assertEqual(status, 403)
                    self.assertEqual(payload["code"], "read_only")
                    status, payload = call(
                        server, "POST", "/api/models/migrate", {"to": tmp}, token=TOKEN
                    )
                    self.assertEqual(status, 403)
                    self.assertEqual(payload["code"], "read_only")
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()

