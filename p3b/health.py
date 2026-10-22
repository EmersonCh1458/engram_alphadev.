"""GPU health guards for the night shift.

A single 6 GB Max-Q card runs for hours at a time on a small laptop chassis.
Two different failures matter and they are NOT the same thing:

  * **thermals** -- the card is too hot right now; slow down or wait.
  * **output integrity** -- the model "finished", but what it produced is
    unusable (truncated by `max_tokens`, empty, or not valid JSON). This one is
    dangerous precisely because it looks like success, so a truncated answer
    must never be written to the store.

Measured on this machine: `temperature.memory` and `power.limit` are NOT
available for the GTX 1060 Max-Q, so nothing here depends on them. The GPU die
temperature and the throttle-reason bitmask are the two signals that work.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable

# Conservative defaults for a Max-Q card. A laptop GPU that sits at 85 C for
# hours is being cooked; 80 C is where we back off, 55 C is where we resume.
PAUSE_TEMP_C = 80
RESUME_TEMP_C = 55
POLL_SECONDS = 15
STABLE_SAMPLES = 3

# `clocks_throttle_reasons.active` is a bitmask that mixes benign states with
# real slowdowns. On this machine an idle card reports 0x1 (`GpuIdle`), so a
# bare `!= 0` test is wrong. Only the bits below mean "the clock is being held
# back":
#   0x2  SwPowerCap          0x4  HwSlowdown
#   0x8  SyncBoost           0x10 SwThermalSlowdown
#   0x20 HwThermalSlowdown   0x40 HwPowerBrakeSlowdown
#   0x80 DisplayClockSetting
THROTTLE_PERFORMANCE_MASK = 0xFE


class HealthError(RuntimeError):
    pass


@dataclass
class GpuHealth:
    temperature_c: int | None
    vram_used_mib: int | None
    vram_total_mib: int | None
    throttle_reasons: str
    source: str = "nvidia-smi"

    @property
    def throttled(self) -> bool:
        """True when the driver reports a *performance* throttle.

        The bitmask includes benign states: `0x1` is `GpuIdle`, which is
        exactly what an idle card reports. Treating that as "throttled" made
        the cooldown loop wait forever on a perfectly cool, idle GPU (observed:
        146 samples at 41 C before timing out). Only the bits that mean the
        clock is being held back count.
        """
        text = (self.throttle_reasons or "").strip().lower()
        if not text or text in ("n/a", "[n/a]"):
            return False
        try:
            bits = int(text, 16)
        except ValueError:
            return False
        return bool(bits & THROTTLE_PERFORMANCE_MASK)

    def as_dict(self) -> dict[str, Any]:
        return {
            "temperature_c": self.temperature_c,
            "vram_used_mib": self.vram_used_mib,
            "vram_total_mib": self.vram_total_mib,
            "throttle_reasons": self.throttle_reasons,
            "throttled": self.throttled,
        }


def _to_int(text: str) -> int | None:
    text = (text or "").strip()
    if not text or text.upper() in ("N/A", "[N/A]", ""):
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def read_gpu_health() -> GpuHealth:
    """One nvidia-smi call. Missing fields come back as None, never guessed."""
    query = "temperature.gpu,memory.used,memory.total,clocks_throttle_reasons.active"
    try:
        out = subprocess.check_output(
            ["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            timeout=20,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HealthError(f"nvidia-smi 不可用，无法确认显卡状态: {exc}") from exc
    line = out.decode("utf-8", errors="replace").strip().splitlines()
    if not line:
        raise HealthError("nvidia-smi 没有返回任何 GPU 信息")
    parts = [part.strip() for part in line[0].split(",")]
    while len(parts) < 4:
        parts.append("")
    return GpuHealth(
        temperature_c=_to_int(parts[0]),
        vram_used_mib=_to_int(parts[1]),
        vram_total_mib=_to_int(parts[2]),
        throttle_reasons=parts[3],
    )


# -- output integrity --------------------------------------------------
INCOMPLETE_REASONS = {
    "length": "输出被 max_tokens 截断",
    "content_filter": "输出被内容过滤截断",
}


@dataclass
class OutputCheck:
    ok: bool
    problems: list[str] = field(default_factory=list)
    finish_reason: str = ""
    content_chars: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "problems": self.problems,
            "finish_reason": self.finish_reason,
            "content_chars": self.content_chars,
        }


def check_completion(
    result: dict[str, Any],
    *,
    require_json: bool = False,
    parser: Callable[[str], Any] | None = None,
) -> OutputCheck:
    """Decide whether a completion is safe to use.

    A truncated completion is the failure mode that looks like success: the
    model stops mid-sentence with `finish_reason=length`, the JSON still parses
    sometimes, and the half-written claim silently enters memory. So `length`
    is a hard failure here, not a warning.
    """
    problems: list[str] = []
    choices = result.get("choices") or []
    if not choices:
        return OutputCheck(ok=False, problems=["响应里没有 choices"])
    choice = choices[0] if isinstance(choices[0], dict) else {}
    finish = str(choice.get("finish_reason") or "")
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    if not isinstance(content, str):
        content = ""
    if finish in INCOMPLETE_REASONS:
        problems.append(f"{INCOMPLETE_REASONS[finish]}（finish_reason={finish}）")
    if not content.strip():
        problems.append("输出内容为空")
    if require_json and content.strip():
        try:
            value = parser(content) if parser else json.loads(content)
        except (ValueError, TypeError):
            problems.append("输出不是合法 JSON")
            value = None
        if parser is None and value is not None and not isinstance(value, (dict, list)):
            problems.append("JSON 顶层不是对象或数组")
    return OutputCheck(
        ok=not problems, problems=problems, finish_reason=finish, content_chars=len(content)
    )


# -- thermal cooldown --------------------------------------------------
class Thermals:
    """Wait until the card is cool, without waiting forever.

    "Wait for it to cool" must be bounded: a laptop with blocked vents never
    reaches the target, and a night job that hangs until morning is worse than
    one that reports "too hot, stopped".
    """

    def __init__(
        self,
        *,
        pause_c: int = PAUSE_TEMP_C,
        resume_c: int = RESUME_TEMP_C,
        poll_seconds: float = POLL_SECONDS,
        stable_samples: int = STABLE_SAMPLES,
        reader: Callable[[], GpuHealth] = read_gpu_health,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if resume_c >= pause_c:
            raise HealthError("恢复温度必须低于暂停温度")
        self.pause_c = pause_c
        self.resume_c = resume_c
        self.poll_seconds = poll_seconds
        self.stable_samples = stable_samples
        self._reader = reader
        self._sleep = sleeper
        self.samples: list[dict[str, Any]] = []

    def too_hot(self) -> bool:
        health = self._reader()
        return health.temperature_c is not None and health.temperature_c >= self.pause_c

    def cool_down(self, *, max_wait_seconds: float = 3600.0) -> dict[str, Any]:
        """Block until cool and stable, or report that it never got there."""
        started = time.monotonic()
        streak = 0
        while True:
            health = self._reader()
            self.samples.append(health.as_dict())
            temp = health.temperature_c
            cool_enough = temp is not None and temp <= self.resume_c
            # A throttling card is not "settled" even if the die reads cool:
            # the reason bits say the driver is still holding it back.
            streak = streak + 1 if cool_enough and not health.throttled else 0
            if streak >= self.stable_samples:
                return {
                    "status": "ready",
                    "waited_s": round(time.monotonic() - started, 1),
                    "temperature_c": temp,
                    "samples": len(self.samples),
                }
            if time.monotonic() - started >= max_wait_seconds:
                return {
                    "status": "timeout",
                    "waited_s": round(time.monotonic() - started, 1),
                    "temperature_c": temp,
                    "samples": len(self.samples),
                    "reason": (
                        f"等待 {max_wait_seconds:.0f}s 仍未降到 {self.resume_c}℃"
                        "（或仍在节流），不再无限等待"
                    ),
                }
            self._sleep(self.poll_seconds)


def idle_seconds(minutes: float) -> float:
    return max(0.0, float(minutes)) * 60.0
