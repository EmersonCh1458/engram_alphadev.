"""P3c tests: reading the week's repository activity.

A real throwaway git repository is created in a temp dir, so the parser is
exercised against git's actual output instead of a hand-written sample.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import gitactivity  # noqa: E402

HAVE_GIT = gitactivity.git_available()


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


@unittest.skipUnless(HAVE_GIT, "git 不可用")
class RealRepoTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "config", "user.name", "Test")
        git(self.root, "config", "commit.gpgsign", "false")

    def commit(self, message: str, files: dict[str, str]) -> None:
        for name, body in files.items():
            (self.root / name).write_text(body, encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def test_reads_commits_and_files(self) -> None:
        self.commit("第一次提交", {"a.py": "print('a')\n"})
        self.commit("修复配置bug", {"a.py": "print('b')\n", "b.md": "# doc\n"})
        activity = gitactivity.collect(self.root, since_days=7)
        self.assertTrue(activity.ok, activity.error)
        self.assertEqual(len(activity.commits), 2)
        subjects = [c["subject"] for c in activity.commits]
        self.assertIn("第一次提交", subjects)
        self.assertIn("修复配置bug", subjects)
        self.assertIn("a.py", activity.files)

    def test_counts_added_and_removed_lines(self) -> None:
        self.commit("加两行", {"x.txt": "1\n2\n"})
        activity = gitactivity.collect(self.root, since_days=7)
        self.assertEqual(activity.commits[0]["added"], 2)
        self.assertEqual(activity.commits[0]["removed"], 0)

    def test_window_excludes_older_commits(self) -> None:
        # `--since` filters on the COMMIT date, so the fixture must actually
        # be old: `git commit --amend --date=` only rewrites the author date
        # and leaves the commit date at "now", which would falsely pass.
        old = "2020-01-01T00:00:00Z"
        (self.root / "old.txt").write_text("x\n", encoding="utf-8")
        git(self.root, "add", "-A")
        env = {
            "GIT_AUTHOR_DATE": old,
            "GIT_COMMITTER_DATE": old,
        }
        proc = subprocess.run(
            ["git", "commit", "-q", "-m", "很久以前"],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**__import__("os").environ, **env},
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        activity = gitactivity.collect(self.root, since_days=7)
        self.assertEqual(activity.commits, [])

    def test_recent_commit_is_included(self) -> None:
        self.commit("刚刚", {"now.txt": "x\n"})
        activity = gitactivity.collect(self.root, since_days=7)
        self.assertEqual([c["subject"] for c in activity.commits], ["刚刚"])

    def test_summary_lines_are_compact(self) -> None:
        self.commit("提交说明", {"a.py": "x\n"})
        activity = gitactivity.collect(self.root, since_days=7)
        lines = activity.summary_lines()
        self.assertTrue(any("提交说明" in line for line in lines))

    def test_merge_commits_are_ignored(self) -> None:
        self.commit("基础", {"a.py": "x\n"})
        git(self.root, "checkout", "-q", "-b", "feature")
        self.commit("特性", {"b.py": "y\n"})
        git(self.root, "checkout", "-q", "master" if self._is_master() else "main")
        merge = git(self.root, "merge", "--no-ff", "-m", "合并特性", "feature")
        if merge.returncode != 0:
            self.skipTest("无法构造合并提交")
        activity = gitactivity.collect(self.root, since_days=7)
        self.assertNotIn("合并特性", [c["subject"] for c in activity.commits])

    def _is_master(self) -> bool:
        proc = git(self.root, "rev-parse", "--abbrev-ref", "HEAD")
        return proc.stdout.strip() == "master"

    def test_truncation_is_reported(self) -> None:
        for index in range(5):
            self.commit(f"提交{index}", {f"f{index}.txt": "x\n"})
        activity = gitactivity.collect(self.root, since_days=7, max_commits=2)
        self.assertEqual(len(activity.commits), 2)
        self.assertTrue(activity.truncated)


class DegradeTest(unittest.TestCase):
    """Missing git / not-a-repo are normal states, never exceptions."""

    def test_non_repository_reports_instead_of_raising(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            activity = gitactivity.collect(tmp)
        self.assertFalse(activity.ok)
        self.assertTrue(activity.error)
        self.assertEqual(activity.commits, [])

    def test_missing_directory_reports_instead_of_raising(self) -> None:
        activity = gitactivity.collect(Path(tempfile.gettempdir()) / "nope-不存在")
        self.assertFalse(activity.ok)
        self.assertIn("目录不存在", activity.error)

    def test_summary_of_an_empty_result_is_empty(self) -> None:
        activity = gitactivity.RepoActivity(root="x", error="no git")
        self.assertEqual(activity.summary_lines(), [])

    def test_no_project_root_does_not_crash(self) -> None:
        # Falls back to the current directory, which may or may not be a repo.
        activity = gitactivity.collect(None)
        self.assertIsInstance(activity.as_dict(), dict)


class ParseLogTest(unittest.TestCase):
    """The parser against git's literal `--numstat` layout."""

    def test_parses_two_commits(self) -> None:
        text = (
            "aaa\x1f2026-10-01\x1f第一条\n"
            "\n"
            "3\t1\tsrc/a.py\n"
            "10\t0\tsrc/b.py\n"
            "\n"
            "bbb\x1f2026-10-02\x1f第二条\n"
            "\n"
            "1\t1\tREADME.md\n"
        )
        commits = gitactivity._parse_log(text)
        self.assertEqual(len(commits), 2)
        self.assertEqual(commits[0]["hash"], "aaa")
        self.assertEqual(commits[0]["added"], 13)
        self.assertEqual(commits[0]["removed"], 1)
        self.assertEqual(commits[0]["files"], 2)
        self.assertEqual(commits[1]["subject"], "第二条")

    def test_binary_files_count_zero_lines(self) -> None:
        text = "ccc\x1f2026-10-03\x1f图片\n\n-\t-\tlogo.png\n"
        commits = gitactivity._parse_log(text)
        self.assertEqual(commits[0]["added"], 0)
        self.assertEqual(commits[0]["files"], 1)

    def test_garbage_lines_are_ignored(self) -> None:
        self.assertEqual(gitactivity._parse_log("完全不是 git 输出\n"), [])


if __name__ == "__main__":
    unittest.main()
