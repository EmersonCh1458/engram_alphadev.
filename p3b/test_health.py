"""P3c health tests: thermal guards and output-integrity checks.

Everything is driven through injected readers/sleepers, so no GPU is needed.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from health import (  # noqa: E402
    GpuHealth,
    HealthError,
    Thermals,
    check_completion,
    idle_seconds,
)


def gpu(temp=None, used=None, total=6144, throttle="0x0000000000000000"):
    return GpuHealth(
        temperature_c=temp, vram_used_mib=used, vram_total_mib=total,
        throttle_reasons=throttle,
    )


class ThrottleTest(unittest.TestCase):
    def test_zero_bitmask_is_not_throttling(self) -> None:
        self.assertFalse(gpu(throttle="0x0000000000000000").throttled)

    def test_gpu_idle_is_not_throttling(self) -> None:
        # Observed on this machine: an idle card reports 0x1 (GpuIdle). Treating
        # that as throttled made the cooldown loop spin until timeout.
        self.assertFalse(gpu(throttle="0x0000000000000001").throttled)

    def test_thermal_slowdown_is_throttling(self) -> None:
        self.assertTrue(gpu(throttle="0x0000000000000020").throttled)

    def test_power_cap_is_throttling(self) -> None:
        self.assertTrue(gpu(throttle="0x0000000000000002").throttled)

    def test_idle_plus_thermal_still_counts_as_throttling(self) -> None:
        self.assertTrue(gpu(throttle="0x0000000000000021").throttled)

    def test_hw_slowdown_is_throttling(self) -> None:
        self.assertTrue(gpu(throttle="0x0000000000000004").throttled)

    def test_unavailable_bitmask_is_not_throttling(self) -> None:
        # Max-Q cards report [N/A] here; that must not look like a throttle.
        self.assertFalse(gpu(throttle="[N/A]").throttled)
        self.assertFalse(gpu(throttle="").throttled)


class CompletionCheckTest(unittest.TestCase):
    def response(self, content, finish="stop"):
        return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}

    def test_normal_completion_passes(self) -> None:
        check = check_completion(self.response('{"a":1}'), require_json=True)
        self.assertTrue(check.ok, check.problems)

    def test_truncated_output_fails_even_if_json_parses(self) -> None:
        # The dangerous case: half a claim that still happens to parse.
        check = check_completion(self.response('{"a":1}', finish="length"), require_json=True)
        self.assertFalse(check.ok)
        self.assertTrue(any("截断" in item for item in check.problems))

    def test_empty_output_fails(self) -> None:
        self.assertFalse(check_completion(self.response("   ")).ok)

    def test_missing_choices_fails(self) -> None:
        self.assertFalse(check_completion({}).ok)

    def test_invalid_json_fails_when_required(self) -> None:
        check = check_completion(self.response("not json"), require_json=True)
        self.assertFalse(check.ok)
        self.assertTrue(any("JSON" in item for item in check.problems))

    def test_invalid_json_is_fine_when_not_required(self) -> None:
        self.assertTrue(check_completion(self.response("普通文本")).ok)

    def test_custom_parser_is_used(self) -> None:
        check = check_completion(
            self.response("```json\n{}\n```"),
            require_json=True,
            parser=lambda text: {"ok": True},
        )
        self.assertTrue(check.ok, check.problems)


class ThermalTest(unittest.TestCase):
    def make(self, readings, **kwargs):
        """A Thermals whose reader walks a script of temperatures."""
        script = list(readings)
        slept: list[float] = []

        def reader():
            value = script.pop(0) if len(script) > 1 else script[0]
            if isinstance(value, GpuHealth):
                return value
            return gpu(temp=value)

        thermal = Thermals(reader=reader, sleeper=lambda s: slept.append(s), **kwargs)
        thermal.slept = slept
        return thermal

    def test_already_cool_returns_immediately(self) -> None:
        # A card that is already cool still needs `stable_samples` confirmations;
        # the point is that it never *waits*, only re-reads.
        thermal = self.make([40], poll_seconds=1, stable_samples=3)
        outcome = thermal.cool_down()
        self.assertEqual(outcome["status"], "ready")
        self.assertEqual(len(thermal.slept), 2)
        self.assertEqual(thermal.samples[-1]["temperature_c"], 40)

    def test_waits_until_cool_and_stable(self) -> None:
        # 75 -> 60 -> 50,50,50 : needs three consecutive cool samples
        thermal = self.make([75, 60, 50, 50, 50], poll_seconds=2, stable_samples=3)
        outcome = thermal.cool_down()
        self.assertEqual(outcome["status"], "ready")
        self.assertEqual(outcome["temperature_c"], 50)
        self.assertEqual(len(thermal.slept), 4)

    def test_single_cool_reading_is_not_enough(self) -> None:
        thermal = self.make([70, 50, 72, 50, 50, 50], poll_seconds=1, stable_samples=3)
        outcome = thermal.cool_down()
        self.assertEqual(outcome["status"], "ready")
        # the 72 broke the streak, so it took longer than a naive count
        self.assertGreaterEqual(len(thermal.slept), 5)

    def test_timeout_reports_instead_of_hanging(self) -> None:
        thermal = self.make([95], poll_seconds=0.01, stable_samples=1)
        outcome = thermal.cool_down(max_wait_seconds=0)
        self.assertEqual(outcome["status"], "timeout")
        self.assertIn("不再无限等待", outcome["reason"])

    def test_throttled_card_is_not_considered_settled(self) -> None:
        hot = gpu(temp=40, throttle="0x0000000000000004")
        cool = gpu(temp=40, throttle="0x0000000000000000")
        thermal = self.make([hot, hot, cool], poll_seconds=0.01, stable_samples=1)
        outcome = thermal.cool_down()
        self.assertEqual(outcome["status"], "ready")
        self.assertGreaterEqual(len(thermal.slept), 2)

    def test_read_only_temperature_treats_missing_as_not_cool(self) -> None:
        # If the driver cannot report a temperature we cannot claim it is cool.
        thermal = self.make([None], poll_seconds=0.01, stable_samples=1)
        outcome = thermal.cool_down(max_wait_seconds=0)
        self.assertEqual(outcome["status"], "timeout")

    def test_resume_must_be_below_pause(self) -> None:
        with self.assertRaises(HealthError):
            Thermals(pause_c=60, resume_c=70)

    def test_too_hot_reads_current_temperature(self) -> None:
        thermal = self.make([85], pause_c=80)
        self.assertTrue(thermal.too_hot())
        thermal = self.make([50], pause_c=80)
        self.assertFalse(thermal.too_hot())


class IdleTest(unittest.TestCase):
    def test_one_hour_is_thirty_six_hundred_seconds(self) -> None:
        self.assertEqual(idle_seconds(60), 3600)

    def test_negative_becomes_zero(self) -> None:
        self.assertEqual(idle_seconds(-5), 0)


if __name__ == "__main__":
    unittest.main()
