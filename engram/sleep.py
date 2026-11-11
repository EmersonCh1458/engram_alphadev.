"""Sleep: offline consolidation over an immutable snapshot.

The sleep process never reasons about the live database directly. It freezes
a snapshot with `VACUUM INTO`, reads it with `PRAGMA query_only=ON`, decides,
and then writes results back through the normal Store API (so the evidence
gate and status vocabulary still apply).

Two kinds of output, deliberately separated:

* **automatic** work only makes safe, reversible status changes or creates a
  new draft node that asserts nothing (`expired`, `superseded`, perception
  drafts).
* **review** work writes a `proposal` row and changes nothing. A deterministic
  second pass (`review_proposal`) re-checks the evidence it cites; only
  `accepted` proposals reach the human queue.

Jobs that would need a language model (lesson extraction, insight
abstraction, persona evolution) are recorded as skipped with a reason
instead of producing plausible-looking garbage.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import models as models_mod
from . import provenance
from .config import EngramPaths
from .db import close_quietly, ensure_schema
from .model import (
    EngramError,
    content_hash,
    new_id,
    node_text,
    now_iso,
    validate_status,
)
from .store import Store

DEFAULT_BUDGET = 200
DEFAULT_STALE_DAYS = 30
DEFAULT_CORRECTION_THRESHOLD = 3

RUN_STATUSES = ("running", "paused", "done", "failed")
PROPOSAL_STATUSES = ("pending_review", "accepted", "rejected", "approved", "denied")

# The emergence job is the only one that needs a language model. It lives in
# `p3b/` (a standalone llama.cpp worker) and is driven as a subprocess so the
# core package keeps zero third-party dependencies and can still be imported
# on a machine with no GPU.
P3B_DIR = Path(__file__).resolve().parents[1] / "p3b"
P3B_TIMEOUT_S = 6 * 60 * 60


@dataclass
class JobResult:
    name: str
    status: str  # applied | proposal | skipped | failed
    scanned: int = 0
    changed: int = 0
    proposals: int = 0
    detail: dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "name": self.name,
            "status": self.status,
            "scanned": self.scanned,
            "changed": self.changed,
            "proposals": self.proposals,
        }
        if self.detail:
            payload["detail"] = self.detail
        if self.reason:
            payload["reason"] = self.reason
        return payload


# -- snapshot ---------------------------------------------------------
class Snapshot:
    """Read-only view of one consistent moment of the live database.

    The snapshot file is a full copy of memory in plaintext, so it lives next
    to the database (same permissions as the store), is never recorded as an
    absolute path, and is deleted when the run finishes.
    """

    def __init__(self, path: Path, conn: sqlite3.Connection) -> None:
        self.path = path
        self.conn = conn
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        close_quietly(self.conn)
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def __enter__(self) -> "Snapshot":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self.close()
        return False

    def nodes(self, *, node_type: str | None = None, status: str | None = None,
              after: tuple[str, str] | None = None,
              limit: int = 100_000) -> list[dict[str, Any]]:
        """Keyset pagination on (updated_at, id).

        Offset pagination is wrong here: a run changes the status of the rows
        it scans, so the row set shifts underneath the cursor and entries are
        silently skipped. `after` is the last (updated_at, id) seen.
        """
        clauses: list[str] = []
        params: list[Any] = []
        if node_type is not None:
            clauses.append("type = ?")
            params.append(node_type)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if after is not None:
            clauses.append("(updated_at > ? OR (updated_at = ? AND id > ?))")
            params.extend([after[0], after[0], after[1]])
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self.conn.execute(
            "SELECT * FROM node" + where
            + " ORDER BY updated_at, id LIMIT ?",
            params,
        ).fetchall()
        return [_decode(row) for row in rows]

    def evidence_count(self, node_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM node_evidence WHERE node_id = ?", (node_id,)
        ).fetchone()
        return int(row[0])

    def episodes(self, node_id: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT episode_id FROM node_evidence WHERE node_id = ?", (node_id,)
        ).fetchall()
        return [str(row[0]) for row in rows]


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    node = dict(row)
    node["body"] = json.loads(node["body"])
    return node


def take_snapshot(paths: EngramPaths, conn: sqlite3.Connection) -> Snapshot:
    """Freeze a consistent copy next to the database; caller must close it.

    The copy holds every memory in plaintext, so it is written under
    `paths.home` (same ACL as the store) and removed by `Snapshot.close()`.
    """
    paths.home.mkdir(parents=True, exist_ok=True)
    target = paths.home / f"sleep-snapshot-{uuid.uuid4().hex[:12]}.db"
    try:
        conn.execute(f"VACUUM INTO '{str(target).replace(chr(39), chr(39) * 2)}'")
        snap_conn = sqlite3.connect(str(target))
        snap_conn.row_factory = sqlite3.Row
        snap_conn.execute("PRAGMA query_only=ON")
    except BaseException:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return Snapshot(target, snap_conn)


# -- jobs -------------------------------------------------------------
def _age_days(updated_at: str, now: str) -> float:
    from datetime import datetime, timezone

    def parse(value: str) -> datetime:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)

    try:
        return max(0.0, (parse(now) - parse(updated_at)).total_seconds() / 86400.0)
    except (ValueError, AttributeError):
        return 0.0


_CURSOR_TYPES = ("experience",)


def _advance(cursor: dict[str, Any], batch: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    """Keyset cursor: remember the last (updated_at, id) of this batch."""
    if not batch:
        return {"done": True}
    last = batch[-1]
    state = {"after": [str(last["updated_at"]), str(last["id"])]}
    if len(batch) < limit:
        state["done"] = True
    return state


def _after(cursor: dict[str, Any]) -> tuple[str, str] | None:
    value = cursor.get("after")
    if isinstance(value, list) and len(value) == 2:
        return str(value[0]), str(value[1])
    return None


def job_decay(
    snapshot: Snapshot,
    store: Store,
    *,
    cursor: dict[str, Any],
    limit: int,
    now: str,
    stale_days: int,
    dry_run: bool,
    run_id: str = "",
) -> tuple[JobResult, dict[str, Any]]:
    """Retire old drafts that never got evidence. Never deletes.

    Experience cards are exempt: capture deliberately leaves a card as draft
    when it cannot quote a safe episode fragment, and the card still holds a
    whole session's work. Expiring it would throw that away.
    """
    batch = snapshot.nodes(status="draft", after=_after(cursor), limit=limit)
    result = JobResult("decay", "applied")
    for node in batch:
        result.scanned += 1
        if node["type"] in _CURSOR_TYPES:
            continue
        if snapshot.evidence_count(node["id"]) > 0:
            continue
        if _age_days(str(node["updated_at"]), now) < stale_days:
            continue
        if not dry_run:
            store.set_status(
                node["id"],
                "expired",
                reason=f"sleep:decay>{stale_days}d",
                source="sleep",
            )
        result.changed += 1
    result.detail = {"stale_days": stale_days, "dry_run": dry_run, "exempt": list(_CURSOR_TYPES)}
    return result, _advance(cursor, batch, limit)


def _claim_key(node: dict[str, Any]) -> tuple[str, str, str] | None:
    body = node["body"]
    subject = str(body.get("subject", "")).strip()
    predicate = str(body.get("predicate", "")).strip()
    obj = str(body.get("object", "")).strip()
    if not (subject and predicate and obj):
        return None
    return subject, predicate, obj


def job_dedupe(
    snapshot: Snapshot,
    store: Store,
    *,
    cursor: dict[str, Any],
    limit: int,
    now: str,
    dry_run: bool,
    run_id: str = "",
) -> tuple[JobResult, dict[str, Any]]:
    """Duplicate claims become a review proposal, not a silent supersede.

    Nothing in P2/P3 verifies a claim, so merging is a judgement call: the
    proposal carries both sides and the human merges.
    """
    batch = snapshot.nodes(node_type="claim", status="current", after=_after(cursor), limit=limit)
    result = JobResult("dedupe", "proposal")
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for node in batch:
        result.scanned += 1
        key = _claim_key(node)
        if key is None:
            continue
        groups.setdefault(key, []).append(node)
    for key, members in groups.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda item: (str(item["updated_at"]), item["id"]), reverse=True)
        payload = {
            "subject": key[0],
            "predicate": key[1],
            "object": key[2],
            "keep": members[0]["id"],
            "merge": [member["id"] for member in members[1:]],
            "sides": [
                {
                    "node": member["id"],
                    "object": key[2],
                    "evidence": snapshot.episodes(member["id"]),
                    "updated_at": member["updated_at"],
                }
                for member in members
            ],
        }
        if not dry_run:
            record_proposal(
                store,
                run_id=run_id,
                kind="duplicate_claim",
                subject=f"{key[0]} · {key[1]}",
                payload=payload,
                confidence=0.6,
            )
        result.proposals += 1
    result.detail = {"duplicate_groups": result.proposals}
    return result, _advance(cursor, batch, limit)


def job_contradiction(
    snapshot: Snapshot,
    store: Store,
    *,
    cursor: dict[str, Any],
    limit: int,
    now: str,
    run_id: str,
    dry_run: bool,
) -> tuple[JobResult, dict[str, Any]]:
    """Same subject+predicate, different object: propose, never decide."""
    batch = snapshot.nodes(node_type="claim", status="current", after=_after(cursor), limit=limit)
    result = JobResult("contradiction", "proposal")
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for node in batch:
        result.scanned += 1
        key = _claim_key(node)
        if key is None:
            continue
        buckets.setdefault((key[0], key[1]), []).append(node)
    for (subject, predicate), members in buckets.items():
        objects = {str(member["body"].get("object", "")) for member in members}
        if len(objects) < 2:
            continue
        members.sort(key=lambda item: (str(item["updated_at"]), item["id"]), reverse=True)
        payload = {
            "subject": subject,
            "predicate": predicate,
            "sides": [
                {
                    "node": member["id"],
                    "object": str(member["body"].get("object", "")),
                    "evidence": snapshot.episodes(member["id"]),
                    "updated_at": member["updated_at"],
                }
                for member in members
            ],
        }
        if not dry_run:
            record_proposal(
                store,
                run_id=run_id,
                kind="contradiction",
                subject=f"{subject} · {predicate}",
                payload=payload,
                confidence=0.5,
            )
        result.proposals += 1
    result.detail = {"buckets": len(buckets)}
    return result, _advance(cursor, batch, limit)


def job_perception(
    snapshot: Snapshot,
    store: Store,
    *,
    cursor: dict[str, Any],
    limit: int,
    now: str,
    run_id: str,
    correction_threshold: int,
    dry_run: bool,
) -> tuple[JobResult, dict[str, Any]]:
    """Turn repeated correction/tool-error signals into `[DRAFT]` hypotheses."""
    batch = snapshot.nodes(node_type="experience", after=_after(cursor), limit=limit)
    result = JobResult("perception", "applied")
    corrected = [
        node for node in batch
        if int((node["body"].get("signals") or {}).get("corrections", 0)) >= correction_threshold
    ]
    failed = [
        node for node in batch
        if int((node["body"].get("signals") or {}).get("tool_errors", 0)) >= correction_threshold
    ]
    result.scanned = len(batch)
    for kind, members, observation in (
        (
            "correction_cluster",
            corrected,
            f"{len(corrected)} 次会话各出现 ≥{correction_threshold} 次用户纠正",
        ),
        (
            "tool_error_cluster",
            failed,
            f"{len(failed)} 次会话各出现 ≥{correction_threshold} 次工具错误",
        ),
    ):
        if not members:
            continue
        fingerprint = f"{kind}:{','.join(sorted(node['id'] for node in members))}"
        payload = {
            "kind": kind,
            "about": "session",
            "observation": observation,
            "evidence": [ep for node in members for ep in snapshot.episodes(node["id"])][:20],
            "sessions": [node["id"] for node in members],
        }
        if not dry_run:
            existing = find_proposal(store, run_id=run_id, fingerprint=fingerprint)
            if existing is None:
                node_id = store.add_node(
                    "sleep_perception",
                    {
                        "run_id": run_id,
                        "kind": kind,
                        "about": "session",
                        "observation": observation,
                        "evidence": payload["evidence"],
                        "proposed_action": "propose_lesson",
                        "confidence": 0.4,
                    },
                    host=members[0].get("host"),
                    status="draft",
                )
                record_proposal(
                    store,
                    run_id=run_id,
                    kind="perception",
                    subject=node_id,
                    payload={**payload, "perception": node_id},
                    confidence=0.4,
                    fingerprint=fingerprint,
                )
        result.changed += 1
    result.detail = {"threshold": correction_threshold, "dry_run": dry_run}
    return result, _advance(cursor, batch, limit)


# -- emergence (P3b) ---------------------------------------------------
def p3b_available(
    config: Path | None = None, home: Path | str | None = None
) -> tuple[bool, str]:
    """Whether the local reflection worker can run on this machine.

    Resolved by `engram.models`, so a path chosen in the GUI/CLI counts: the
    template (`p3b/config.json`) is a fallback, `settings.json#models` wins.
    """
    try:
        state = models_mod.effective(home, config)
    except EngramError as exc:  # a broken settings file must not crash sleep
        return False, str(exc)
    if state.available:
        return True, ""
    return False, state.reason


def job_emergence(
    snapshot: Snapshot,
    store: Store,
    *,
    cursor: dict[str, Any],
    limit: int,
    now: str,
    run_id: str,
    dry_run: bool,
    home: Path | None = None,
    p3b_config: Path | None = None,
    timeout: float = P3B_TIMEOUT_S,
) -> tuple[JobResult, dict[str, Any]]:
    """Run the local llama.cpp reflection pipeline and queue its hypotheses.

    The worker never touches the live database. It writes each accepted
    emergence to the store as a `draft` insight carrying literal evidence
    (verified by the worker, re-verified by `engram remember`), and this job
    turns that insight into an `emergence` proposal. Promotion still needs the
    deterministic review pass plus a human: a model is never allowed to decide
    that its own abstraction is true.
    """
    result = JobResult("emergence", "skipped")
    if dry_run:
        result.reason = "dry_run：本地模型推理不执行"
        return result, cursor
    if cursor.get("done"):
        result.reason = "already done"
        return result, {"done": True}
    config_path = p3b_config or (P3B_DIR / "config.json")
    home = home or store.paths.home
    ok, why = p3b_available(config_path, home)
    if not ok:
        result.reason = why
        return result, {"done": True}

    payload = models_mod.effective_payload(home, config_path)
    payload.setdefault("engram", {})["home"] = str(home)
    payload.setdefault("budget", {})["reflect_calls"] = max(1, limit)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(P3B_DIR.parent) + (
        ";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    with tempfile.TemporaryDirectory(prefix="p3b-run-") as tmp:
        run_config = Path(tmp) / "config.json"
        run_config.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        try:
            proc = _run_worker(run_config, timeout)
        except OSError as exc:
            result.status = "failed"
            result.reason = f"无法启动 worker: {exc}"
            return result, {"done": True}
    if proc.returncode != 0:
        result.status = "failed"
        result.reason = _worker_failure(proc)
        return result, {"done": True}

    parsed = _parse_worker_output(proc.stdout)
    written = [str(item) for item in parsed.get("insights", []) if item]
    general = [item for item in parsed.get("generalizations", []) if isinstance(item, dict)]
    result.scanned = int(parsed.get("summaries") or 0)
    if not written and not general:
        result.status = "applied"
        result.detail = {"insights": 0, "generalizations": 0, "tok_s": parsed.get("tok_s")}
        return result, {"done": True}

    for insight_id in written:
        node = store.get_node(insight_id)
        if node is None:
            continue
        fingerprint = content_hash({"kind": "emergence", "insight": insight_id})
        existing = find_proposal(store, run_id=run_id, fingerprint=fingerprint)
        if existing is not None:
            continue
        body = node["body"]
        record_proposal(
            store,
            run_id=run_id,
            kind="emergence",
            subject=insight_id,
            payload={
                "insight": insight_id,
                "pattern": body.get("pattern", node.get("title", "")),
                "supported_by": body.get("supported_by", []),
                "counter_hint": body.get("counter_hint", ""),
            },
            confidence=float(body.get("confidence") or 0.0),
            fingerprint=fingerprint,
        )
        result.proposals += 1

    # Generalizations do not attach to a single episode, so they cannot carry
    # a quote and must NOT be written as a node by the model. They enter the
    # queue as a proposal that names which existing nodes it would merge; a
    # human decides whether that merge actually happens.
    for item in general:
        merges = [str(node) for node in item.get("merges", []) if node]
        statement = str(item.get("statement", "")).strip()
        if not statement or len(merges) < 2:
            continue
        fingerprint = content_hash(
            {"kind": "generalization", "statement": statement, "merges": sorted(merges)}
        )
        if find_proposal(store, run_id=run_id, fingerprint=fingerprint) is not None:
            continue
        record_proposal(
            store,
            run_id=run_id,
            kind="generalization",
            subject=merges[0],
            payload={
                "statement": statement,
                "merges": merges,
                "supported_by": [str(s) for s in item.get("supported_by", []) if s],
            },
            confidence=float(item.get("confidence") or 0.0),
            fingerprint=fingerprint,
        )
        result.proposals += 1

    result.status = "proposal"
    result.detail = {
        "insights": len(written),
        "generalizations": len(general),
        "tok_s": parsed.get("tok_s"),
    }
    return result, {"done": True}


def _run_worker(config_path: Path, timeout: float) -> Any:
    import subprocess
    import sys

    return subprocess.run(
        [sys.executable, str(P3B_DIR / "worker.py"), "--config", str(config_path)],
        cwd=str(P3B_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _worker_failure(proc: Any) -> str:
    """Report the *cause*, not the first 400 bytes of llama-server chatter.

    The worker's stderr is interleaved with llama-server startup logging, so a
    plain tail can land in the middle of unrelated output. The exception line
    of a traceback is the part a human actually needs.
    """
    text = (proc.stderr or "").strip() or (proc.stdout or "").strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Exit)\b", line):
            return f"worker 退出码 {proc.returncode}：{line}"
    for line in reversed(lines):
        if "Error:" in line or "Traceback" in line:
            return f"worker 退出码 {proc.returncode}：{line}"
    return f"worker 退出码 {proc.returncode}：{text[-400:]}"


def _parse_worker_output(stdout: str) -> dict[str, Any]:
    """The worker prints one JSON object; be forgiving about stray log lines."""
    text = (stdout or "").strip()
    if not text:
        return {}
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        payload = json.loads(text[start: end + 1])
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


# -- proposals ---------------------------------------------------------
def record_proposal(
    store: Store,
    *,
    run_id: str,
    kind: str,
    subject: str | None,
    payload: dict[str, Any],
    confidence: float,
    fingerprint: str | None = None,
) -> str:
    fingerprint = fingerprint or content_hash({"kind": kind, "subject": subject, "payload": payload})
    proposal_id = new_id("prop")
    with store.tx():
        store.conn.execute(
            "INSERT OR IGNORE INTO proposal"
            " (id, run_id, kind, subject, fingerprint, payload, confidence, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                proposal_id,
                run_id,
                kind,
                subject,
                fingerprint,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                float(confidence),
                "pending_review",
                now_iso(),
            ),
        )
    row = find_proposal(store, run_id=run_id, fingerprint=fingerprint)
    return str(row["id"]) if row else proposal_id


def find_proposal(store: Store, *, run_id: str, fingerprint: str) -> dict[str, Any] | None:
    row = store.conn.execute(
        "SELECT * FROM proposal WHERE run_id = ? AND fingerprint = ?", (run_id, fingerprint)
    ).fetchone()
    return dict(row) if row else None


PROPOSAL_KINDS = ("contradiction", "duplicate_claim", "perception", "emergence", "generalization")

# Proposal kinds that may accompany a node still sitting in `draft`. An
# emergence is a P3b hypothesis: it carries literal evidence, but nothing in
# this build has judged it yet, so it must not be promoted by its own proposal.
DRAFT_PROPOSAL_KINDS = ("perception", "emergence")


def review_proposal(store: Store, proposal: dict[str, Any]) -> dict[str, Any]:
    """Deterministic second pass. It can only reject; the human decides.

    Mechanical checks only -- nothing about *meaning* is judged:

    * `kind.known`     the proposal kind is one this build understands
    * `nodes.exist`    every cited node exists
    * `episodes.provenance` every cited episode is classifiable: `live` (file
      present) or `lost` (file gone but the row was written while it existed).
      Lost evidence is **counted at lost weight**, never a rejection: it is the
      only surviving copy of that session.
    * `quote.literal`  every *live* evidence quote is still a substring of its
      episode (a lost episode has no text left to compare against)
    * `claim.sides`    a claim proposal has >= 2 sides with distinct values
    * `claim.evidence` every claim side cites at least one episode
    * `perception.session` a perception proposal cites at least one existing
      experience card and names a concrete signal
    * `emergence.insight` an emergence proposal points at an insight node
    * `emergence.evidence` that insight carries at least one evidence row
    * `evidence.nonempty` no evidence quote is blank
    * `emergence.support` a cross-session emergence names >= 2 distinct
      supporting sources; a `p3b-fact` single-session insight (provenance read
      from the node body) needs one, because its claim is only about that one
      session and its literal quote is the proof
    * `generalization.merges` a generalization merges >= 2 distinct nodes
    * `generalization.distinct_kind` those nodes exist and share one type
    * `generalization.statement` the merge states what it would collapse into
    * `draft.not_fact` a perception/emergence node is still `draft` (a hypothesis)
    """
    problems: list[str] = []
    rules: list[dict[str, Any]] = []

    def record(rule: str, passed: bool, detail: str = "") -> None:
        # `detail` explains a *failure*; on a pass it would read as an error
        # message next to a green tick, so passes are recorded without it.
        rules.append({"rule": rule, "passed": passed, "detail": "" if passed else detail})
        if not passed:
            problems.append(f"{rule}: {detail}" if detail else rule)

    payload = proposal["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    kind = str(proposal.get("kind", ""))

    record("kind.known", kind in PROPOSAL_KINDS, f"未知提案类型 {kind}")

    cited_nodes: list[str] = []
    if kind in ("contradiction", "duplicate_claim"):
        cited_nodes.extend(str(side.get("node", "")) for side in payload.get("sides", []))
    elif kind == "perception":
        cited_nodes.append(str(payload.get("perception", "")))
        cited_nodes.extend(str(item) for item in payload.get("sessions", []))
    elif kind == "emergence":
        cited_nodes.append(str(payload.get("insight", "")))
    elif kind == "generalization":
        cited_nodes.extend(str(node) for node in payload.get("merges", []))
    cited_nodes = [node for node in cited_nodes if node]

    missing = [node for node in cited_nodes if store.get_node(node) is None]
    record("nodes.exist", not missing, f"引用节点不存在: {', '.join(missing[:3])}")

    bad_episodes: list[str] = []
    bad_quotes: list[str] = []
    evidence_total = {"live": 0, "lost": 0, "unknown": 0, "weight": 0.0}
    lost_episodes: list[str] = []
    for node_id in cited_nodes:
        if node_id in missing:
            continue
        rows = store.list_evidence(node_id)
        data = provenance.classify(store.episodes, rows)
        for key in ("live", "lost", "unknown"):
            evidence_total[key] += data[key]
        evidence_total["weight"] = round(evidence_total["weight"] + data["weight"], 3)
        for evidence, row in zip(rows, data["rows"]):
            episode_id = row["episode_id"]
            if row["provenance"] == provenance.LOST:
                # The session log is gone, but this row was written while it
                # existed (a literal quote was checked at write time). It is the
                # only surviving copy, so it is counted at lost weight instead
                # of turning into a rejection.
                lost_episodes.append(episode_id)
            elif row["provenance"] == provenance.UNKNOWN:
                bad_episodes.append(episode_id)
            elif str(evidence["quote"]) not in store.episodes.text(episode_id):
                bad_quotes.append(f"{node_id}/{episode_id}")
    record(
        "episodes.provenance",
        not bad_episodes,
        f"无法判定的 episode id: {', '.join(bad_episodes[:3])}",
    )
    record("quote.literal", not bad_quotes, f"证据 quote 不在 episode 中: {', '.join(bad_quotes[:3])}")

    if kind in ("contradiction", "duplicate_claim"):
        sides = payload.get("sides") or []
        objects = {str(side.get("object", "")) for side in sides}
        record(
            "claim.sides",
            len(sides) >= 2 and len(objects) >= 2,
            f"需要 ≥2 侧且取值不同，实际 {len(sides)} 侧 {len(objects)} 种取值",
        )
        record(
            "claim.evidence",
            bool(sides) and all(side.get("evidence") for side in sides),
            "有一侧没有证据",
        )
    elif kind == "perception":
        sessions = [item for item in payload.get("sessions", []) if item]
        existing_sessions = [item for item in sessions if store.get_node(item) is not None]
        experience_sessions = [
            item for item in existing_sessions
            if (store.get_node(item) or {}).get("type") == "experience"
        ]
        record(
            "perception.session",
            bool(experience_sessions) and bool(str(payload.get("observation", "")).strip()),
            "缺少可回源的 experience 会话或观察描述",
        )
        perception_id = str(payload.get("perception", ""))
        perception = store.get_node(perception_id) if perception_id else None
        record(
            "draft.not_fact",
            perception is not None and perception["status"] == "draft",
            "感知节点必须是 draft 假设",
        )
    elif kind == "emergence":
        insight_id = str(payload.get("insight", ""))
        insight = store.get_node(insight_id) if insight_id else None
        record(
            "emergence.insight",
            insight is not None and insight.get("type") == "insight",
            "涌现提案必须指向一个 insight 节点",
        )
        evidence = store.list_evidence(insight_id) if insight is not None else []
        record(
            "emergence.evidence",
            bool(evidence),
            "涌现洞见没有任何证据",
        )
        # `quote.literal` above already proved each stored quote is a substring
        # of its episode; the empty check closes the "quote is only whitespace"
        # hole that a substring test alone would let through.
        record(
            "evidence.nonempty",
            bool(evidence) and all(str(item["quote"]).strip() for item in evidence),
            "证据 quote 为空",
        )
        # A single-session fact is not a cross-session emergence: the worker
        # marks those with `source: "p3b-fact"`, and what they claim is only
        # "this one session established X" - the literal quote is the proof.
        # A model abstraction over several sessions still needs two distinct
        # sources. The source kind is read from the *node* rather than the
        # proposal payload so a caller cannot self-declare `p3b-fact`.
        body = insight["body"] if insight is not None else {}
        source_kind = str(body.get("source", "")) if isinstance(body, dict) else ""
        single_session = source_kind == "p3b-fact"
        support = {str(item) for item in payload.get("supported_by", []) if item}
        record(
            "emergence.support",
            len(support) >= (1 if single_session else 2),
            (
                f"单会话事实（p3b-fact）至少需要 1 个来源，实际 {len(support)}"
                if single_session
                else f"涌现必须由 ≥2 个不同来源支持，实际 {len(support)}"
            ),
        )
        record(
            "draft.not_fact",
            insight is not None and insight["status"] == "draft",
            "涌现洞见必须是 draft 假设，晋升要人工裁决",
        )
    elif kind == "generalization":
        merges = [str(node) for node in payload.get("merges", []) if node]
        nodes = [store.get_node(node) for node in merges]
        record(
            "generalization.merges",
            len(set(merges)) >= 2,
            f"归纳至少合并 2 个不同节点，实际 {len(set(merges))}",
        )
        record(
            "generalization.distinct_kind",
            all(node is not None for node in nodes)
            and len({node["type"] for node in nodes if node}) == 1,
            "被合并的节点必须存在且类型一致",
        )
        record(
            "generalization.statement",
            bool(str(payload.get("statement", "")).strip()),
            "归纳缺少 statement",
        )

    verdict = "accepted" if not problems else "rejected"
    reviewer = {
        "engine": "deterministic-rule-pass/v1",
        "rules": rules,
        "problems": problems,
        "evidence": {
            **evidence_total,
            "lost_sources": len(set(lost_episodes)),
            "lost_sample": sorted(set(lost_episodes))[:5],
        },
    }
    with store.tx():
        store.conn.execute(
            "UPDATE proposal SET status = ?, reviewer = ? WHERE id = ?",
            (verdict, json.dumps(reviewer, ensure_ascii=False), proposal["id"]),
        )
    return {
        "proposal": proposal["id"],
        "verdict": verdict,
        "problems": problems,
        "rules": rules,
    }


def list_proposals(store: Store, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    if status:
        rows = store.conn.execute(
            "SELECT * FROM proposal WHERE status = ? ORDER BY created_at DESC, id LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = store.conn.execute(
            "SELECT * FROM proposal ORDER BY created_at DESC, id LIMIT ?", (limit,)
        ).fetchall()
    payload = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item["payload"])
        item["reviewer"] = json.loads(item["reviewer"]) if item["reviewer"] else None
        item["is_draft"] = item["kind"] in DRAFT_PROPOSAL_KINDS
        payload.append(item)
    return payload


def decide_proposal(store: Store, proposal_id: str, *, approve: bool, by: str = "user") -> dict[str, Any]:
    row = store.conn.execute("SELECT * FROM proposal WHERE id = ?", (proposal_id,)).fetchone()
    if row is None:
        raise EngramError(f"提案不存在: {proposal_id}")
    proposal = dict(row)
    if proposal["status"] != "accepted":
        raise EngramError(
            f"提案当前状态 {proposal['status']}，只有 accepted（复核通过）的提案能进人工裁决"
        )
    # Evidence can change between review and decision; re-run the mechanical
    # rules so an approval never lands on evidence that no longer checks out.
    recheck = review_proposal(store, proposal)
    if recheck["verdict"] != "accepted":
        raise EngramError(
            "复核在裁决前失效，提案已改为 rejected：" + "；".join(recheck["problems"][:3])
        )
    status = "approved" if approve else "denied"
    with store.tx():
        store.conn.execute(
            "UPDATE proposal SET status = ?, decided_at = ?, decided_by = ? WHERE id = ?",
            (status, now_iso(), by, proposal_id),
        )
    return {
        "proposal": proposal_id,
        "status": status,
        "kind": proposal["kind"],
        "rules": recheck["rules"],
    }


# -- runs --------------------------------------------------------------
def _job_runner(name: str) -> Callable[..., tuple[JobResult, dict[str, Any]]]:
    return {
        "decay": job_decay,
        "dedupe": job_dedupe,
        "contradiction": job_contradiction,
        "perception": job_perception,
        "emergence": job_emergence,
    }[name]


JOB_ORDER = ("decay", "dedupe", "contradiction", "perception", "emergence")
SKIPPED_JOBS = {
    "session_card": "已在 capture 完成（experience 按 session_id 唯一），睡眠期不重复建卡",
    "lesson_extraction": "本阶段没有本地模型；模板化生成 when/do/because 会制造未验证教训（属 P3b）",
    "lesson_validation": "P3a 还没有 n_use/n_success 的写入方，晋升/降级没有数据依据",
    "persona_evolution": "需要 ≥3 条感知 + ≥2 轮睡眠，且提案复核属 P4",
}
# The emergence job is the only one that needs a language model. It lives in
# `p3b/` (a standalone llama.cpp worker) and is driven as a subprocess so the
# core package keeps zero third-party dependencies and can still be imported
# on a machine with no GPU.
P3B_DIR = Path(__file__).resolve().parents[1] / "p3b"
P3B_TIMEOUT_S = 6 * 60 * 60


def job_order_from_flow(flow: dict[str, Any] | None) -> list[str]:
    """Map a validated flow onto the jobs this build actually has.

    A flow node whose `kind` has no implementation here is skipped rather than
    treated as an error: the flow is a user-editable file, and a node for a
    stage this version does not ship should not make the whole night fail.
    The built-in `JOB_ORDER` stays the fallback so that no flow file means
    exactly the previous behaviour.
    """
    if not flow:
        return list(JOB_ORDER)
    nodes = flow.get("nodes") or []
    if not isinstance(nodes, list) or not nodes:
        return list(JOB_ORDER)
    try:
        ordered = sorted(
            (node for node in nodes if isinstance(node, dict) and "id" in node),
            key=lambda node: _depth(node, nodes),
        )
    except Exception:  # noqa: BLE001 - a malformed flow must not crash the run
        return list(JOB_ORDER)
    result: list[str] = []
    for node in ordered:
        kind = str(node.get("kind", ""))
        if kind in JOB_ORDER and kind not in result:
            result.append(kind)
    return result or list(JOB_ORDER)


def _depth(node: dict[str, Any], nodes: list[dict[str, Any]]) -> int:
    """Topological depth, used only to order nodes into a run sequence."""
    by_id = {
        str(item["id"]): item
        for item in nodes
        if isinstance(item, dict) and "id" in item
    }
    seen: set[str] = set()

    def walk(node_id: str) -> int:
        if node_id in seen:
            return 0
        seen.add(node_id)
        parents = [str(p) for p in (by_id.get(node_id, {}).get("after") or [])]
        if not parents:
            return 0
        return 1 + max(walk(parent) for parent in parents)

    return walk(str(node["id"]))


def run_sleep(
    paths: EngramPaths,
    *,
    budget: int = DEFAULT_BUDGET,
    stale_days: int = DEFAULT_STALE_DAYS,
    correction_threshold: int = DEFAULT_CORRECTION_THRESHOLD,
    dry_run: bool = False,
    run_id: str | None = None,
    resume: bool = False,
    p3b_config: Path | None = None,
    skip_emergence: bool = False,
    flow: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run (or resume) one sleep cycle. Returns a serialisable report."""
    if budget <= 0:
        raise EngramError("budget 必须是正整数")
    order = job_order_from_flow(flow)
    with Store(paths) as store:
        ensure_schema(store.conn)
        if resume or run_id:
            run = _load_run(store, run_id)
            if run is None:
                raise EngramError(f"睡眠运行不存在: {run_id}")
            if run["status"] == "done":
                raise EngramError(f"睡眠运行已结束: {run['id']}")
            run_id = run["id"]
            cursor = json.loads(run["cursor"])
            jobs_state = json.loads(run["jobs"])
            started_at = run["started_at"]
            if not dry_run:
                with store.tx():
                    store.conn.execute(
                        "UPDATE sleep_run SET status = 'running' WHERE id = ?", (run_id,)
                    )
        else:
            run_id = new_id("sleep")
            cursor = {}
            jobs_state = []
            started_at = now_iso()
            # A preview must not leave a resumable run behind: `--dry-run` is
            # documented as "不改动", and a paused row would let a later
            # `sleep run --run <id>` turn the preview into real mutations.
            if not dry_run:
                with store.tx():
                    store.conn.execute(
                        "INSERT INTO sleep_run (id, started_at, status, budget, cursor, jobs)"
                        " VALUES (?,?,?,?,?,?)",
                        (run_id, started_at, "running", budget, "{}", "[]"),
                    )

        with take_snapshot(paths, store.conn) as snapshot:
            remaining = budget
            paused = False
            for job_name in order:
                if paused:
                    jobs_state.append(
                        JobResult(job_name, "paused", reason="budget exhausted").as_dict()
                    )
                    continue
                if cursor.get(job_name, {}).get("done"):
                    jobs_state.append(
                        JobResult(job_name, "skipped", reason="already done").as_dict()
                    )
                    continue
                state = cursor.get(job_name, {})
                while True:
                    if remaining <= 0:
                        paused = True
                        cursor[job_name] = state
                        jobs_state.append(
                            JobResult(job_name, "paused", reason="budget exhausted").as_dict()
                        )
                        break
                    step = min(remaining, 50)
                    kwargs: dict[str, Any] = {}
                    if job_name == "decay":
                        kwargs["stale_days"] = stale_days
                    elif job_name == "perception":
                        kwargs["correction_threshold"] = correction_threshold
                    elif job_name == "emergence":
                        if skip_emergence:
                            jobs_state.append(
                                JobResult(
                                    job_name, "skipped", reason="--no-emergence：按请求跳过"
                                ).as_dict()
                            )
                            cursor[job_name] = {"done": True}
                            break
                        # One model call per experience chunk: never hand the
                        # worker a budget larger than what is left of this run.
                        kwargs["home"] = paths.home
                        kwargs["p3b_config"] = p3b_config
                    result, state = _job_runner(job_name)(
                        snapshot,
                        store,
                        cursor=state,
                        limit=step,
                        now=started_at,
                        run_id=run_id,
                        dry_run=dry_run,
                        **kwargs,
                    )
                    # Charge what was actually examined. An empty scan costs
                    # nothing extra, so a small budget does not get burned by
                    # four no-op jobs.
                    remaining -= result.scanned
                    jobs_state.append(result.as_dict())
                    if state.get("done"):
                        cursor[job_name] = {"done": True}
                        break
                    cursor[job_name] = state
                    if result.scanned == 0:
                        # Defensive: never loop forever on a job that returns
                        # nothing but also never reports completion.
                        cursor[job_name] = {"done": True}
                        break

            reviewed = 0
            rejected = 0
            if not dry_run:
                for proposal in list_proposals(store, status="pending_review", limit=500):
                    outcome = review_proposal(store, proposal)
                    reviewed += 1
                    if outcome["verdict"] == "rejected":
                        rejected += 1
            for name, reason in SKIPPED_JOBS.items():
                jobs_state.append(JobResult(name, "skipped", reason=reason).as_dict())

            status = "paused" if paused else "done"
            finished_at = None if paused else now_iso()
            if not dry_run:
                with store.tx():
                    store.conn.execute(
                        "UPDATE sleep_run SET status = ?, finished_at = ?, cursor = ?,"
                        " snapshot = ?, jobs = ? WHERE id = ?",
                        (
                            status,
                            finished_at,
                            json.dumps(cursor, ensure_ascii=False, sort_keys=True),
                            # Only the basename: the snapshot is deleted when the
                            # run ends, and an absolute path would leak layout.
                            snapshot.path.name if paused else None,
                            json.dumps(jobs_state, ensure_ascii=False, sort_keys=True),
                            run_id,
                        ),
                    )
    return {
        "run": run_id,
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at,
        "budget": budget,
        "remaining": remaining,
        "dry_run": dry_run,
        "jobs": jobs_state,
        "reviewed": reviewed,
        "rejected": rejected,
        "cursor": cursor,
    }


def _load_run(store: Store, run_id: str | None) -> dict[str, Any] | None:
    if run_id:
        row = store.conn.execute("SELECT * FROM sleep_run WHERE id = ?", (run_id,)).fetchone()
    else:
        row = store.conn.execute(
            "SELECT * FROM sleep_run WHERE status != 'done' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def list_runs(store: Store, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT id, started_at, finished_at, status, budget, cursor FROM sleep_run"
        " ORDER BY started_at DESC, id LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def show_run(store: Store, run_id: str) -> dict[str, Any]:
    row = store.conn.execute("SELECT * FROM sleep_run WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise EngramError(f"睡眠运行不存在: {run_id}")
    run = dict(row)
    run["jobs"] = json.loads(run["jobs"])
    run["cursor"] = json.loads(run["cursor"])
    return run


def dream_report(store: Store, *, run_id: str | None = None) -> dict[str, Any]:
    """Morning report: what ran, what was skipped, what needs a human."""
    if run_id:
        run = show_run(store, run_id)
    else:
        rows = store.conn.execute(
            "SELECT id FROM sleep_run ORDER BY started_at DESC, id LIMIT 1"
        ).fetchall()
        if not rows:
            raise EngramError("还没有睡眠运行：先 engram sleep run")
        run = show_run(store, str(rows[0]["id"]))
    queued = list_proposals(store, status="accepted", limit=50)
    pending = list_proposals(store, status="pending_review", limit=50)
    denied = list_proposals(store, status="rejected", limit=50)
    return {
        "run": run,
        "queue": queued,
        "pending_review": pending,
        "rejected": denied,
    }


def _proposal_label(proposal: dict[str, Any]) -> str:
    marker = "[DRAFT] " if proposal.get("is_draft") else ""
    subject = proposal.get("subject") or "-"
    return f"{marker}{proposal['id']} · {proposal['kind']} · {subject}"


def render_dream(report: dict[str, Any], *, limit: int = 12) -> str:
    """Plain-text morning report.

    Perception-derived items are hypotheses: they are prefixed `[DRAFT]` so
    they never read as settled facts, and they never appear in recall cards.
    """
    run = report["run"]
    lines = [
        f"engram dream · run {run['id']} · {run['status']} · budget {run['budget']}",
        f"started {run['started_at']} · finished {run.get('finished_at') or '-'}",
        "",
        "jobs:",
    ]
    for job in run["jobs"]:
        extra = f" — {job['reason']}" if job.get("reason") else ""
        if job["status"] in ("applied", "proposal"):
            extra = f" scanned={job['scanned']} changed={job['changed']} proposals={job['proposals']}"
        lines.append(f"  {job['name']:<20} {job['status']:<9}{extra}")
    for title, key in (
        ("待人工裁决", "queue"),
        ("复核未通过", "rejected"),
        ("等待复核", "pending_review"),
    ):
        rows = report.get(key) or []
        lines.append("")
        lines.append(f"{title}: {len(rows)}")
        for proposal in rows[:limit]:
            lines.append("  " + _proposal_label(proposal))
            reviewer = proposal.get("reviewer") or {}
            if key == "rejected" and reviewer.get("problems"):
                lines.append("    " + "；".join(reviewer["problems"][:3]))
        if len(rows) > limit:
            lines.append(f"  … 另有 {len(rows) - limit} 条")
    return "\n".join(lines) + "\n"
