"""Collect the week's repository activity as input to automatic tagging.

The point is to give the local screening model something to reason about
beyond the session transcripts: "what actually changed". Only summaries cross
the boundary -- commit subjects, file counts, paths -- never a full diff, which
would blow up the context for no gain.

Every function here degrades to an empty result instead of raising: a project
without git, a git that is not installed, or a repository the user lacks
permission to read are all normal states, not failures of the night shift.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

MAX_COMMITS = 200
MAX_FILES = 40
GIT_TIMEOUT_S = 30


@dataclass
class RepoActivity:
    root: str
    commits: list[dict[str, Any]] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    truncated: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "commits": self.commits,
            "files": self.files,
            "truncated": self.truncated,
            "error": self.error,
        }

    def summary_lines(self, *, limit: int = 40) -> list[str]:
        """Compact text lines for a prompt."""
        lines: list[str] = []
        for commit in self.commits[:limit]:
            lines.append(
                f"{commit['date']} {commit['hash'][:8]} {commit['subject'][:80]}"
                f" (+{commit['added']}/-{commit['removed']})"
            )
        if len(self.commits) > limit or self.truncated:
            lines.append(f"… 另有 {max(0, len(self.commits) - limit)} 条提交未列出")
        if self.files:
            lines.append("改动最多的文件：" + ", ".join(self.files[:20]))
        return lines


def git_available() -> bool:
    return shutil.which("git") is not None


def is_repo(path: str | Path) -> bool:
    if not git_available():
        return False
    try:
        proc = _run(path, ["rev-parse", "--is-inside-work-tree"])
    except OSError:
        return False
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _run(cwd: str | Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_TIMEOUT_S,
    )


def _parse_log(text: str) -> list[dict[str, Any]]:
    """Parse `--format=%H\x1f%ad\x1f%s` + `--numstat` output.

    The numstat block for one commit follows its header line until the next
    header, so a single pass is enough.
    """
    commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if "\x1f" in line:
            parts = line.split("\x1f")
            if len(parts) >= 3:
                current = {
                    "hash": parts[0].strip(),
                    "date": parts[1].strip()[:10],
                    "subject": parts[2].strip(),
                    "added": 0,
                    "removed": 0,
                    "files": 0,
                }
                commits.append(current)
            continue
        if current is None or "\t" not in line:
            continue
        added, removed, _path = (line.split("\t") + ["", "", ""])[:3]
        current["added"] += _num(added)
        current["removed"] += _num(removed)
        current["files"] += 1
    return commits


def _num(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return 0


def cutoff_utc(since_days: int) -> str:
    """A git-acceptable absolute timestamp `since_days` ago."""
    moment = datetime.now(timezone.utc) - timedelta(days=max(0, int(since_days)))
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def collect(
    project_root: str | Path | None,
    *,
    since_days: int = 7,
    max_commits: int = MAX_COMMITS,
    max_files: int = MAX_FILES,
) -> RepoActivity:
    """Return the last `since_days` of commits for a project, best effort."""
    root = Path(project_root).expanduser() if project_root else Path.cwd()
    activity = RepoActivity(root=str(root))
    if not git_available():
        activity.error = "没有找到 git，跳过仓库改动采集"
        return activity
    if not root.exists():
        activity.error = f"目录不存在: {root}"
        return activity
    if not is_repo(root):
        activity.error = f"不是 git 仓库: {root}"
        return activity
    # An explicit UTC cutoff instead of `--since=7.days`: the relative form is
    # resolved in the committer's local timezone, so the window shifts by a day
    # depending on who ran the commit.
    since = f"--since={cutoff_utc(since_days)}"
    log_format = "--format=%H\x1f%ad\x1f%s"
    try:
        proc = _run(
            root,
            ["log", since, "--no-merges", "--date=short", log_format, "--numstat"],
        )
    except (OSError, subprocess.SubprocessError) as exc:
        activity.error = f"git log 失败: {exc}"
        return activity
    if proc.returncode != 0:
        activity.error = f"git log 失败: {(proc.stderr or '').strip()[:200]}"
        return activity
    commits = _parse_log(proc.stdout)
    if len(commits) > max_commits:
        commits = commits[:max_commits]
        activity.truncated = True
    activity.commits = commits

    # File churn over the same window, deduplicated and capped: paths are
    # useful signal, the full list is not.
    try:
        files_proc = _run(
            root, ["log", since, "--no-merges", "--name-only", "--format="]
        )
    except (OSError, subprocess.SubprocessError):
        files_proc = None
    if files_proc is not None and files_proc.returncode == 0:
        seen: list[str] = []
        for line in files_proc.stdout.splitlines():
            name = line.strip()
            if name and name not in seen:
                seen.append(name)
                if len(seen) >= max_files:
                    activity.truncated = True
                    break
        activity.files = seen
    return activity
