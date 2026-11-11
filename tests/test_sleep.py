"""P3 sleep tests: snapshot isolation, jobs, budget/resume, review gate."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import model, sleep  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store  # noqa: E402


def iso_days_ago(days: float) -> str:
    stamp = datetime.now(timezone.utc) - timedelta(days=days)
    return stamp.isoformat(timespec="seconds").replace("+00:00", "Z")


class SleepCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = resolve_paths(self._tmp.name)
        self.store = Store(self.paths)
        self.addCleanup(self.store.close)
        self.episode = self.store.episodes.put_text(
            json.dumps({"text": "改 DSH 插件配置要先改 cordis.yml 再重启"}, ensure_ascii=False) + "\n"
        )

    def claim(self, subject: str, predicate: str, obj: str, *, days: float = 0) -> str:
        node_id = self.store.add_node(
            "claim",
            {"subject": subject, "predicate": predicate, "object": obj},
            host="dsh",
            status="draft",
        )
        self.store.add_evidence(node_id, self.episode, "改 DSH 插件配置")
        self.store.set_status(node_id, "current")
        if days:
            with self.store.tx():
                self.store.conn.execute(
                    "UPDATE node SET updated_at = ? WHERE id = ?", (iso_days_ago(days), node_id)
                )
        return node_id

    def run_sleep(self, **kwargs):
        """Run a sleep cycle with the local model stage OFF unless asked for.

        Unit tests must never depend on what happens to be installed on the
        machine: once p3b/config.json pointed at models that exist, every test
        here started loading a multi-GB model and the suite hung. Tests that
        exercise the emergence stage opt back in explicitly.
        """
        kwargs.setdefault("skip_emergence", True)
        return sleep.run_sleep(self.paths, **kwargs)

    def reopen(self) -> None:
        self.store.close()
        self.store = Store(self.paths)


class DecayTest(SleepCase):
    def test_old_draft_without_evidence_expires(self) -> None:
        node = self.store.add_node(
            "lesson", {"when": "旧", "do": "做", "because": "因为"}, host="dsh"
        )
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node SET updated_at = ? WHERE id = ?", (iso_days_ago(90), node)
            )
        report = self.run_sleep(stale_days=30)
        self.assertEqual(report["status"], "done")
        node_after = self.store.get_node(node)
        self.assertEqual(node_after["status"], "expired")

    def test_fresh_or_evidenced_drafts_survive(self) -> None:
        fresh = self.store.add_node(
            "lesson", {"when": "新", "do": "做", "because": "因为"}, host="dsh"
        )
        old_evidenced = self.store.add_node(
            "lesson", {"when": "旧但有证据", "do": "做", "because": "因为"}, host="dsh"
        )
        self.store.add_evidence(old_evidenced, self.episode, "改 DSH 插件配置")
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node SET updated_at = ? WHERE id = ?",
                (iso_days_ago(90), old_evidenced),
            )
        self.run_sleep(stale_days=30)
        self.assertEqual(self.store.get_node(fresh)["status"], "draft")
        self.assertEqual(self.store.get_node(old_evidenced)["status"], "draft")

    def test_expired_status_needs_a_reason_and_no_evidence(self) -> None:
        node = self.store.add_node(
            "lesson", {"when": "a", "do": "b", "because": "c"}, host="dsh"
        )
        with self.assertRaises(model.EngramError):
            self.store.set_status(node, "expired")
        self.store.set_status(node, "expired", reason="用户明确不再需要", source="user")
        self.assertEqual(self.store.get_node(node)["status"], "expired")

    def test_experience_cards_are_never_decayed(self) -> None:
        card = self.store.add_node(
            "experience",
            {"intent": "做了一次重构", "outcome": "partial", "session_id": "session-x"},
            host="dsh",
        )
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node SET updated_at = ? WHERE id = ?", (iso_days_ago(120), card)
            )
        self.run_sleep(stale_days=30)
        self.assertEqual(self.store.get_node(card)["status"], "draft")


class DedupeTest(SleepCase):
    def test_duplicate_claims_become_a_proposal_not_a_status_change(self) -> None:
        older = self.claim("用户", "偏好", "先计划", days=10)
        newer = self.claim("用户", "偏好", "先计划")
        report = self.run_sleep()
        self.assertEqual(report["status"], "done")
        duplicates = [
            item for item in sleep.list_proposals(self.store) if item["kind"] == "duplicate_claim"
        ]
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0]["payload"]["keep"], newer)
        self.assertEqual(duplicates[0]["payload"]["merge"], [older])
        # merging is a judgement call: nothing changes until a human decides
        self.assertEqual(self.store.get_node(older)["status"], "current")
        self.assertEqual(self.store.get_node(newer)["status"], "current")

    def test_distinct_claims_untouched(self) -> None:
        first = self.claim("用户", "偏好", "先计划")
        second = self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        self.assertEqual(self.store.get_node(first)["status"], "current")
        self.assertEqual(self.store.get_node(second)["status"], "current")


class ContradictionTest(SleepCase):
    def test_conflicting_claim_creates_reviewed_proposal(self) -> None:
        first = self.claim("用户", "偏好", "先计划")
        second = self.claim("用户", "偏好", "直接动手")
        report = self.run_sleep()
        self.assertEqual(report["status"], "done")
        proposals = sleep.list_proposals(self.store)
        contradictions = [item for item in proposals if item["kind"] == "contradiction"]
        self.assertEqual(len(contradictions), 1)
        proposal = contradictions[0]
        self.assertEqual(proposal["status"], "accepted")
        self.assertIsNotNone(proposal["reviewer"])
        sides = {side["node"] for side in proposal["payload"]["sides"]}
        self.assertEqual(sides, {first, second})

    def test_proposal_never_changes_node_status(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        statuses = {
            node["id"]: node["status"]
            for node in self.store.list_nodes(node_type="claim", limit=10)
        }
        self.assertEqual(set(statuses.values()), {"current"})


class PerceptionTest(SleepCase):
    def test_repeated_corrections_become_draft_perception(self) -> None:
        for _ in range(3):
            self.store.add_node(
                "experience",
                {
                    "intent": "重构插件",
                    "outcome": "partial",
                    "session_id": f"session-{_}",
                    "signals": {"corrections": 4, "tool_errors": 0},
                },
                host="dsh",
                status="draft",
            )
        report = self.run_sleep()
        self.assertEqual(report["status"], "done")
        perceptions = self.store.list_nodes(node_type="sleep_perception", limit=10)
        self.assertEqual(len(perceptions), 1)
        self.assertEqual(perceptions[0]["status"], "draft")
        queued = sleep.list_proposals(self.store, status="accepted")
        self.assertTrue(any(item["kind"] == "perception" for item in queued))
        dream = sleep.render_dream(sleep.dream_report(self.store))
        self.assertIn("[DRAFT]", dream)

    def test_below_threshold_creates_nothing(self) -> None:
        self.store.add_node(
            "experience",
            {
                "intent": "小改动",
                "outcome": "success",
                "session_id": "session-low",
                "signals": {"corrections": 1},
            },
            host="dsh",
            status="draft",
        )
        self.run_sleep()
        self.assertEqual(self.store.list_nodes(node_type="sleep_perception"), [])


class ReviewGateTest(SleepCase):
    def test_reviewer_rejects_proposal_with_missing_evidence(self) -> None:
        first = self.claim("用户", "偏好", "先计划")
        second = self.claim("用户", "偏好", "直接动手")
        report = self.run_sleep()
        proposals = sleep.list_proposals(self.store)
        proposal = proposals[0]
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node_evidence SET quote = '被篡改的引用' WHERE node_id = ?", (first,)
            )
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(outcome["problems"])

    def test_pending_proposal_cannot_be_approved(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        report = self.run_sleep(dry_run=False)
        pending = sleep.list_proposals(self.store, status="pending_review")
        # the run's built-in review already moved it to accepted/rejected
        accepted = sleep.list_proposals(self.store, status="accepted")
        self.assertTrue(accepted)
        if pending:
            with self.assertRaises(model.EngramError):
                sleep.decide_proposal(self.store, pending[0]["id"], approve=True)

    def test_human_can_approve_accepted_proposal(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        accepted = sleep.list_proposals(self.store, status="accepted")
        outcome = sleep.decide_proposal(self.store, accepted[0]["id"], approve=True)
        self.assertEqual(outcome["status"], "approved")
        self.assertEqual(sleep.list_proposals(self.store, status="approved")[0]["id"], accepted[0]["id"])

    def test_skipped_jobs_are_recorded_with_reasons(self) -> None:
        report = self.run_sleep()
        names = {job["name"]: job for job in report["jobs"]}
        for skipped in ("lesson_extraction", "lesson_validation", "persona_evolution"):
            self.assertEqual(names[skipped]["status"], "skipped")
            self.assertTrue(names[skipped]["reason"])

    def test_reviewer_records_rules_and_kind(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        proposal = sleep.list_proposals(self.store, status="accepted")[0]
        reviewer = proposal["reviewer"]
        self.assertEqual(reviewer["engine"], "deterministic-rule-pass/v1")
        rules = {rule["rule"]: rule["passed"] for rule in reviewer["rules"]}
        for name in ("kind.known", "nodes.exist", "episodes.provenance", "quote.literal"):
            self.assertIn(name, rules)
            self.assertTrue(rules[name])

    def test_lost_episode_is_counted_not_rejected(self) -> None:
        # 2026-10-27 决定：会话因意外丢失，不代表它记下的证据是假的。
        # 该证据按 lost 权重计入，提案照常复核（人工仍可否决）。
        run_id = "sleep_lost_episode"
        with self.store.tx():
            self.store.conn.execute(
                "INSERT INTO sleep_run (id, started_at, status, budget) VALUES (?,?,?,?)",
                (run_id, "2026-01-01T00:00:00Z", "running", 1),
            )
        experience = self.store.add_node(
            "experience",
            {"session_id": "session-lost-1", "intent": "改配置", "outcome": "success"},
            host="dsh",
            status="draft",
        )
        self.store.add_evidence(experience, self.episode, "改 DSH 插件配置")
        self.store.set_status(experience, "active")
        perception = self.store.add_node(
            "sleep_perception",
            {
                "kind": "correction_cluster",
                "about": "同一天被纠正两次",
                "observation": "同一天被纠正两次",
            },
            host="dsh",
            status="draft",
        )
        self.store.add_evidence(perception, self.episode, "改 DSH 插件配置")
        digest = self.episode[len("ep_") :]
        (self.paths.episodes / digest[:2] / f"{self.episode}.jsonl").unlink()

        proposal_id = sleep.record_proposal(
            self.store,
            run_id=run_id,
            kind="perception",
            subject=perception,
            payload={
                "perception": perception,
                "sessions": [experience],
                "observation": "同一天被纠正两次",
            },
            confidence=0.4,
        )
        proposal = [item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id][0]
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "accepted", outcome["problems"])
        rules = {rule["rule"]: rule for rule in outcome["rules"]}
        self.assertTrue(rules["episodes.provenance"]["passed"])
        self.assertTrue(rules["quote.literal"]["passed"])
        stored = [item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id][0]
        self.assertEqual(stored["reviewer"]["evidence"]["lost"], 2)
        self.assertGreater(stored["reviewer"]["evidence"]["weight"], 2.0)

    def test_unknown_kind_is_rejected_not_accepted(self) -> None:
        run_id = "sleep_manual"
        with self.store.tx():
            self.store.conn.execute(
                "INSERT INTO sleep_run (id, started_at, status, budget) VALUES (?,?,?,?)",
                (run_id, "2026-01-01T00:00:00Z", "running", 1),
            )
        proposal_id = sleep.record_proposal(
            self.store,
            run_id=run_id,
            kind="made_up_kind",
            subject="x",
            payload={},
            confidence=0.1,
        )
        proposal = [item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id][0]
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(any(rule["rule"] == "kind.known" and not rule["passed"] for rule in outcome["rules"]))

    def test_perception_requires_an_experience_session(self) -> None:
        run_id = "sleep_manual2"
        with self.store.tx():
            self.store.conn.execute(
                "INSERT INTO sleep_run (id, started_at, status, budget) VALUES (?,?,?,?)",
                (run_id, "2026-01-01T00:00:00Z", "running", 1),
            )
        # cites only a lesson: the perception rule must reject it
        lesson = self.store.add_node(
            "lesson", {"when": "a", "do": "b", "because": "c"}, host="dsh"
        )
        proposal_id = sleep.record_proposal(
            self.store,
            run_id=run_id,
            kind="perception",
            subject=lesson,
            payload={"perception": lesson, "sessions": [lesson], "observation": "观察"},
            confidence=0.4,
        )
        proposal = [item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id][0]
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "rejected")

    def test_approval_rechecks_evidence_and_blocks_stale_acceptance(self) -> None:
        first = self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        accepted = sleep.list_proposals(self.store, status="accepted")
        self.assertTrue(accepted)
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node_evidence SET quote = '篡改' WHERE node_id = ?", (first,)
            )
        with self.assertRaises(model.EngramError):
            sleep.decide_proposal(self.store, accepted[0]["id"], approve=True)
        self.assertEqual(
            [item["id"] for item in sleep.list_proposals(self.store, status="rejected")],
            [accepted[0]["id"]],
        )


class SnapshotIsolationTest(SleepCase):
    def test_live_write_during_sleep_is_not_seen_by_the_run(self) -> None:
        snapshot = sleep.take_snapshot(self.paths, self.store.conn)
        try:
            before = len(snapshot.nodes())
            self.store.add_node(
                "lesson", {"when": "运行中写入", "do": "做", "because": "因为"}, host="dsh"
            )
            self.assertEqual(len(snapshot.nodes()), before)
            self.assertEqual(len(self.store.list_nodes(node_type="lesson")), 1)
        finally:
            snapshot.close()

    def test_snapshot_is_read_only(self) -> None:
        snapshot = sleep.take_snapshot(self.paths, self.store.conn)
        try:
            with self.assertRaises(Exception):
                snapshot.conn.execute("DELETE FROM node")
        finally:
            snapshot.close()

    def test_snapshot_file_is_removed_on_close(self) -> None:
        snapshot = sleep.take_snapshot(self.paths, self.store.conn)
        path = snapshot.path
        self.assertTrue(path.exists())
        self.assertEqual(path.parent, self.paths.home)
        snapshot.close()
        self.assertFalse(path.exists())

    def test_snapshot_basename_is_not_an_absolute_path(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        report = self.run_sleep()
        run = sleep.show_run(self.store, report["run"])
        self.assertIsNone(run["snapshot"])


class BudgetResumeTest(SleepCase):
    def test_small_budget_pauses_then_resumes(self) -> None:
        for index in range(6):
            self.claim("用户", "偏好", f"取值 {index}", days=40)
        report = self.run_sleep(budget=1)
        self.assertEqual(report["status"], "paused")
        self.assertIn("cursor", report)
        run_id = report["run"]
        resumed = sleep.run_sleep(
            self.paths, budget=200, run_id=run_id, resume=True, skip_emergence=True
        )
        self.assertEqual(resumed["status"], "done")
        self.assertEqual(resumed["run"], run_id)

    def test_dry_run_changes_nothing(self) -> None:
        node = self.store.add_node(
            "lesson", {"when": "旧", "do": "做", "because": "因为"}, host="dsh"
        )
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node SET updated_at = ? WHERE id = ?", (iso_days_ago(90), node)
            )
        report = self.run_sleep(stale_days=30, dry_run=True)
        self.assertEqual(report["status"], "done")
        self.assertEqual(self.store.get_node(node)["status"], "draft")
        self.assertEqual(sleep.list_proposals(self.store), [])
        # A preview must not leave a run row: it would show up as a paused run
        # and `sleep run --run <id>` would turn the preview into real mutations.
        self.assertEqual(sleep.list_runs(self.store), [])

    def test_empty_jobs_do_not_burn_budget(self) -> None:
        # five claims are enough for the decay scan to finish immediately;
        # the other jobs see nothing and must not consume the budget.
        report = self.run_sleep(budget=10)
        self.assertEqual(report["status"], "done")
        self.assertGreaterEqual(report["remaining"], 5)

    def test_keyset_cursor_does_not_skip_after_status_change(self) -> None:
        # decay changes rows out of the `draft` set while paging; with offset
        # cursors the entries right after a changed row were skipped.
        ids = []
        for index in range(6):
            node = self.store.add_node(
                "lesson", {"when": f"旧 {index}", "do": "做", "because": "因为"}, host="dsh"
            )
            with self.store.tx():
                self.store.conn.execute(
                    "UPDATE node SET updated_at = ? WHERE id = ?",
                    (iso_days_ago(90 + index), node),
                )
            ids.append(node)
        first = self.run_sleep(stale_days=30, budget=3)
        self.run_sleep(
            stale_days=30, budget=100, run_id=first["run"], resume=True
        )
        self.assertEqual(
            [self.store.get_node(node)["status"] for node in ids], ["expired"] * 6
        )


class EmergenceProposalTest(SleepCase):
    """The P3b worker output must pass through review like any other proposal."""

    def _run(self) -> str:
        with self.store.tx():
            self.store.conn.execute(
                "INSERT INTO sleep_run (id, started_at, status, budget) VALUES (?,?,?,?)",
                ("sleep_emergence", "2026-01-01T00:00:00Z", "running", 1),
            )
        return "sleep_emergence"

    def insight(self, *, support=("S1", "S2"), source: str | None = None):
        body = {
            "pattern": "配置改动后必须重启宿主才生效",
            "confidence": 0.9,
            "reasoning": "S1 与 S2 都出现同一现象",
            "counter_hint": "部分配置支持热加载",
            "supported_by": list(support),
            "related_nodes": [],
        }
        if source is not None:
            body["source"] = source
        node = self.store.add_node("insight", body, host="dsh")
        self.store.add_evidence(node, self.episode, "改 DSH 插件配置")
        return node

    def propose(
        self, run_id: str, node: str, support=("S1", "S2"), payload_source: str | None = None
    ) -> dict:
        payload = {
            "insight": node,
            "pattern": "配置改动后必须重启宿主才生效",
            "supported_by": list(support),
            "counter_hint": "",
        }
        if payload_source is not None:
            payload["source"] = payload_source
        proposal_id = sleep.record_proposal(
            self.store,
            run_id=run_id,
            kind="emergence",
            subject=node,
            payload=payload,
            confidence=0.9,
        )
        return [
            item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id
        ][0]

    def test_grounded_emergence_is_accepted(self) -> None:
        run_id = self._run()
        node = self.insight()
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node))
        self.assertEqual(outcome["verdict"], "accepted", outcome["problems"])
        rules = {rule["rule"]: rule["passed"] for rule in outcome["rules"]}
        for name in (
            "emergence.insight",
            "emergence.evidence",
            "evidence.nonempty",
            "emergence.support",
            "draft.not_fact",
        ):
            self.assertIn(name, rules)
            self.assertTrue(rules[name])

    def test_emergence_is_marked_as_a_draft_in_the_queue(self) -> None:
        run_id = self._run()
        node = self.insight()
        proposal = self.propose(run_id, node)
        self.assertTrue(proposal["is_draft"])

    def test_passing_rules_carry_no_failure_detail(self) -> None:
        # A green tick next to "未知提案类型" reads like an error in the CLI.
        run_id = self._run()
        node = self.insight()
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node))
        for rule in outcome["rules"]:
            if rule["passed"]:
                self.assertEqual(rule["detail"], "", rule["rule"])
            else:
                self.assertTrue(rule["detail"], rule["rule"])

    def test_single_source_without_fact_provenance_is_rejected(self) -> None:
        # A reflect-path abstraction (no `source: p3b-fact`) claims a pattern
        # across sessions, so one source is not enough.
        run_id = self._run()
        node = self.insight(support=("S1",))
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node, support=("S1",)))
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(
            any(rule["rule"] == "emergence.support" and not rule["passed"] for rule in outcome["rules"])
        )

    def test_single_session_fact_is_accepted_with_one_source(self) -> None:
        # The structure stage writes one insight per session and marks it
        # `p3b-fact`; demanding two sources for it made every nightly run's
        # emergence proposal get rejected (U1 in the 2026-10-25 report).
        run_id = self._run()
        node = self.insight(support=("S1",), source="p3b-fact")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node, support=("S1",)))
        self.assertEqual(outcome["verdict"], "accepted", outcome["problems"])
        rules = {rule["rule"]: rule for rule in outcome["rules"]}
        self.assertTrue(rules["emergence.support"]["passed"])
        self.assertEqual(rules["emergence.support"]["detail"], "")

    def test_fact_provenance_still_requires_a_named_source(self) -> None:
        run_id = self._run()
        node = self.insight(support=(), source="p3b-fact")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node, support=()))
        self.assertEqual(outcome["verdict"], "rejected")
        failure = next(
            rule for rule in outcome["rules"] if rule["rule"] == "emergence.support"
        )
        self.assertIn("p3b-fact", failure["detail"])

    def test_payload_cannot_self_declare_fact_provenance(self) -> None:
        # Provenance is read from the node body, so a proposal cannot lower its
        # own bar by claiming `source: p3b-fact` in the payload.
        run_id = self._run()
        node = self.insight(support=("S1",))
        proposal = self.propose(
            run_id, node, support=("S1",), payload_source="p3b-fact"
        )
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "rejected")

    def test_evidence_that_does_not_match_its_episode_is_rejected(self) -> None:
        run_id = self._run()
        node = self.insight()
        with self.store.tx():
            self.store.conn.execute(
                "UPDATE node_evidence SET quote = '模型编造的一句话' WHERE node_id = ?", (node,)
            )
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node))
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(
            any(rule["rule"] == "quote.literal" and not rule["passed"] for rule in outcome["rules"])
        )

    def test_promoted_insight_cannot_ride_its_own_proposal(self) -> None:
        run_id = self._run()
        node = self.insight()
        self.store.set_status(node, "active", source="user")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, node))
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(
            any(rule["rule"] == "draft.not_fact" and not rule["passed"] for rule in outcome["rules"])
        )

    def test_proposal_pointing_at_a_non_insight_is_rejected(self) -> None:
        run_id = self._run()
        lesson = self.store.add_node(
            "lesson", {"when": "a", "do": "b", "because": "c"}, host="dsh"
        )
        self.store.add_evidence(lesson, self.episode, "改 DSH 插件配置")
        proposal = self.propose(run_id, lesson)
        outcome = sleep.review_proposal(self.store, proposal)
        self.assertEqual(outcome["verdict"], "rejected")
        self.assertTrue(
            any(rule["rule"] == "emergence.insight" and not rule["passed"] for rule in outcome["rules"])
        )

    def test_emergence_job_skips_cleanly_when_model_files_are_missing(self) -> None:
        # Point the config at a non-existent server so the job takes its
        # "not available" branch instead of loading a 7 GB model in a unit test.
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            config.write_text(
                json.dumps(
                    {
                        "server": {"exe": str(Path(tmp) / "missing-llama-server.exe")},
                        "models": {},
                    }
                ),
                encoding="utf-8",
            )
            report = self.run_sleep(p3b_config=config, skip_emergence=False)
        job = {item["name"]: item for item in report["jobs"]}["emergence"]
        self.assertEqual(job["status"], "skipped")
        self.assertIn("llama-server", job["reason"])

    def test_emergence_job_does_not_run_under_dry_run(self) -> None:
        report = self.run_sleep(dry_run=True, skip_emergence=False)
        job = {item["name"]: item for item in report["jobs"]}["emergence"]
        self.assertEqual(job["status"], "skipped")
        self.assertIn("dry_run", job["reason"])

    def test_emergence_job_respects_the_requested_skip(self) -> None:
        report = self.run_sleep(skip_emergence=True)
        job = {item["name"]: item for item in report["jobs"]}["emergence"]
        self.assertEqual(job["status"], "skipped")
        self.assertIn("--no-emergence", job["reason"])


class GeneralizationProposalTest(SleepCase):
    """A merge proposal names nodes; it never merges them by itself."""

    def _run(self) -> str:
        with self.store.tx():
            self.store.conn.execute(
                "INSERT INTO sleep_run (id, started_at, status, budget) VALUES (?,?,?,?)",
                ("sleep_gen", "2026-01-01T00:00:00Z", "running", 1),
            )
        return "sleep_gen"

    def insight(self, pattern: str) -> str:
        node = self.store.add_node(
            "insight",
            {"pattern": pattern, "confidence": 0.8, "supported_by": ["S1", "S2"]},
            host="dsh",
        )
        self.store.add_evidence(node, self.episode, "改 DSH 插件配置")
        return node

    def propose(self, run_id: str, merges: list[str], statement: str = "配置改动需重启"):
        proposal_id = sleep.record_proposal(
            self.store,
            run_id=run_id,
            kind="generalization",
            subject=merges[0] if merges else None,
            payload={"statement": statement, "merges": merges, "supported_by": ["S1", "S2"]},
            confidence=0.9,
        )
        return [
            item for item in sleep.list_proposals(self.store) if item["id"] == proposal_id
        ][0]

    def test_merging_two_insights_is_accepted(self) -> None:
        run_id = self._run()
        first = self.insight("配置改动需重启宿主")
        second = self.insight("插件配置要重启才生效")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, [first, second]))
        self.assertEqual(outcome["verdict"], "accepted", outcome["problems"])
        rules = {rule["rule"]: rule["passed"] for rule in outcome["rules"]}
        for name in (
            "generalization.merges",
            "generalization.distinct_kind",
            "generalization.statement",
        ):
            self.assertIn(name, rules)
            self.assertTrue(rules[name])

    def test_merging_a_single_node_is_rejected(self) -> None:
        run_id = self._run()
        only = self.insight("唯一一条")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, [only]))
        self.assertEqual(outcome["verdict"], "rejected")

    def test_missing_node_rejects_the_merge(self) -> None:
        run_id = self._run()
        real = self.insight("真实节点")
        outcome = sleep.review_proposal(
            self.store, self.propose(run_id, [real, "insight_不存在"])
        )
        self.assertEqual(outcome["verdict"], "rejected")

    def test_mixed_node_types_are_rejected(self) -> None:
        run_id = self._run()
        insight = self.insight("一条洞见")
        lesson = self.store.add_node(
            "lesson", {"when": "a", "do": "b", "because": "c"}, host="dsh"
        )
        self.store.add_evidence(lesson, self.episode, "改 DSH 插件配置")
        outcome = sleep.review_proposal(self.store, self.propose(run_id, [insight, lesson]))
        self.assertEqual(outcome["verdict"], "rejected")

    def test_merge_does_not_change_any_node(self) -> None:
        run_id = self._run()
        first = self.insight("A")
        second = self.insight("B")
        before = [self.store.get_node(first)["status"], self.store.get_node(second)["status"]]
        sleep.review_proposal(self.store, self.propose(run_id, [first, second]))
        after = [self.store.get_node(first)["status"], self.store.get_node(second)["status"]]
        self.assertEqual(before, after)


class ReportTest(SleepCase):
    def test_dream_report_reads_latest_run(self) -> None:
        self.claim("用户", "偏好", "先计划")
        self.claim("用户", "偏好", "直接动手")
        self.run_sleep()
        report = sleep.dream_report(self.store)
        self.assertEqual(report["run"]["status"], "done")
        self.assertTrue(report["queue"])
        self.assertEqual(report["pending_review"], [])

    def test_dream_without_run_errors(self) -> None:
        with self.assertRaises(model.EngramError):
            sleep.dream_report(self.store)


if __name__ == "__main__":
    unittest.main()
