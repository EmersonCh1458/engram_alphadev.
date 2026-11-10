"""Prove the human decision path end to end on a copy of the live DB (U5).

Two emergence proposals are created exactly as `job_emergence` would queue them
(from the `p3b-fact` insight) and reviewed. Both reach `accepted`; the CLI then
approves one and denies the other. The guard case tries to decide a `rejected`
proposal and must be refused instead of quietly flipping it.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from engram.config import resolve_paths  # noqa: E402
from engram.sleep import list_proposals, record_proposal, review_proposal  # noqa: E402
from engram.store import Store  # noqa: E402

LIVE = Path(os.environ["USERPROFILE"]) / ".engram"
WORK = Path(__file__).resolve().parent / "verify-home"
CASE = {"n": 0}


def snapshot() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{(LIVE / 'engram.db').as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(WORK / "engram.db"))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    episodes = WORK / "episodes"
    if episodes.exists():
        shutil.rmtree(episodes)
    if (LIVE / "episodes").exists():
        shutil.copytree(LIVE / "episodes", episodes)


def queue(store: Store, node: dict, *, support: list[str] | None = None) -> dict:
    """Create + review one emergence proposal, returning it as stored."""
    CASE["n"] += 1
    body = node["body"]
    payload = {
        "insight": node["id"],
        "pattern": body.get("pattern", ""),
        "supported_by": support if support is not None else body.get("supported_by", []),
        "counter_hint": body.get("counter_hint", ""),
    }
    proposal_id = record_proposal(
        store,
        run_id="u5-verify-run",
        kind="emergence",
        subject=node["id"],
        payload=payload,
        confidence=0.6,
        fingerprint=f"u5-verify-{CASE['n']}",
    )
    proposal = next(item for item in list_proposals(store) if item["id"] == proposal_id)
    outcome = review_proposal(store, proposal)
    stored = next(item for item in list_proposals(store) if item["id"] == proposal_id)
    stored["verdict"] = outcome["verdict"]
    return stored


def cli(*args: str) -> tuple[int, str]:
    env = {**os.environ, "ENGRAM_HOME": str(WORK), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run(
        [sys.executable, "-m", "engram", "proposal", *args],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return done.returncode, (done.stdout + done.stderr).strip()


def status_of(store: Store, proposal_id: str) -> str:
    return next(item for item in list_proposals(store) if item["id"] == proposal_id)["status"]


def main() -> int:
    snapshot()
    store = Store(resolve_paths(WORK))
    store.conn.execute(
        "INSERT OR IGNORE INTO sleep_run (id, started_at, status, budget) VALUES (?, ?, ?, ?)",
        ("u5-verify-run", "2026-10-25T12:00:00Z", "done", 0),
    )
    ids = [
        row["id"]
        for row in store.conn.execute(
            "SELECT id FROM node WHERE type = 'insight' AND status = 'draft' ORDER BY id"
        )
    ]
    nodes = [store.get_node(node_id) for node_id in ids]
    fact_nodes = [
        node
        for node in nodes
        if isinstance(node["body"], dict) and node["body"].get("source") == "p3b-fact"
    ]
    if not fact_nodes:
        print("no p3b-fact insight in the live DB - nothing to decide")
        return 1

    node = fact_nodes[0]
    approve_target = queue(store, node)
    deny_target = queue(store, node)
    print(f"queued  approve={approve_target['id']} verdict={approve_target['verdict']}")
    print(f"queued  deny={deny_target['id']} verdict={deny_target['verdict']}")
    failures = 0
    for target in (approve_target, deny_target):
        if target["verdict"] != "accepted":
            failures += 1

    code, out = cli("approve", approve_target["id"])
    approved = status_of(store, approve_target["id"])
    ok_approve = code == 0 and approved == "approved"
    print(f"\nCLI approve -> exit {code} status={approved} {'ok' if ok_approve else 'FAIL'}")
    print(f"  {out.splitlines()[-1] if out else '(no output)'}")
    failures += 0 if ok_approve else 1

    code, out = cli("deny", deny_target["id"])
    denied = status_of(store, deny_target["id"])
    ok_deny = code == 0 and denied == "denied"
    print(f"CLI deny    -> exit {code} status={denied} {'ok' if ok_deny else 'FAIL'}")
    print(f"  {out.splitlines()[-1] if out else '(no output)'}")
    failures += 0 if ok_deny else 1

    # Guard: strip provenance in the *copy's* node body (review reads the node
    # from the store, so a body passed in memory would not be the one judged),
    # then confirm the CLI refuses to decide a rejected proposal.
    stripped_body = {key: value for key, value in node["body"].items() if key != "source"}
    store.conn.execute(
        "UPDATE node SET body = ? WHERE id = ?",
        (json.dumps(stripped_body, ensure_ascii=False, sort_keys=True), node["id"]),
    )
    stripped = queue(store, node)
    code, out = cli("approve", stripped["id"])
    guarded = status_of(store, stripped["id"])
    ok_guard = code != 0 and guarded == "rejected"
    print(f"\nCLI approve on rejected -> exit {code} status={guarded} {'ok' if ok_guard else 'FAIL'}")
    print(f"  {out.splitlines()[-1] if out else '(no output)'}")
    failures += 0 if ok_guard else 1

    print(f"\n{'ALL OK' if failures == 0 else f'{failures} FAILED'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
