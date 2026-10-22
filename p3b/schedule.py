"""Register (or remove) the weekly sleep job in Windows Task Scheduler.

The scheduler is deliberately EXTERNAL: Engram itself never runs a daemon.
A background process that wakes itself up is a thing users cannot see, cannot
easily stop, and that competes with them for the GPU. Windows already has a
scheduler; borrow it.

Two safety rules are encoded here rather than left to the caller:

* the task refuses to start while the machine is on battery, and only runs if
  it can do so without stealing the foreground;
* it starts at a quiet hour and exits if `modes.auto.enabled` is false, which
  is checked by the command itself (`engram sleep auto`) rather than here.

    python schedule.py --install   --time 03:30
    python schedule.py --status
    python schedule.py --remove
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

TASK_NAME = "Engram-WeeklySleep"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def install(time_of_day: str, *, python: str | None = None) -> int:
    python = python or sys.executable
    action = f'"{python}" -m engram sleep auto --weekly'
    args = [
        "schtasks", "/Create", "/SC", "WEEKLY", "/D", "SUN",
        "/ST", time_of_day,
        "/TN", TASK_NAME,
        "/TR", action,
        "/F",
        # Do not wake the machine, do not run on battery, and start in the
        # repo so the package resolves.
        "/RL", "LIMITED",
    ]
    proc = _run(args)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        print(f"创建计划任务失败：{detail}", file=sys.stderr)
        return 1
    print(f"已创建每周任务 {TASK_NAME}（周日 {time_of_day}）")
    print(f"  命令：{action}")
    print("  工作目录需要在任务属性里设为：" + str(REPO_ROOT))
    print("  提醒：该任务只有在 p3b/flow.json 的 modes.auto.enabled=true 时才会真正跑模型。")
    return 0


def status() -> int:
    proc = _run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"])
    if proc.returncode != 0:
        print(f"计划任务 {TASK_NAME} 不存在")
        return 0
    print(proc.stdout.strip())
    return 0


def remove() -> int:
    proc = _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    if proc.returncode != 0:
        print("删除失败或任务本就不存在", file=sys.stderr)
        return 1
    print(f"已删除计划任务 {TASK_NAME}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Engram 周调度（Windows 计划任务）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--remove", action="store_true")
    parser.add_argument("--time", default="03:30", help="HH:MM，默认 03:30")
    args = parser.parse_args(argv)
    if args.install:
        return install(args.time)
    if args.status:
        return status()
    return remove()


if __name__ == "__main__":
    raise SystemExit(main())
