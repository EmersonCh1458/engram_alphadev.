"""Full DSH-session capture driver for the 2026-10-27 run.

Enumerates every DSH session directory (newest schema version per directory, the
same view `engram capture --from-dsh` uses) and captures each one through the
real CLI, so the run exercises the same path the host hook uses.

The DSH session logs are only ever read: this driver never writes to ~/.dsh,
never moves a session, never deletes one. Results (one JSON line per session)
go to capture-log.jsonl next to this file.

Subagent transcripts are skipped by product design ("subagents are work, not
memory" — adapters/dsh/index.js:386); pass --include-subagents to opt in.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from engram.capture import is_subagent_header, list_dsh_sessions, read_session_header  # noqa: E402

OUT = Path(__file__).resolve().parent
LOG = OUT / "capture-log.jsonl"


def capture(session: dict, *, include_subagents: bool) -> dict:
    cmd = [
        sys.executable,
        "-m",
        "engram",
        "capture",
        "--session",
        session["session_id"],
        "--host",
        "dsh",
        "--json",
    ]
    if include_subagents:
        cmd.append("--include-subagents")
    # engram's CLI reconfigures stdio to UTF-8, so the parent must decode UTF-8
    # explicitly; text=True would use the zh-CN locale (GBK).
    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )
    payload: dict = {}
    if proc.stdout and proc.stdout.strip():
        try:
            # `--json` pretty-prints one object (indent=2): parse all of stdout.
            payload = json.loads(proc.stdout)
        except ValueError:
            payload = {"raw_stdout": proc.stdout[-2000:]}
    if proc.returncode != 0:
        payload.setdefault("error", (proc.stderr or "").strip()[-1500:])
    payload["returncode"] = proc.returncode
    return payload


def main(argv: list[str]) -> int:
    limit = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else None
    include_subagents = "--include-subagents" in argv
    sessions = list_dsh_sessions()
    rows = []
    for session in sessions:
        try:
            header = read_session_header(session["path"])
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            header = {"error": f"{type(exc).__name__}: {exc}"}
        session["subagent"] = is_subagent_header(header) if isinstance(header, dict) else False
        session["header_ok"] = "error" not in header
        session["header_error"] = header.get("error", "")
        session["cwd"] = header.get("cwd", "") if isinstance(header, dict) else ""
        rows.append(session)

    subagent_count = sum(1 for row in rows if row["subagent"])
    print(f"sessions={len(rows)} subagents={subagent_count}", flush=True)

    done = 0
    with LOG.open("w", encoding="utf-8") as log:
        for index, session in enumerate(rows, start=1):
            if session["subagent"] and not include_subagents:
                entry = {
                    "session_id": session["session_id"],
                    "skipped": "subagent",
                    "bytes": session["bytes"],
                }
            else:
                result = capture(session, include_subagents=include_subagents)
                entry = {
                    "session_id": session["session_id"],
                    "bytes": session["bytes"],
                    "version": session["version"],
                    "subagent": session["subagent"],
                    "cwd": session["cwd"],
                    **result,
                }
                done += 1
            entry["index"] = index
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            status = entry.get("status") or entry.get("skipped") or entry.get("error", "")[:40]
            print(
                f"[{index:>2}/{len(rows)}] {session['session_id'][:12]} "
                f"{session['bytes']:>8}B {status}",
                flush=True,
            )
            if limit is not None and done >= limit:
                print(f"stopped at limit={limit}", flush=True)
                break
    print(f"done: captured={done} log={LOG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
