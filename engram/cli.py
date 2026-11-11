"""Command line surface.

Everything is reachable without installing the console script:

    python -m engram init
    python -m engram persona init --host dsh --name 灵枢

Exit codes: 0 ok, 1 user-facing EngramError, 2 argparse usage error.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from . import __version__, capture, forget, hosts, import_persona, install as installer, mcp_server, model, persona, publish, recall, sleep
from . import flow as flowmod
from . import models as models_mod
from . import pool
from .config import (
    EngramPaths,
    detect_host,
    detect_project,
    host_for_command,
    load_config,
    resolve_paths,
    save_config,
)
from .db import close_quietly, connect, ensure_schema
from .store import Store


def _reconfigure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    # Piped stdin arrives as bytes; decode it as UTF-8 so JSONL from other
    # tools is not mangled by the Windows locale code page. Console input is
    # left alone (the Windows console already speaks Unicode).
    stdin = sys.stdin
    if stdin is not None and not stdin.isatty():
        try:
            stdin.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


# Options that consume the next token. Used only to avoid mistaking a
# literal value like `--quote --json` for the global output flag.
_VALUE_OPTIONS = {
    "--type",
    "--input",
    "--host",
    "--project",
    "--scope",
    "--status",
    "--mode",
    "--limit",
    "--reason",
    "--rel",
    "--direction",
    "--quote",
    "--quote-file",
    "--overlay",
    "--file",
    "--index",
    "--name",
    "--role",
}

# Commands that never open the store (or create it themselves): they must keep
# working on a fresh machine, so the missing-database guard in main() skips them.
# `mcp` is the documented bootstrap path for host integrations: the MCP server
# initializes the store on first use, so it must accept an empty home.
_DB_OPTIONAL_COMMANDS = frozenset(
    {"init", "version", "bench", "hosts", "install", "uninstall", "doctor", "flow", "mcp", "models"}
)


def _split_global_flags(argv: list[str]) -> tuple[list[str], str | None, bool]:
    """Global flags may appear anywhere, before or after the subcommand."""
    rest: list[str] = []
    home: str | None = None
    as_json = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--json" and not (index > 0 and argv[index - 1] in _VALUE_OPTIONS):
            as_json = True
            index += 1
            continue
        if arg == "--home":
            if index + 1 >= len(argv):
                raise model.EngramError("--home 需要一个路径")
            home = argv[index + 1]
            index += 2
            continue
        if arg.startswith("--home="):
            home = arg.split("=", 1)[1]
            index += 1
            continue
        rest.append(arg)
        index += 1
    return rest, home, as_json


def _read_text_file(path: str) -> str:
    candidate = Path(path)
    try:
        return candidate.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise model.EngramError(f"文件不存在: {path}") from exc
    except IsADirectoryError as exc:
        raise model.EngramError(f"这是一个目录，不是文件: {path}") from exc
    except UnicodeDecodeError as exc:
        raise model.EngramError(f"文件不是 UTF-8 文本: {path}") from exc
    except OSError as exc:
        raise model.EngramError(f"读取失败 {path}: {exc}") from exc


def _read_json_argument(spec: str) -> dict[str, Any]:
    if spec == "-":
        raw = sys.stdin.read()
        origin = "stdin"
    else:
        raw = _read_text_file(spec)
        origin = spec
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise model.EngramError(f"{origin} 不是合法 JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise model.EngramError(f"{origin} 顶层必须是 JSON 对象")
    return value


def _read_text_argument(path: str | None) -> str:
    if path is None or path == "-":
        return sys.stdin.read()
    return _read_text_file(path)


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _default_project(paths: EngramPaths) -> str:
    configured = load_config(paths).get("project")
    return str(configured) if configured else detect_project()


# -- command handlers -------------------------------------------------
def cmd_init(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    paths.home.mkdir(parents=True, exist_ok=True)
    paths.episodes.mkdir(parents=True, exist_ok=True)
    conn = connect(paths.db)
    try:
        ensure_schema(conn)
    finally:
        close_quietly(conn)
    config = load_config(paths)
    host = args.host or detect_host() or config.get("host")
    project = args.project or config.get("project") or detect_project()
    if host:
        model.validate_host(host)
    config.update({"host": host, "project": project})
    save_config(paths, config)
    payload = {
        "home": str(paths.home),
        "db": str(paths.db),
        "episodes": str(paths.episodes),
        "host": host,
        "project": project,
    }
    if as_json:
        _emit_json(payload)
        return 0
    print(f"home     {paths.home}")
    print(f"db       {paths.db}")
    print(f"host     {host or '（未探测到，稍后用 --host 指定）'}")
    print(f"project  {project}")
    if not host:
        print("next     engram init --host dsh")
    print("next     engram persona init --host <host> --name <名字>")
    return 0


def cmd_status(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        stats = store.stats()
    config = load_config(paths)
    payload = {
        "home": stats["home"],
        "db": stats["db"],
        "schema_version": stats["schema_version"],
        "counts": stats["counts"],
        "by_type": stats["by_type"],
        "host": config.get("host"),
        "project": config.get("project"),
    }
    if as_json:
        _emit_json(payload)
        return 0
    print(f"home      {payload['home']}")
    print(f"db        {payload['db']}")
    print(f"host      {payload['host'] or '-'}")
    print(f"project   {payload['project'] or '-'}")
    print(
        "nodes     {node} (edges {edge}, evidence {node_evidence}, persona_versions {persona_version})".format(
            **payload["counts"]
        )
    )
    if payload["by_type"]:
        print("by type   " + ", ".join(f"{k}={v}" for k, v in payload["by_type"].items()))
    return 0


def _node_common(args: argparse.Namespace, paths: EngramPaths) -> dict[str, Any]:
    return {
        "host": args.host or load_config(paths).get("host") or detect_host(),
        "project": args.project if args.project is not None else _default_project(paths),
        "scope": args.scope,
        "status": args.status,
        "mode": args.mode,
    }


def cmd_node_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    if args.type in ("persona", "persona_overlay"):
        raise model.EngramError(
            f"{args.type} 不能直接 node add：请用 engram persona init 或 "
            "engram persona overlay add（这两个入口会写版本快照）"
        )
    body = _read_json_argument(args.input)
    with Store(paths) as store:
        node_id = store.add_node(args.type, body, **_node_common(args, paths))
        node = store.get_node(node_id)
    if as_json:
        _emit_json(node)
    else:
        print(node_id)
    return 0


def cmd_node_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        node = store.get_node(args.node_id)
        if node is None:
            raise model.EngramError(f"节点不存在: {args.node_id}")
        payload = store.explain(args.node_id)
    if as_json:
        _emit_json(payload)
        return 0
    print(f"{node['id']}  {node['type']} · {node['status']} · {node['title']}")
    print(f"host={node['host'] or '-'} project={node['project'] or '-'} hash={node['content_hash']}")
    print(json.dumps(node["body"], ensure_ascii=False, indent=2, sort_keys=True))
    if payload["evidence"]:
        print("evidence:")
        for item in payload["evidence"]:
            print(f"- {item['episode_id']}: {item['quote']}")
    for edge in payload["edges_out"]:
        print(f"out  -{edge['rel']}-> {edge['dst']}")
    for edge in payload["edges_in"]:
        print(f"in   {edge['src']} -{edge['rel']}->")
    return 0


def cmd_node_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        nodes = store.list_nodes(
            node_type=args.type,
            status=args.status,
            host=args.host,
            project=args.project,
            limit=args.limit,
        )
    if as_json:
        _emit_json(nodes)
        return 0
    for node in nodes:
        print(f"{node['id']}  {node['type']:<16} {node['status']:<12} {node['title']}")
    return 0


def cmd_node_status(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    if args.status == "expired" and not (args.reason or "").strip():
        raise model.EngramError(
            "把节点置为 expired 是终态操作，需要 --reason；"
            "常规衰减由 engram sleep run 自动完成"
        )
    with Store(paths) as store:
        store.set_status(args.node_id, args.status, reason=args.reason)
        node = store.get_node(args.node_id)
    if as_json:
        _emit_json({"id": node["id"], "status": node["status"]})
    else:
        print(f"{node['id']} -> {node['status']}")
    return 0


def cmd_edge_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        edge_id = store.add_edge(args.src, args.rel, args.dst)
    if as_json:
        _emit_json({"edge": edge_id})
    else:
        print(edge_id)
    return 0


def cmd_edge_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        edges = store.list_edges(args.node_id, rel=args.rel, direction=args.direction)
    if as_json:
        _emit_json(edges)
        return 0
    for edge in edges:
        print(f"{edge['src']} -{edge['rel']}-> {edge['dst']}")
    return 0


def cmd_evidence_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    quote = args.quote
    if args.quote_file:
        quote = _read_text_file(args.quote_file)
    if not quote:
        raise model.EngramError("需要 --quote 或 --quote-file")
    with Store(paths) as store:
        store.add_evidence(args.node_id, args.episode_id, quote)
        items = store.list_evidence(args.node_id)
    if as_json:
        _emit_json(items)
    else:
        print(f"{args.node_id} 现有 {len(items)} 条证据")
    return 0


def cmd_evidence_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        items = store.list_evidence(args.node_id)
    if as_json:
        _emit_json(items)
        return 0
    for item in items:
        print(f"{item['episode_id']}  {item['quote']}")
    return 0


def cmd_episode_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    text = _read_text_argument(args.file)
    with Store(paths) as store:
        episode_id = store.episodes.put_text(text)
    if as_json:
        _emit_json({"episode": episode_id})
    else:
        print(episode_id)
    return 0


def cmd_episode_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        lines = store.episodes.lines(args.episode_id)
    if args.index is not None:
        if not 1 <= args.index <= len(lines):
            raise model.EngramError(f"行号越界：1..{len(lines)}")
        print(lines[args.index - 1])
        return 0
    if as_json:
        _emit_json({"episode": args.episode_id, "lines": lines})
        return 0
    for line in lines:
        print(line)
    return 0


def cmd_find(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        hits = store.find(args.query, limit=args.limit, active_only=args.active_only)
    if as_json:
        _emit_json(hits)
        return 0
    for hit in hits:
        marker = "" if hit["status"] not in model.DEAD_STATUSES else "  (已遗忘/失效，不进 recall)"
        print(f"{hit['id']}  {hit['type']:<16} {hit['status']:<12} {hit['title']}{marker}")
    return 0


def cmd_explain(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    if getattr(args, "query", None):
        with Store(paths) as store:
            payload = recall.explain_query(store, args.query)
        if as_json:
            _emit_json(payload)
            return 0
        print(f"query {payload['query']} · candidates {payload['candidate_count']}")
        for item in payload["items"]:
            via = item["via"]
            origin = (
                "match"
                if via.get("kind") == "match"
                else f'{via.get("from")} -{via.get("rel")}->'
            )
            print(
                f"{item['score']:.4f}  {item['id']}  {item['type']} · {item['status']}"
                f"  lex={item['lexical']} rec={item['recency']} via={origin}"
            )
            if item["evidence"]:
                print(f"        src={', '.join(item['evidence'])}")
        return 0
    if not args.node_id:
        raise model.EngramError("需要 node_id 或 --query")
    with Store(paths) as store:
        payload = store.explain(args.node_id)
    if as_json:
        _emit_json(payload)
        return 0
    node = payload["node"]
    print(f"{node['id']}  {node['type']} · {node['status']} · {node['title']}")
    print(f"hash {node['content_hash']}  host={node['host'] or '-'} project={node['project'] or '-'}")
    for item in payload["evidence"]:
        print(f"evidence  {item['episode_id']}  {item['quote']}")
    for edge in payload["edges_out"]:
        print(f"out       {edge['rel']} -> {edge['dst']}")
    for edge in payload["edges_in"]:
        print(f"in        {edge['src']} -{edge['rel']}->")
    if "persona" in payload:
        info = payload["persona"]
        print(f"mode      {info['mode']}")
        if info["latest_version"] is not None:
            print(f"version   v{info['latest_version']} · {info['latest_hash']}")
    return 0


# -- P2: capture / recall / remember / bench / mcp ---------------------
def _host_or_none(paths: EngramPaths, explicit: str | None) -> str | None:
    if explicit:
        return explicit
    configured = load_config(paths).get("host")
    return str(configured) if configured else detect_host()


def cmd_capture(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    captured, source = capture.load_session(
        file=args.file,
        dsh_home=args.dsh_home,
        session=args.session,
        latest=args.latest,
        include_subagents=getattr(args, "include_subagents", False),
    )
    source_path = str(source) if source else None
    if not as_json and captured.subagent:
        # An explicit --session/--file may point at a spawned worker; the user
        # named it, so capture it, but never silently pass it off as the main run.
        print("warning   这是子代理会话")
    if args.dry_run:
        payload = {
            "session_id": captured.session_id,
            "project": captured.project,
            "cwd": captured.cwd,
            "outcome": captured.outcome,
            "events": len(captured.records),
            "signals": captured.signals,
            "source": source_path,
            "subagent": captured.subagent,
            "header_version": captured.header_version,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"session   {payload['session_id']}")
            print(f"source    {payload['source']}")
            print(f"project   {payload['project']}  outcome={payload['outcome']}  events={payload['events']}")
            print(f"header    v{payload['header_version']}  subagent={str(payload['subagent']).lower()}")
            print(f"signals   {json.dumps(payload['signals'], ensure_ascii=False)}")
        return 0
    with Store(paths) as store:
        result = capture.capture_session(
            store, captured, host=args.host, mode=args.mode or "work"
        )
    result["source"] = source_path
    result["project"] = captured.project
    if as_json:
        _emit_json(result)
    else:
        print(f"{result['status']}  session={result['session_id']}")
        print(f"episode   {result['episode']}")
        print(f"experience {result['experience']}  outcome={result['outcome']}  events={result['events']}")
        print(f"header    v{result.get('header_version', 0)}  subagent={str(result.get('subagent', False)).lower()}")
        if result.get("warning"):
            print(f"warning   {result['warning']}")
    return 0


def cmd_recall(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _host_or_none(paths, args.host)
    with Store(paths) as store:
        payload = recall.recall(
            store, args.query, limit=args.limit, budget=args.budget, host=host
        )
        if as_json:
            _emit_json(payload)
        else:
            sys.stdout.write(payload["text"])
            sys.stdout.flush()
            # stdout carries the injected text verbatim (the hook injects it
            # as-is); a degraded recall explains itself on stderr so a warning
            # can never pollute the memory block or `--json` output.
            if payload.get("warning"):
                print(f"warning   {payload['warning']}", file=sys.stderr)
        # Audit after the result reached stdout: the hook gives recall 1.5 s and
        # treats a non-zero exit as "no injection", so the log row never comes
        # before the memory it describes (and `record` cannot raise).
        recall.record(store, payload, source=args.source)
    return 0


def cmd_anchor(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _host_or_none(paths, args.host)
    with Store(paths) as store:
        text = recall.anchor(store, host)
        if text is None and host:
            # A draft is not "no persona": say which state it is in, so the next
            # step is obvious instead of implying nothing was ever written.
            found = persona.personas_for_host(store, host)
            if found:
                raise model.EngramError(
                    f"宿主 {host} 的 persona {found[0]['id']} 状态是 {found[0].get('status')}，"
                    f"没有生效：在控制台「人格」页启用，或 engram persona activate --host {host}"
                )
    if text is None:
        raise model.EngramError(f"宿主 {host or '(未指定)'} 还没有 persona")
    if as_json:
        _emit_json({"host": host, "rendered": text})
    else:
        sys.stdout.write(text)
    return 0


def cmd_remember(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    body = _read_json_argument(args.input)
    episode_text = _read_text_argument(args.episode) if args.episode else ""
    if args.quote and not episode_text:
        raise model.EngramError("--quote 需要同时给 --episode")
    normalized = capture.normalize_episode_text(episode_text) if episode_text else ""
    quote = (args.quote or "").strip()
    if not quote and episode_text:
        quote = capture.safe_quote(episode_text)
    if quote and normalized and quote not in normalized:
        raise model.EngramError("quote 不是 episode 原文子串（节点必须可回源）")
    with Store(paths) as store:
        with store.tx():
            episode_id = store.episodes.put_text(normalized) if normalized else ""
            node_id = store.add_node(
                args.type,
                body,
                host=_host_or_none(paths, args.host),
                project=args.project if args.project is not None else _default_project(paths),
                scope=args.scope,
                status=args.status,
                mode=args.mode,
            )
            if episode_id and quote:
                store.add_evidence(node_id, episode_id, quote)
        node = store.get_node(node_id)
    payload = {
        "node": node_id,
        "type": args.type,
        "status": node["status"] if node else args.status,
        "episode": episode_id or None,
        "quote": quote if episode_id else None,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(node_id)
    return 0


def cmd_bench(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    node_count = max(100, int(args.nodes))
    query_count = max(10, int(args.queries))
    words = (
        "插件配置", "重启宿主", "记忆检索", "睡眠整理",
        "证据回源", "人格渲染", "会话捕获", "节点卡",
    )
    with tempfile.TemporaryDirectory() as tmp:
        bench_paths = resolve_paths(tmp)
        with Store(bench_paths) as store:
            persona.ensure_persona(store, "dsh", "bench")
            evidence_episode = store.episodes.put_text(
                json.dumps({"text": "基准证据：插件配置与重启宿主"}, ensure_ascii=False) + "\n"
            )
            started = time.perf_counter()
            sampled: list[str] = []
            with store.tx():
                for index in range(node_count):
                    word = words[index % len(words)]
                    when = f"{word}场景 {index}"
                    if index == 0:
                        when = "枢纽总览 插件配置入口"
                    node_id = store.add_node(
                        "lesson",
                        {
                            "when": when,
                            "do": f"按 {word} 执行第 {index} 步",
                            "because": "bench 语料",
                        },
                        host="dsh",
                    )
                    if len(sampled) < 20000:
                        sampled.append(node_id)
                    if index % 50 == 0:
                        store.add_evidence(node_id, evidence_episode, "基准证据")
                if sampled:
                    hub = sampled[0]
                    for other in sampled[1:801]:
                        store.add_edge(hub, "generalizes", other)
                    upper = min(len(sampled) - 1, 400)
                    for offset in range(0, upper, 2):
                        store.add_edge(sampled[offset], "contradicts", sampled[offset + 1])
            insert_seconds = time.perf_counter() - started
            terms = ["插件配置", "重启宿主", "记忆检索", "证据回源", "枢纽总览"]
            samples: list[float] = []
            for index in range(query_count):
                term = terms[index % len(terms)]
                began = time.perf_counter()
                store.candidate_ids(term, limit=200)
                samples.append((time.perf_counter() - began) * 1000.0)
            recall_samples: list[float] = []
            recall_meta: dict = {}
            for index in range(min(query_count, 100)):
                term = terms[index % len(terms)]
                began = time.perf_counter()
                result = recall.recall(store, term, limit=8, budget=800, host="dsh")
                recall_samples.append((time.perf_counter() - began) * 1000.0)
                recall_meta = {
                    "neighbors": result["neighbors"],
                    "expansion_capped": result["expansion_capped"],
                    "candidates_truncated": result["candidates_truncated"],
                }
            slow_samples: list[float] = []
            for _ in range(5):
                began = time.perf_counter()
                store.candidate_ids("配置", limit=200)
                slow_samples.append((time.perf_counter() - began) * 1000.0)
            miss_samples: list[float] = []
            for _ in range(5):
                began = time.perf_counter()
                store.candidate_ids("罕词", limit=200)
                miss_samples.append((time.perf_counter() - began) * 1000.0)

            # C7: the two write paths the M2 audit changed need an acceptance
            # number too, not just recall. Publish alternates mode so the managed
            # block actually changes on every iteration.
            try:
                persona.activate_persona(store, "dsh", by="bench")
            except model.EngramError:
                # bench's persona may already be active; publish only needs one.
                pass
            publish_target = Path(tmp) / "AGENTS.md"
            publish_target.write_text("# bench\n", encoding="utf-8")
            publish_samples: list[float] = []
            for index in range(8):
                # A fresh preamble makes the managed block change every time;
                # roleplay mode is not usable without a persona overlay.
                publish_target.write_text(f"# bench {index}\n", encoding="utf-8")
                began = time.perf_counter()
                pub_plan = publish.plan(store, "dsh", target=publish_target)
                publish.apply(store, pub_plan)
                publish_samples.append((time.perf_counter() - began) * 1000.0)
            capture_samples: list[float] = []
            for index in range(8):
                records = [
                    {"type": "event", "seq": item, "text": f"bench capture {index}-{item}"}
                    for item in range(20)
                ]
                captured = capture.CapturedSession(
                    session_id=f"bench-session-{index}",
                    host="dsh",
                    project="",
                    cwd=str(publish_target),
                    created_at="2026-01-01T00:00:00+00:00",
                    records=records,
                    first_user_text=f"基准捕获会话 {index}",
                    outcome="success",
                )
                began = time.perf_counter()
                capture.capture_session(store, captured)
                capture_samples.append((time.perf_counter() - began) * 1000.0)
            db_bytes = 0
            for suffix in ("", "-wal"):
                candidate = Path(str(bench_paths.db) + suffix)
                if candidate.exists():
                    db_bytes += candidate.stat().st_size
    samples.sort()
    recall_samples.sort()
    publish_samples.sort()
    capture_samples.sort()

    def percentile(values: list[float], ratio: float) -> float:
        import math

        index = max(0, math.ceil(ratio * len(values)) - 1)
        return values[index]

    payload = {
        "nodes": node_count,
        "queries": query_count,
        "insert_seconds": round(insert_seconds, 2),
        "candidate_p50_ms": round(statistics.median(samples), 2),
        "candidate_p95_ms": round(percentile(samples, 0.95), 2),
        "p50_ms": round(statistics.median(recall_samples), 2),
        "p95_ms": round(percentile(recall_samples, 0.95), 2),
        "slow_2char_median_ms": round(statistics.median(slow_samples), 2),
        "slow_2char_miss_median_ms": round(statistics.median(miss_samples), 2),
        "publish_p50_ms": round(statistics.median(publish_samples), 2),
        "publish_p95_ms": round(percentile(publish_samples, 0.95), 2),
        "capture_p50_ms": round(statistics.median(capture_samples), 2),
        "capture_p95_ms": round(percentile(capture_samples, 0.95), 2),
        "corpus": "8-word lessons + 800-edge hub + 2000 evidence rows + persona anchor",
        "recall_meta": recall_meta,
        "sqlite_version": sqlite3.sqlite_version,
        "db_bytes": db_bytes,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(
            f"nodes={payload['nodes']} insert={payload['insert_seconds']}s "
            f"recall p50={payload['p50_ms']}ms p95={payload['p95_ms']}ms "
            f"candidate p95={payload['candidate_p95_ms']}ms"
        )
        print(
            f"slow_2char={payload['slow_2char_median_ms']}ms "
            f"slow_2char_miss={payload['slow_2char_miss_median_ms']}ms "
            f"publish p50={payload['publish_p50_ms']}ms p95={payload['publish_p95_ms']}ms "
            f"capture p50={payload['capture_p50_ms']}ms p95={payload['capture_p95_ms']}ms "
            f"sqlite={payload['sqlite_version']} db_bytes={payload['db_bytes']}"
        )
    return 0


def cmd_mcp(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        return mcp_server.serve(store)


def cmd_serve(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    """Start the local console.

    Imported here rather than at module load: `engram --help` and the CLI
    commands the hosts actually shell out to should not pay for the HTTP stack.
    """
    from .serve import serve

    return serve(
        paths.home,
        port=args.port,
        open_browser=not args.no_open,
        token=args.token,
        read_only=args.read_only,
        print_endpoint=args.print_endpoint,
    )


def cmd_hosts(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    """List every known host with what exists on this machine."""
    rows = hosts.matrix(project=args.project)
    if as_json:
        _emit_json({"home": str(paths.home), "hosts": rows})
        return 0
    print(f"home  {paths.home}")
    if args.project:
        print(f"project  {args.project}")
    print()
    print(f"{'host':<14}{'state':<11}{'cli':<5}{'maturity':<14}{'md':<34}{'mcp'}")
    for row in rows:
        state = "detected" if row["detected"] else "absent"
        cli = "yes" if row["cli"] else "no"
        md = row["md"]["path"] if row["md"] else "—"
        if len(md) > 32:
            md = "…" + md[-31:]
        mcp = "—"
        if row["mcp"]:
            mcp = f'{row["mcp"]["format"]}/{"write" if row["mcp"]["writable"] else "guide"}'
            if row["hook"]:
                mcp += " + hook"
        print(f"{row['host']:<14}{state:<11}{cli:<5}{row['maturity']:<14}{md:<34}{mcp}")
    print()
    print("接入：engram install --host <host> [--dry-run] [--yes]")
    return 0


def _print_steps(steps: list) -> None:
    for step in steps:
        where = f"  {step.target}" if step.target else ""
        print(f"[{step.status}] {step.id}{where}")
        if step.detail:
            for line in str(step.detail).splitlines():
                print(f"    {line}")


def _confirm(args: argparse.Namespace) -> None:
    if args.yes or args.dry_run:
        return
    if not sys.stdin or not sys.stdin.isatty():
        raise model.EngramError("非交互环境：加 --yes 执行，或加 --dry-run 只看计划")
    answer = input("继续？[y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        raise model.EngramError("已取消")


def cmd_install(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    _confirm(args)
    steps = installer.install(
        paths.home,
        args.host,
        project=args.project,
        md=args.md,
        mcp=args.mcp,
        hook=args.hook,
        capture=args.capture,
        dry_run=args.dry_run,
        accept_experimental=args.accept_experimental,
        force=args.force,
    )
    failed = [step for step in steps if step.status == "failed"]
    if as_json:
        _emit_json(
            {
                "host": args.host,
                "dry_run": args.dry_run,
                "steps": [step.as_dict() for step in steps],
                "ok": not failed,
            }
        )
        return 0 if not failed else 1
    title = "计划" if args.dry_run else "接入"
    print(f"{title}：{args.host}")
    _print_steps(steps)
    print()
    if args.dry_run:
        print("（--dry-run：没有写任何文件）")
    else:
        print(f"验证：engram doctor --host {args.host}")
        print(f"撤回：engram uninstall --host {args.host}")
    return 0 if not failed else 1


def cmd_uninstall(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    _confirm(args)
    steps = installer.uninstall(paths.home, args.host, dry_run=args.dry_run, force=args.force)
    if as_json:
        _emit_json(
            {
                "host": args.host,
                "dry_run": args.dry_run,
                "steps": [step.as_dict() for step in steps],
                "ok": True,
            }
        )
        return 0
    print(f"撤回：{args.host}")
    _print_steps(steps)
    if args.dry_run:
        print("\n（--dry-run：没有改任何文件）")
    return 0


def cmd_doctor(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    targets: list[str]
    if args.host:
        targets = [args.host]
    else:
        state = installer.load_state(paths.home)
        targets = sorted(state["hosts"])
        if not targets:
            targets = ["dsh"]
    results: list[dict] = []
    ok = True
    for host in targets:
        checks = installer.doctor(paths.home, host, deep=args.deep)
        failed = [check for check in checks if check.status == "fail"]
        ok = ok and not failed
        results.append({"host": host, "checks": [check.as_dict() for check in checks], "ok": not failed})
    if as_json:
        _emit_json({"results": results, "ok": ok})
        return 0 if ok else 1
    for item in results:
        print(f"== {item['host']}")
        for check in item["checks"]:
            print(f"[{check['status']}] {check['id']:<6} {check['detail']}")
    return 0 if ok else 1


# -- P3: sleep / proposals / dream -------------------------------------
def cmd_sleep_auto(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    """Entry point for the external weekly timer.

    The switch is checked HERE, not by the scheduler: whoever creates the task
    should not also decide whether it may spend GPU time. Off means a clear,
    quiet no-op - an automatic job that runs because a task exists would be
    exactly the surprise this design avoids.
    """
    body = flowmod.load()
    problems = flowmod.validate(body)
    if problems:
        raise model.EngramError("自动运行取消：流程校验失败 - " + "；".join(problems[:3]))
    if not flowmod.auto_enabled(body):
        if as_json:
            _emit_json({"status": "disabled",
                        "reason": "p3b/flow.json 里 modes.auto.enabled=false"})
            return 0
        print("自动睡眠未启用：把 p3b/flow.json 的 modes.auto.enabled 设为 true 才会跑")
        return 0
    settings = flowmod.mode_settings(body, "auto")
    budget = args.budget or int(settings.get("summarize_limit_minutes", 180))
    report = sleep.run_sleep(
        paths,
        budget=budget,
        dry_run=args.dry_run,
        p3b_config=Path(args.p3b_config) if args.p3b_config else None,
        flow=body,
    )
    if as_json:
        _emit_json(report)
        return 0
    print(f"自动睡眠 {report['run']} · {report['status']}")
    for job in report["jobs"]:
        if job["status"] in ("applied", "proposal", "failed"):
            print(f"  {job['name']:<14} {job['status']:<9} {job.get('reason') or ''}")
    return 0


def cmd_sleep_run(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    # A flow file is optional: without one the built-in stage order is used,
    # which is exactly the behaviour before flows existed.
    flow_body = None
    if args.flow:
        flow_body = flowmod.load(Path(args.flow))
        problems = flowmod.validate(flow_body)
        if problems:
            raise model.EngramError(
                "流程文件校验失败，拒绝执行：" + "；".join(problems[:3])
            )
    elif flowmod.default_path().exists():
        candidate = flowmod.load()
        if not flowmod.validate(candidate):
            flow_body = candidate
    report = sleep.run_sleep(
        paths,
        budget=args.budget,
        stale_days=args.stale_days,
        correction_threshold=args.correction_threshold,
        dry_run=args.dry_run,
        run_id=args.run,
        resume=args.run is not None,
        p3b_config=Path(args.p3b_config) if args.p3b_config else None,
        skip_emergence=args.no_emergence,
        flow=flow_body,
    )
    if as_json:
        _emit_json(report)
        return 0
    print(f"run {report['run']} · {report['status']} · remaining {report['remaining']}")
    for job in report["jobs"]:
        extra = f" — {job['reason']}" if job.get("reason") else ""
        if job["status"] in ("applied", "proposal"):
            extra = (
                f" scanned={job['scanned']} changed={job['changed']}"
                f" proposals={job['proposals']}"
            )
        print(f"  {job['name']:<20} {job['status']:<9}{extra}")
    print(f"reviewed {report['reviewed']} · rejected {report['rejected']}")
    if report["status"] == "paused":
        print(f"next: engram sleep run --run {report['run']}    # 续跑")
    return 0


def cmd_sleep_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        rows = sleep.list_runs(store, limit=args.limit)
    if as_json:
        _emit_json(rows)
        return 0
    for row in rows:
        print(f"{row['id']}  {row['status']:<8} {row['started_at']}  budget={row['budget']}")
    return 0


def cmd_sleep_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        run = sleep.show_run(store, args.run)
    if as_json:
        _emit_json(run)
        return 0
    print(f"{run['id']}  {run['status']}  budget={run['budget']}")
    print(f"started {run['started_at']}  finished {run['finished_at'] or '-'}")
    for job in run["jobs"]:
        print(f"  {job['name']:<20} {job['status']:<9} {job.get('reason', '')}")
    return 0


def cmd_dream(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        report = sleep.dream_report(store, run_id=args.run)
    if as_json:
        _emit_json(report)
        return 0
    sys.stdout.write(sleep.render_dream(report))
    return 0


# -- P3c: flow / pool --------------------------------------------------
def cmd_flow_validate(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    flow = flowmod.load(Path(args.file) if args.file else None)
    models = None
    if args.check_models:
        models = _p3b_model_names(paths)
    problems = flowmod.validate(flow, models=models)
    if as_json:
        _emit_json({"ok": not problems, "problems": problems})
        return 0 if not problems else 1
    if problems:
        for problem in problems:
            print(f"✗ {problem}")
        return 1
    print("✓ 流程校验通过")
    print(flowmod.describe(flow))
    return 0


def cmd_flow_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    flow = flowmod.load(Path(args.file) if args.file else None)
    if as_json:
        _emit_json(flow)
        return 0
    print(flowmod.describe(flow))
    if not flowmod.auto_enabled(flow):
        print("  auto: 已关闭（默认）；用 flow.json 里 modes.auto.enabled=true 打开")
    return 0


def _p3b_model_names(paths: EngramPaths) -> list[str]:
    """Model names the local worker can run right now (settings override template)."""
    return models_mod.role_names(paths.home)


# -- models: local p3b paths ------------------------------------------
def _model_state(paths: EngramPaths) -> "models_mod.ModelState":
    return models_mod.effective(paths.home)


def _print_model_state(state: "models_mod.ModelState") -> None:
    status = "可用" if state.available else "不可用"
    print(f"本地模型：{status}" + (f"（{state.reason}）" if not state.available else ""))
    print(f"  模板  {state.config_path}")
    print(f"  设置  {state.settings_path}")
    root_note = "  [不存在]" if state.root and not state.root_exists else ""
    print(f"  根目录 {state.root or '（未设置）'}{root_note}")
    print(f"  server {state.server_exe or '（未配置）'}")
    if state.roles:
        print()
        for role in state.roles:
            mark = "✓" if role.path and role.exists else "✗"
            name = role.name + ("*" if role.required else "")
            size = models_mod.human_bytes(role.size_bytes)
            mmproj = f"  mmproj={role.mmproj}" if role.mmproj else ""
            print(f"  {mark} {name:<14} {size:>9}  [{role.source}]  {role.path}{mmproj}")
    if state.problems:
        print()
        for problem in state.problems:
            mark = "!" if problem["level"] == "error" else "-"
            print(f"  {mark} {problem['message']}")


def cmd_models_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    state = _model_state(paths)
    if as_json:
        _emit_json(state.to_dict())
        return 0
    _print_model_state(state)
    return 0


def cmd_models_scan(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    root = args.root
    if not root:
        state = _model_state(paths)
        root = state.root or state.common_root
        if not root:
            raise model.EngramError("需要提供要扫描的目录（--root），或先设置 models.root")
    result = models_mod.scan_root(root)
    if as_json:
        _emit_json(result)
        return 0
    print(f"扫描 {result['root']}（深度 ≤ {result['max_depth']}）")
    if not result["files"]:
        print("  没有找到 .gguf 文件")
        return 0
    for item in result["files"]:
        kind = "投影" if item["is_mmproj"] else "模型"
        print(f"  [{kind}] {models_mod.human_bytes(item['size_bytes']):>9}  {item['rel_path']}")
    if result["truncated"]:
        print(f"  ! 结果超过 {models_mod.SCAN_LIMIT} 个，已截断")
    print(f"共 {len(result['files'])} 个文件")
    return 0


def cmd_models_validate(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    state = _model_state(paths)
    if as_json:
        _emit_json(
            {
                "ok": state.available,
                "reason": state.reason,
                "problems": state.problems,
                "roles": [role.name for role in state.roles if role.path],
            }
        )
        return 0 if state.available else 1
    if state.available:
        print("✓ 本地模型配置可用")
        print(f"  角色: {', '.join(state.role_names()) or '（无）'}")
        return 0
    for problem in state.problems:
        mark = "✗" if problem["level"] == "error" else "!"
        print(f"{mark} {problem['message']}")
    return 1


def _split_assignment(item: str, *, flag: str) -> tuple[str, str]:
    if "=" not in item:
        raise model.EngramError(f"{flag} 需要 角色=路径 的形式：{item!r}")
    role, value = item.split("=", 1)
    if not role.strip():
        raise model.EngramError(f"{flag} 缺少角色名：{item!r}")
    return role.strip(), value.strip()


def cmd_models_set(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    updates: dict[str, dict[str, Any]] = {}
    for item in args.path or []:
        role, value = _split_assignment(item, flag="--path")
        updates.setdefault(role, {})["path"] = value
    for item in args.mmproj or []:
        role, value = _split_assignment(item, flag="--mmproj")
        updates.setdefault(role, {})["mmproj"] = value
    for role in args.clear or []:
        updates.setdefault(role.strip(), {})["path"] = None
        updates[role.strip()]["mmproj"] = None
    if args.root is None and args.server_exe is None and not updates:
        raise model.EngramError("没有要修改的项：用 --root / --server-exe / --path / --mmproj")
    root: Any = args.root if args.root is not None else models_mod.UNSET
    exe: Any = args.server_exe if args.server_exe is not None else models_mod.UNSET
    state, changes = models_mod.apply(
        paths.home, root=root, server_exe=exe, role_paths=updates or None
    )
    if as_json:
        _emit_json({"state": state.to_dict(), "changes": changes})
        return 0
    for change in changes:
        if change["key"].startswith("models"):
            before = "（空）" if change["before"] is None else change["before"]
            after = "（空）" if change["after"] is None else change["after"]
            print(f"  {change['key']}: {before} → {after}")
    if not any(change["key"].startswith("models") for change in changes):
        print("（配置没有变化）")
    print()
    _print_model_state(state)
    return 0 if state.available else 1


def cmd_models_rebase(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    state, changes = models_mod.rebase(paths.home, args.root)
    if as_json:
        _emit_json({"state": state.to_dict(), "changes": changes})
        return 0
    print(f"已把路径改为相对 {args.root}（文件未移动）")
    for change in changes:
        if change["key"].startswith("models.paths"):
            print(f"  {change['key']}: {change['after']}")
    return 0


def _confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    answer = input(prompt + " [y/N] ").strip().lower()
    return answer in ("y", "yes")


def _print_migration_plan(plan: "models_mod.MigrationPlan") -> None:
    print(f"迁移目标：{plan.dest_root}")
    print(f"当前根目录：{plan.current_root or '（未设置）'}")
    for item in plan.files:
        action = {"copy": "复制", "skip": "已存在(跳过)", "conflict": "冲突"}[item.action]
        print(f"  [{action}] {item.role}.{item.kind}  {models_mod.human_bytes(item.size)}")
        print(f"      {item.source}")
        print(f"   →  {item.target}")
    print(
        f"合计：{len(plan.files)} 个文件，需复制 {models_mod.human_bytes(plan.total_bytes)}"
        f"，跳过 {models_mod.human_bytes(plan.skip_bytes)}"
    )
    if plan.free_bytes is not None:
        print(f"目标磁盘可用：{models_mod.human_bytes(plan.free_bytes)}")
    for warning in plan.warnings:
        print(f"  ! {warning}")
    for error in plan.errors:
        print(f"  ✗ {error}")


def cmd_models_migrate(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    state = _model_state(paths)
    plan = models_mod.plan_migration(state, args.to, overwrite=args.overwrite)
    if args.dry_run:
        if as_json:
            _emit_json(plan.to_dict())
            return 0 if plan.ok else 1
        _print_migration_plan(plan)
        return 0 if plan.ok else 1
    if plan.errors:
        for error in plan.errors:
            print(f"✗ {error}", file=sys.stderr)
        return 1
    if not args.yes:
        if as_json:
            raise model.EngramError("已取消：批量迁移需要 --yes")
        _print_migration_plan(plan)
        if not _confirm("开始迁移？"):
            print("已取消")
            return 1
    if not as_json:
        _print_migration_plan(plan)

    def progress(done: int, total: int, name: str) -> None:
        if not as_json:
            percent = done * 100 // total if total else 100
            print(
                f"  {name}  {models_mod.human_bytes(done)} / "
                f"{models_mod.human_bytes(total)}（{percent}%）"
            )

    report = models_mod.migrate(plan, paths.home, move=args.move, progress=progress)
    if as_json:
        _emit_json(report)
        return 0 if report["status"] == "done" else 1
    if report["status"] == "done":
        print(
            f"✓ 已迁移 {report['files_done']} 个文件到 {report['dest_root']}"
            f"（{models_mod.human_bytes(report['bytes_done'])}）"
        )
        if report["deleted"]:
            print(f"  已删除源文件 {len(report['deleted'])} 个")
        for kept in report["kept"]:
            print(f"  ! 源文件未能删除（可稍后手动清理）: {kept}")
        print("  设置已指向新根目录；用 `engram models show` 复核")
        return 0
    print(f"✗ {report['error']}", file=sys.stderr)
    return 1


def cmd_pool_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    payload = _read_json_argument(args.input)
    with Store(paths) as store:
        outcome = pool.add_batch(store, payload)
    if as_json:
        _emit_json(outcome)
        return 0
    print(
        f"打标入库 source={outcome['source']} 新增={outcome['added']}"
        f" 更新={outcome['updated']} 未变={outcome['unchanged']}"
    )
    return 0


def cmd_pool_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        rows = pool.list_entries(store, state=args.state, limit=args.limit)
    if as_json:
        _emit_json(rows)
        return 0
    if not rows:
        print("睡眠池为空")
        return 0
    for row in rows:
        age = f"{row['age_days']:.1f}d" if row["age_days"] is not None else "-"
        print(
            f"{row['id']}  {row['state']:<8} {row['tag'] or '-':<12}"
            f" {row['source']:<6} {age:>6}  {row['experience_id']}"
        )
    return 0


def cmd_pool_drop(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        row = pool.drop(store, args.entry, reason=args.reason or "")
    if as_json:
        _emit_json(row)
        return 0
    print(f"{row['id']} -> {row['state']}（{row['reason'] or '-'}）")
    return 0


def cmd_proposal_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        rows = sleep.list_proposals(store, status=args.status, limit=args.limit)
    if as_json:
        _emit_json(rows)
        return 0
    for row in rows:
        marker = "[DRAFT] " if row.get("is_draft") else ""
        print(f"{marker}{row['id']}  {row['kind']:<14} {row['status']:<14} {row['subject'] or '-'}")
    return 0


def cmd_proposal_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        rows = [row for row in sleep.list_proposals(store, limit=1000) if row["id"] == args.proposal]
    if not rows:
        raise model.EngramError(f"提案不存在: {args.proposal}")
    proposal = rows[0]
    if as_json:
        _emit_json(proposal)
        return 0
    print(f"{proposal['id']}  {proposal['kind']}  {proposal['status']}")
    print(f"subject  {proposal['subject'] or '-'}")
    print(f"confidence {proposal['confidence']}")
    print("payload:")
    print(json.dumps(proposal["payload"], ensure_ascii=False, indent=2, sort_keys=True))
    if proposal.get("reviewer"):
        print("reviewer:")
        print(json.dumps(proposal["reviewer"], ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def cmd_proposal_decide(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        outcome = sleep.decide_proposal(
            store, args.proposal, approve=(args.proposal_command == "approve")
        )
    if as_json:
        _emit_json(outcome)
    else:
        print(f"{outcome['proposal']} -> {outcome['status']} ({outcome['kind']})")
    return 0


# -- P4: publish / import ---------------------------------------------
def _require_publish_supported(host: str) -> None:
    if host not in publish.SUPPORTED_HOSTS:
        raise model.EngramError(
            f"宿主 {host} 的发布尚未支持（已支持：{', '.join(publish.SUPPORTED_HOSTS)}）；"
            "用 --target 显式指定文件仍可发布"
        )


def cmd_publish_plan(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    if args.target is None:
        _require_publish_supported(host)
    with Store(paths) as store:
        plan = publish.plan(
            store, host, target=args.target, mode=args.mode
        )
    payload = plan.summary()
    if as_json:
        _emit_json(payload)
        return 0
    print(f"target   {payload['target']}")
    print(f"changed  {payload['changed']}  created={payload['created']}  newline={payload['newline']}")
    print(f"block    {payload['block_hash']}  mode={payload['mode']}  v={payload['version']}")
    print(f"before   {payload['before_hash']}")
    if not payload["changed"]:
        print("already up to date")
    return 0


def cmd_publish_apply(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    if args.target is None:
        _require_publish_supported(host)
    with Store(paths) as store:
        plan = publish.plan(
            store, host, target=args.target, mode=args.mode
        )
        outcome = publish.apply(store, plan, expected_hash=args.expect)
    if as_json:
        _emit_json(outcome)
    else:
        print(f"{outcome['status']}  {outcome['target']}")
        if outcome.get("backup"):
            print(f"backup   {outcome['backup']}")
    return 0


def cmd_publish_verify(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    target = args.target
    if target is None:
        candidate = publish.candidate_target(host)
        if candidate is None:
            raise model.EngramError(f"宿主 {host} 没有已知的原生面路径：请用 --target")
        target = str(candidate)
    with Store(paths) as store:
        result = publish.verify_file(store, host, target)
    if as_json:
        _emit_json(result)
    else:
        status = "OK" if result["ok"] else "FAIL"
        print(
            f"{status} {host} mode={result.get('mode')} v={result.get('version')} "
            f"block={result.get('block_hash')} {result.get('reason')}"
        )
    return 0 if result["ok"] else 1


def cmd_persona_import(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    incoming = import_persona.load_persona_source(args.source)
    with Store(paths) as store:
        current_persona = persona.require_persona(store, host)
        changes = import_persona.diff_fields(current_persona["body"], incoming)
        if not args.merge:
            payload = {
                "status": "dry_run",
                "persona": current_persona["id"],
                "changes": changes,
                "hint": "加 --merge --accept <字段,...> 才会写入",
            }
        else:
            accept = [item.strip() for item in (args.accept or "").split(",") if item.strip()]
            if not accept:
                raise model.EngramError(
                    "--merge 需要 --accept：列出要采纳的字段（"
                    + "|".join(change["field"] for change in changes)
                    + "）"
                )
            payload = import_persona.merge(
                store, current_persona["id"], incoming, accept=accept
            )
    if as_json:
        _emit_json(payload)
        return 0
    print(f"persona {payload['persona']}  status={payload['status']}")
    for change in payload["changes"]:
        marker = "*" if change["field"] in payload.get("applied", []) else " "
        print(f" {marker} {change['field']}: {change['before']!r} -> {change['after']!r}")
    if payload["status"] == "dry_run":
        print("dry run：加 --merge --accept <字段,...> 才会写入")
    return 0


def cmd_publish_rollback(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        outcome = publish.rollback(store, args.target, to=args.to)
    if as_json:
        _emit_json(outcome)
    else:
        print(f"{outcome['status']}  {outcome['target']}")
        print(f"restored {outcome['restored_hash']}  (removed {outcome['removed_backup']})")
        print(f"remaining backups: {outcome['remaining_backups']}")
    return 0


def cmd_forget(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    with Store(paths) as store:
        if args.purge and not args.yes:
            facts = forget.impact(store, args.node_id)
            payload = {"status": "needs_confirmation", "impact": facts}
            if as_json:
                _emit_json(payload)
            else:
                print(f"purge 将删除 {facts['node']}（{facts['type']}）")
                print(f"  证据 {facts['evidence']} 条，入边 {facts['edges_in']}，出边 {facts['edges_out']}")
                if facts["neighbours_affected"]:
                    print("  受影响的其它节点：" + ", ".join(facts["neighbours_affected"][:10]))
                print("  episode 文件保留；确认后加 --yes")
            return 1
        outcome = forget.forget(
            store, args.node_id, purge=args.purge, confirm=args.yes, reason=args.reason
        )
    if as_json:
        _emit_json(outcome)
    else:
        print(f"{outcome['status']}  {outcome['node']}  ({outcome['mode']})")
        if outcome.get("note"):
            print(outcome["note"])
        if outcome.get("next"):
            print(outcome["next"])
    return 0


def _resolve_host(args: argparse.Namespace, paths: EngramPaths) -> str:
    return host_for_command(paths, getattr(args, "host", None))


def cmd_persona_init(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    body = _read_json_argument(args.input) if args.input else None
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        persona_id = persona.ensure_persona(
            store, host, args.name, role=args.role, body=body, activate=not args.draft
        )
        node = store.require_node(persona_id)
    if as_json:
        _emit_json(node)
    else:
        print(persona_id)
    return 0


def cmd_persona_activate(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        persona_id, version = persona.activate_persona(store, host, by="cli")
    if as_json:
        _emit_json({"persona": persona_id, "host": host, "version": version})
    else:
        print(f"{persona_id} -> v{version}")
    return 0


def cmd_persona_retire(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        persona_id, version = persona.retire_persona(
            store, host, reason=args.reason, by="cli"
        )
    if as_json:
        _emit_json({"persona": persona_id, "host": host, "status": "deprecated", "version": version})
    else:
        print(f"{persona_id} -> 已停用（v{version}）")
    return 0


def cmd_persona_restore(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        persona_id, version = persona.restore_persona(store, host, by="cli")
    if as_json:
        _emit_json({"persona": persona_id, "host": host, "status": "draft", "version": version})
    else:
        print(f"{persona_id} -> 已恢复为草稿（v{version}），确认后 engram persona activate")
    return 0


def cmd_persona_show(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        state = persona.resolve(store, host)
        mode = state.mode
        version = state.version or 1
        text = persona.render_text(
            state.persona, mode=mode, overlay=state.overlay, version=version
        )
    if as_json:
        _emit_json(
            {
                "persona": state.persona,
                "mode": mode,
                "version": version,
                "overlay": state.overlay["id"] if state.overlay else None,
                "rendered": text,
            }
        )
        return 0
    sys.stdout.write(text)
    return 0


def cmd_persona_set(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    body = _read_json_argument(args.input)
    with Store(paths) as store:
        state = persona.resolve(store, host)
        version = persona.save_persona(
            store, state.persona["id"], body, reason=args.reason
        )
    if as_json:
        _emit_json({"persona": state.persona["id"], "version": version})
    else:
        print(f"{state.persona['id']} -> v{version}")
    return 0


def cmd_persona_mode(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        version = persona.set_mode(store, host, args.mode)
        state = persona.resolve(store, host)
    payload = {"host": host, "mode": args.mode, "version": version, "persona": state.persona["id"]}
    if as_json:
        _emit_json(payload)
    else:
        print(f"{host} -> {args.mode} (v{version})")
    return 0


def cmd_persona_overlay_add(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    body = _read_json_argument(args.input)
    with Store(paths) as store:
        overlay_id = persona.overlay_add(store, host, body)
    if as_json:
        _emit_json({"overlay": overlay_id})
    else:
        print(overlay_id)
    return 0


def cmd_persona_overlay_list(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        overlays = persona.overlay_list(store, host)
        applied = persona.applied_overlay(
            store, persona.require_persona(store, host)["id"]
        )
    applied_id = applied["id"] if applied else None
    if as_json:
        _emit_json({"overlays": overlays, "applied": applied_id})
        return 0
    for overlay in overlays:
        marker = "*" if overlay["id"] == applied_id else " "
        name = overlay["body"].get("display_name") or overlay["body"].get("name")
        print(f"{marker} {overlay['id']}  {name}")
    return 0


def cmd_persona_overlay_apply(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        persona.overlay_apply(store, host, args.overlay)
    if as_json:
        _emit_json({"host": host, "overlay": args.overlay, "applied": True})
    else:
        print(f"{host} <- {args.overlay}")
    return 0


def cmd_persona_overlay_clear(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        removed = persona.overlay_clear(store, host)
    if as_json:
        _emit_json({"host": host, "removed": removed})
    else:
        print(f"{host} cleared ({removed})")
    return 0


def cmd_persona_verify(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    host = _resolve_host(args, paths)
    with Store(paths) as store:
        if args.file:
            text = _read_text_file(args.file)
            result = persona.verify_text(store, host, text)
        else:
            result = persona.verify_internal(store, host)
    if as_json:
        _emit_json(result)
    else:
        status = "OK" if result["ok"] else "FAIL"
        print(f"{status} {host} mode={result.get('mode')} v={result.get('version')} {result.get('reason')}")
    return 0 if result["ok"] else 1


def cmd_version(args: argparse.Namespace, paths: EngramPaths, as_json: bool) -> int:
    if as_json:
        _emit_json({"version": __version__})
    else:
        print(__version__)
    return 0


# -- parser -----------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="engram",
        description="节点原生记忆：persona / 经验 / 教训",
        epilog="全局参数 --home 与 --json 可以放在任意位置。",
    )
    parser.add_argument("--home", help="数据目录（默认 ENGRAM_HOME 或 ~/.engram）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="建库并记录宿主/项目")
    init.add_argument("--host")
    init.add_argument("--project")
    init.set_defaults(handler=cmd_init)

    status = sub.add_parser("status", help="概览")
    status.set_defaults(handler=cmd_status)

    version = sub.add_parser("version", help="版本")
    version.set_defaults(handler=cmd_version)

    node = sub.add_parser("node", help="节点")
    node_sub = node.add_subparsers(dest="node_command", required=True)
    node_add = node_sub.add_parser("add")
    node_add.add_argument("--type", required=True, choices=model.NODE_TYPES)
    node_add.add_argument("--input", required=True, help="JSON 文件或 - 表示 stdin")
    node_add.add_argument("--host")
    node_add.add_argument("--project")
    node_add.add_argument("--scope", default="global", choices=model.SCOPES)
    node_add.add_argument("--status", default="draft")
    node_add.add_argument("--mode", choices=model.PERSONA_MODES)
    node_add.set_defaults(handler=cmd_node_add)
    node_show = node_sub.add_parser("show")
    node_show.add_argument("node_id")
    node_show.set_defaults(handler=cmd_node_show)
    node_list = node_sub.add_parser("list")
    node_list.add_argument("--type", choices=model.NODE_TYPES)
    node_list.add_argument("--status", choices=model.STATUSES)
    node_list.add_argument("--host")
    node_list.add_argument("--project")
    node_list.add_argument("--limit", type=int, default=50)
    node_list.set_defaults(handler=cmd_node_list)
    node_status = node_sub.add_parser("status")
    node_status.add_argument("node_id")
    node_status.add_argument("status")
    node_status.add_argument("--reason")
    node_status.set_defaults(handler=cmd_node_status)

    edge = sub.add_parser("edge", help="边")
    edge_sub = edge.add_subparsers(dest="edge_command", required=True)
    edge_add = edge_sub.add_parser("add")
    edge_add.add_argument("src")
    edge_add.add_argument("rel")
    edge_add.add_argument("dst")
    edge_add.set_defaults(handler=cmd_edge_add)
    edge_list = edge_sub.add_parser("list")
    edge_list.add_argument("node_id")
    edge_list.add_argument("--rel")
    edge_list.add_argument("--direction", default="both", choices=("out", "in", "both"))
    edge_list.set_defaults(handler=cmd_edge_list)

    evidence = sub.add_parser("evidence", help="证据")
    evidence_sub = evidence.add_subparsers(dest="evidence_command", required=True)
    evidence_add = evidence_sub.add_parser("add")
    evidence_add.add_argument("node_id")
    evidence_add.add_argument("episode_id")
    evidence_add.add_argument("--quote")
    evidence_add.add_argument("--quote-file")
    evidence_add.set_defaults(handler=cmd_evidence_add)
    evidence_list = evidence_sub.add_parser("list")
    evidence_list.add_argument("node_id")
    evidence_list.set_defaults(handler=cmd_evidence_list)

    episode = sub.add_parser("episode", help="episode")
    episode_sub = episode.add_subparsers(dest="episode_command", required=True)
    episode_add = episode_sub.add_parser("add")
    episode_add.add_argument("file", nargs="?", help="JSONL 文件，缺省读 stdin")
    episode_add.set_defaults(handler=cmd_episode_add)
    episode_show = episode_sub.add_parser("show")
    episode_show.add_argument("episode_id")
    episode_show.add_argument("--index", type=int)
    episode_show.set_defaults(handler=cmd_episode_show)

    find = sub.add_parser("find", help="词法检索")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=20)
    find.add_argument(
        "--active-only",
        action="store_true",
        help="只返回仍在使用中的节点（排除已遗忘/失效）",
    )
    find.set_defaults(handler=cmd_find)

    explain = sub.add_parser("explain", help="节点回源 / 检索解释")
    explain.add_argument("node_id", nargs="?")
    explain.add_argument("--query")
    explain.set_defaults(handler=cmd_explain)

    cap = sub.add_parser("capture", help="捕获会话为 episode + experience")
    cap.add_argument("--from-dsh", action="store_true", help="从 DSH 会话目录读取（默认行为）")
    cap.add_argument("--file", help="已解压的 JSONL 会话文件（或 .zstd）")
    cap.add_argument("--dsh-home", help="DSH_HOME（默认环境变量或 ~/.dsh）")
    cap.add_argument("--session", help="会话 id 或唯一前缀")
    cap.add_argument("--latest", action="store_true", help="取最近修改的会话")
    cap.add_argument(
        "--include-subagents",
        action="store_true",
        help="--latest 也接受子代理会话（显式 --session/--file 总是允许）",
    )
    cap.add_argument("--host")
    cap.add_argument("--mode", choices=model.PERSONA_MODES)
    cap.add_argument("--dry-run", action="store_true")
    cap.set_defaults(handler=cmd_capture)

    recall_cmd = sub.add_parser("recall", help="检索节点卡 + persona 锚块（≤ 预算）")
    recall_cmd.add_argument(
        "--source",
        default="cli",
        choices=("cli", "hook", "console", "mcp", "test"),
        help="记账来源：区分自动注入(hook)与人肉查询(cli)",
    )
    recall_cmd.add_argument("query")
    recall_cmd.add_argument("--limit", type=int, default=8)
    recall_cmd.add_argument("--budget", type=int, default=800)
    recall_cmd.add_argument("--host")
    recall_cmd.set_defaults(handler=cmd_recall)

    anchor_cmd = sub.add_parser("anchor", help="只渲染 persona 锚块")
    anchor_cmd.add_argument("--host")
    anchor_cmd.set_defaults(handler=cmd_anchor)

    remember = sub.add_parser("remember", help="显式写一条记忆（可带 episode）")
    remember.add_argument("--type", required=True, choices=model.NODE_TYPES)
    remember.add_argument("--input", required=True, help="body JSON 文件或 -")
    remember.add_argument("--episode", help="episode JSONL 文件或 -")
    remember.add_argument("--quote")
    remember.add_argument("--host")
    remember.add_argument("--project")
    remember.add_argument("--scope", default="global", choices=model.SCOPES)
    remember.add_argument("--status", default="draft")
    remember.add_argument("--mode", choices=model.PERSONA_MODES)
    remember.set_defaults(handler=cmd_remember)

    bench = sub.add_parser("bench", help="临时库性能基准（opt-in）")
    bench.add_argument("--nodes", type=int, default=100000)
    bench.add_argument("--queries", type=int, default=200)
    bench.set_defaults(handler=cmd_bench)

    mcp = sub.add_parser("mcp", help="MCP stdio server")
    mcp.set_defaults(handler=cmd_mcp)

    serve_cmd = sub.add_parser("serve", help="本机控制台（stdlib HTTP + 浏览器 UI）")
    serve_cmd.add_argument("--port", type=int, default=8765, help="监听端口（0 = 自动选）")
    serve_cmd.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    serve_cmd.add_argument("--read-only", action="store_true", help="禁用写接口")
    serve_cmd.add_argument("--token", help="固定写操作 token（默认每次启动随机）")
    serve_cmd.add_argument(
        "--print-endpoint", action="store_true", help="启动时输出一行 JSON（端口/token），供原生 App 握手"
    )
    serve_cmd.set_defaults(handler=cmd_serve)

    hosts_cmd = sub.add_parser("hosts", help="列出宿主、检测状态与接入能力")
    hosts_cmd.add_argument("--project", help="项目目录（Cursor 等项目级宿主需要）")
    hosts_cmd.set_defaults(handler=cmd_hosts)

    install_cmd = sub.add_parser("install", help="把 Engram 接进某个宿主（引导式，可回滚）")
    install_cmd.add_argument("--host", required=True, help="宿主 id（见 engram hosts）")
    install_cmd.add_argument("--project", help="项目目录（项目级宿主）")
    install_cmd.add_argument("--md", action=argparse.BooleanOptionalAction, default=True, help="写指令文件里的协议块")
    install_cmd.add_argument("--mcp", action=argparse.BooleanOptionalAction, default=True, help="配置 MCP 服务")
    install_cmd.add_argument("--hook", action=argparse.BooleanOptionalAction, default=True, help="动态召回/捕获（仅 dsh）")
    install_cmd.add_argument("--capture", action=argparse.BooleanOptionalAction, default=True, help="hook 是否捕获会话")
    install_cmd.add_argument("--dry-run", action="store_true", help="只打印计划，不写文件")
    install_cmd.add_argument("--yes", action="store_true", help="跳过确认")
    install_cmd.add_argument("--accept-experimental", action="store_true", help="允许写实验性宿主")
    install_cmd.add_argument("--force", action="store_true", help="允许给本机未检测到的宿主预配置")
    install_cmd.set_defaults(handler=cmd_install)

    uninstall_cmd = sub.add_parser("uninstall", help="撤回 Engram 对某个宿主的改动")
    uninstall_cmd.add_argument("--host", required=True)
    uninstall_cmd.add_argument("--dry-run", action="store_true")
    uninstall_cmd.add_argument("--yes", action="store_true")
    uninstall_cmd.add_argument("--force", action="store_true", help="文件被改过时还原备份")
    uninstall_cmd.set_defaults(handler=cmd_uninstall)

    doctor_cmd = sub.add_parser("doctor", help="检查接入是否完整（含 MCP 握手）")
    doctor_cmd.add_argument("--host", help="只查一个宿主；省略则查所有已安装的")
    doctor_cmd.add_argument("--deep", action="store_true", help="真的启动 MCP 服务并握手")
    doctor_cmd.set_defaults(handler=cmd_doctor)

    models_cmd = sub.add_parser("models", help="本地模型路径：查看 / 修改 / 迁移")
    models_sub = models_cmd.add_subparsers(dest="models_command")
    models_cmd.set_defaults(handler=cmd_models_show, path=None, mmproj=None, clear=None,
                            root=None, server_exe=None)
    m_show = models_sub.add_parser("show", help="查看当前解析结果")
    m_show.set_defaults(handler=cmd_models_show)
    m_scan = models_sub.add_parser("scan", help="扫描目录下的 .gguf 文件（供下拉选择）")
    m_scan.add_argument("--root", help="要扫描的目录（默认取 models.root 或现有路径的公共根）")
    m_scan.set_defaults(handler=cmd_models_scan)
    m_validate = models_sub.add_parser("validate", help="不可用或文件缺失时退出码为 1")
    m_validate.set_defaults(handler=cmd_models_validate)
    m_set = models_sub.add_parser("set", help="修改根目录 / exe / 角色路径")
    m_set.add_argument("--root", help="模型根目录（绝对路径）")
    m_set.add_argument("--server-exe", dest="server_exe", help="llama-server 可执行文件")
    m_set.add_argument("--path", action="append", metavar="角色=路径", help="覆盖某个角色的模型文件")
    m_set.add_argument("--mmproj", action="append", metavar="角色=路径", help="覆盖某个角色的多模态投影")
    m_set.add_argument("--clear", action="append", metavar="角色", help="让该角色回到模板值")
    m_set.set_defaults(handler=cmd_models_set)
    m_rebase = models_sub.add_parser("rebase", help="把现有路径改成相对新根目录（不移动文件）")
    m_rebase.add_argument("--root", required=True, help="新的模型根目录")
    m_rebase.set_defaults(handler=cmd_models_rebase)
    m_migrate = models_sub.add_parser("migrate", help="把模型文件复制/移动到新根目录并改设置")
    m_migrate.add_argument("--to", required=True, help="迁移目标目录")
    m_migrate.add_argument("--move", action="store_true", help="校验通过后删除源文件")
    m_migrate.add_argument("--overwrite", action="store_true", help="覆盖目标处大小不同的文件")
    m_migrate.add_argument("--dry-run", action="store_true", help="只打印计划，不动文件")
    m_migrate.add_argument("--yes", action="store_true", help="跳过确认")
    m_migrate.set_defaults(handler=cmd_models_migrate)

    sleep_cmd = sub.add_parser("sleep", help="睡眠整理（快照隔离、可续跑、有预算）")
    sleep_sub = sleep_cmd.add_subparsers(dest="sleep_command", required=True)
    s_run = sleep_sub.add_parser("run")
    s_run.add_argument("--budget", type=int, default=sleep.DEFAULT_BUDGET)
    s_run.add_argument("--stale-days", type=int, default=sleep.DEFAULT_STALE_DAYS)
    s_run.add_argument(
        "--correction-threshold", type=int, default=sleep.DEFAULT_CORRECTION_THRESHOLD
    )
    s_run.add_argument("--dry-run", action="store_true")
    s_run.add_argument("--run", help="续跑指定运行 id")
    s_run.add_argument(
        "--p3b-config",
        help="P3b 本地模型流水线配置（默认 p3b/config.json；指定后即使模型缺失也会尝试）",
    )
    s_run.add_argument(
        "--no-emergence",
        action="store_true",
        help="跳过本地模型涌现（emergence）阶段，只做规则类整理",
    )
    s_run.add_argument(
        "--flow",
        help="按此流程图执行（缺省用 p3b/flow.json；不存在则用内置阶段顺序）",
    )
    s_run.set_defaults(handler=cmd_sleep_run)

    s_auto = sleep_sub.add_parser(
        "auto", help="自动睡眠（供计划任务调用；开关关闭时静默退出）"
    )
    s_auto.add_argument("--budget", type=int, default=0, help="覆盖流程里的预算")
    s_auto.add_argument("--dry-run", action="store_true")
    s_auto.add_argument("--p3b-config")
    s_auto.add_argument("--weekly", action="store_true", help="由每周计划任务调用时标记")
    s_auto.set_defaults(handler=cmd_sleep_auto)
    s_list = sleep_sub.add_parser("list")
    s_list.add_argument("--limit", type=int, default=20)
    s_list.set_defaults(handler=cmd_sleep_list)
    s_show = sleep_sub.add_parser("show")
    s_show.add_argument("run")
    s_show.set_defaults(handler=cmd_sleep_show)

    flow_cmd = sub.add_parser("flow", help="睡眠流程（节点图）：校验与查看")
    flow_sub = flow_cmd.add_subparsers(dest="flow_command", required=True)
    f_validate = flow_sub.add_parser("validate")
    f_validate.add_argument("--file", help="流程文件，缺省 p3b/flow.json（不存在则用内置默认）")
    f_validate.add_argument(
        "--check-models", action="store_true", help="同时校验节点引用的模型在 p3b 配置里存在"
    )
    f_validate.set_defaults(handler=cmd_flow_validate)
    f_show = flow_sub.add_parser("show")
    f_show.add_argument("--file")
    f_show.set_defaults(handler=cmd_flow_show)

    pool_cmd = sub.add_parser("pool", help="睡眠池：打标决定的体验条目")
    pool_sub = pool_cmd.add_subparsers(dest="pool_command", required=True)
    pool_add = pool_sub.add_parser("add", help="导入打标结果（JSON，- 表示 stdin）")
    pool_add.add_argument("--input", required=True)
    pool_add.set_defaults(handler=cmd_pool_add)
    pool_list = pool_sub.add_parser("list")
    pool_list.add_argument("--state", choices=pool.POOL_STATES)
    pool_list.add_argument("--limit", type=int, default=100)
    pool_list.set_defaults(handler=cmd_pool_list)
    pool_drop = pool_sub.add_parser("drop", help="从池中剔除（不改动 experience 本身）")
    pool_drop.add_argument("entry")
    pool_drop.add_argument("--reason", default="")
    pool_drop.set_defaults(handler=cmd_pool_drop)

    dream = sub.add_parser("dream", help="晨报：本轮做了什么、什么要人决定")
    dream.add_argument("--run")
    dream.set_defaults(handler=cmd_dream)

    proposal = sub.add_parser("proposal", help="睡眠提案")
    proposal_sub = proposal.add_subparsers(dest="proposal_command", required=True)
    p_list = proposal_sub.add_parser("list")
    p_list.add_argument("--status", choices=sleep.PROPOSAL_STATUSES)
    p_list.add_argument("--limit", type=int, default=50)
    p_list.set_defaults(handler=cmd_proposal_list)
    p_show = proposal_sub.add_parser("show")
    p_show.add_argument("proposal")
    p_show.set_defaults(handler=cmd_proposal_show)
    for name in ("approve", "deny"):
        p_decide = proposal_sub.add_parser(name)
        p_decide.add_argument("proposal")
        p_decide.set_defaults(handler=cmd_proposal_decide)

    publish_cmd = sub.add_parser("publish", help="把 persona 受管块写到宿主原生面")
    publish_sub = publish_cmd.add_subparsers(dest="publish_command", required=True)
    pub_plan = publish_sub.add_parser("plan", help="预览将写入的受管块")
    pub_plan.add_argument("--host")
    pub_plan.add_argument("--target", help="目标文件（缺省用注册表候选）")
    pub_plan.add_argument("--mode", choices=model.PERSONA_MODES)
    pub_plan.set_defaults(handler=cmd_publish_plan)
    pub_apply = publish_sub.add_parser("apply", help="写入受管块（CAS + 备份）")
    pub_apply.add_argument("--host")
    pub_apply.add_argument("--target")
    pub_apply.add_argument("--mode", choices=model.PERSONA_MODES)
    pub_apply.add_argument("--expect", help="期望的文件哈希（CAS 保护）")
    pub_apply.set_defaults(handler=cmd_publish_apply)
    pub_verify = publish_sub.add_parser("verify", help="读回文件校验受管块")
    pub_verify.add_argument("--host")
    pub_verify.add_argument("--target")
    pub_verify.set_defaults(handler=cmd_publish_verify)
    pub_rollback = publish_sub.add_parser("rollback", help="从最近一次备份恢复文件")
    pub_rollback.add_argument("--target", required=True)
    pub_rollback.add_argument("--to", help="指定备份 hash（缺省回到最近一次）")
    pub_rollback.set_defaults(handler=cmd_publish_rollback)

    forget_cmd = sub.add_parser("forget", help="让一条记忆停止被使用")
    forget_cmd.add_argument("node_id")
    forget_cmd.add_argument("--purge", action="store_true", help="永久删除节点、证据与索引（需 --yes；episode 原文保留）")
    forget_cmd.add_argument("--yes", action="store_true", help="确认不可逆删除")
    forget_cmd.add_argument("--reason", default="user forget")
    forget_cmd.set_defaults(handler=cmd_forget)

    person = sub.add_parser("persona", help="人格")
    person_sub = person.add_subparsers(dest="persona_command", required=True)
    p_init = person_sub.add_parser("init")
    p_init.add_argument("--host")
    p_init.add_argument("--name", required=True)
    p_init.add_argument("--role", default="")
    p_init.add_argument("--input")
    p_init.add_argument(
        "--draft", action="store_true", help="只建草稿，不启用（启用才进入注入）"
    )
    p_init.set_defaults(handler=cmd_persona_init)
    p_show = person_sub.add_parser("show")
    p_show.add_argument("--host")
    p_show.set_defaults(handler=cmd_persona_show)
    p_set = person_sub.add_parser("set")
    p_set.add_argument("--host")
    p_set.add_argument("--input", required=True)
    p_set.add_argument("--reason", default="update")
    p_set.set_defaults(handler=cmd_persona_set)
    p_activate = person_sub.add_parser("activate", help="把草稿人格启用（进入注入）")
    p_activate.add_argument("--host")
    p_activate.set_defaults(handler=cmd_persona_activate)
    p_retire = person_sub.add_parser("retire", help="停用生效中的人格（停止注入，保留版本）")
    p_retire.add_argument("--host")
    p_retire.add_argument("--reason", default="retire")
    p_retire.set_defaults(handler=cmd_persona_retire)
    p_restore = person_sub.add_parser("restore", help="把已停用的人格恢复成草稿")
    p_restore.add_argument("--host")
    p_restore.set_defaults(handler=cmd_persona_restore)
    p_mode = person_sub.add_parser("mode")
    p_mode.add_argument("mode", choices=model.PERSONA_MODES)
    p_mode.add_argument("--host")
    p_mode.set_defaults(handler=cmd_persona_mode)
    p_verify = person_sub.add_parser("verify")
    p_verify.add_argument("--host")
    p_verify.add_argument("--file")
    p_verify.set_defaults(handler=cmd_persona_verify)
    p_import = person_sub.add_parser("import", help="从宿主文件或 JSON 合并 persona（默认 dry-run）")
    p_import.add_argument("--host")
    p_import.add_argument("--from", dest="source", required=True, help="JSON 或含受管块的文件")
    p_import.add_argument("--merge", action="store_true")
    p_import.add_argument("--accept", help="要采纳的字段，逗号分隔")
    p_import.set_defaults(handler=cmd_persona_import)

    overlay = person_sub.add_parser("overlay")
    overlay_sub = overlay.add_subparsers(dest="overlay_command", required=True)
    o_add = overlay_sub.add_parser("add")
    o_add.add_argument("--host")
    o_add.add_argument("--input", required=True)
    o_add.set_defaults(handler=cmd_persona_overlay_add)
    o_list = overlay_sub.add_parser("list")
    o_list.add_argument("--host")
    o_list.set_defaults(handler=cmd_persona_overlay_list)
    o_apply = overlay_sub.add_parser("apply")
    o_apply.add_argument("--host")
    o_apply.add_argument("--overlay", required=True)
    o_apply.set_defaults(handler=cmd_persona_overlay_apply)
    o_clear = overlay_sub.add_parser("clear")
    o_clear.add_argument("--host")
    o_clear.set_defaults(handler=cmd_persona_overlay_clear)

    return parser


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdio()
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        rest, home, as_json = _split_global_flags(raw)
    except model.EngramError as exc:
        print(f"engram: {exc}", file=sys.stderr)
        return 1
    parser = build_parser()
    args = parser.parse_args(rest)
    paths = resolve_paths(home if home is not None else args.home)
    # Store() creates the home directory and an empty database, so a typo'd
    # --home used to look like an initialized but empty library. Only `init`
    # may create the database; commands that do not touch it stay exempt.
    if args.command not in _DB_OPTIONAL_COMMANDS and not paths.db.exists():
        print(
            f"engram: 数据库不存在：{paths.db}\n"
            f"先运行 `python -m engram init --home {paths.home}`",
            file=sys.stderr,
        )
        return 2
    try:
        return int(args.handler(args, paths, as_json))
    except model.EngramError as exc:
        print(f"engram: {exc}", file=sys.stderr)
        return 1
    except sqlite3.Error as exc:
        print(f"engram: 数据库错误: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
