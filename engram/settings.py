"""User-editable settings: one file, one schema, validated before it hits disk.

`settings.json` is the single source of truth for options the person can change
(recall budget, capture toggles, appearance, sleep schedule). It is the file the
desktop app and the console read and write; editing it by hand is equally
supported. Detected values (host, project) stay in `config.json`; settings
override them when both exist.

Two different lifetimes live in this schema:

* Hook runtime parameters (currently `recall.budget` / `recall.limit`) are
  **snapshotted into the host profile at install time**. The hook does not read
  this file on every turn (a 1.5 s hot path must stay hot), so changing these
  values takes effect only after `engram install --hook` runs again.
* `capture.*` and `sleep.*` are **recorded preferences only** today: they are
  stored and displayed, but capture/sleep read their own arguments.

The file is additive: missing keys are filled from DEFAULTS on read, so an old
file keeps working after a new option is introduced.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .config import atomic_write_bytes
from .model import EngramError

SETTINGS_VERSION = 1
SETTINGS_NAME = "settings.json"

DEFAULTS: dict[str, Any] = {
    "version": SETTINGS_VERSION,
    "recall": {"budget": 800, "limit": 6},
    "capture": {"enabled": True, "hook": True},
    "sleep": {"schedule": "manual", "budget": 200},
    "publish": {"default_target": None},
    "appearance": {"theme": "dark", "density": "compact", "motion": "full"},
    "advanced": {"read_only": False},
}

ENUMS = {
    ("sleep", "schedule"): ("manual", "daily", "weekly"),
    ("appearance", "theme"): ("dark", "light"),
    ("appearance", "density"): ("compact", "standard"),
    ("appearance", "motion"): ("full", "reduced"),
}

RANGES = {
    ("recall", "budget"): (100, 4000),
    ("recall", "limit"): (1, 8),
    ("sleep", "budget"): (50, 2000),
}


def settings_path(home: str | Path) -> Path:
    return Path(home) / SETTINGS_NAME


def defaults() -> dict[str, Any]:
    return copy.deepcopy(DEFAULTS)


def normalize(data: Any) -> dict[str, Any]:
    """Deep-merge onto defaults; drop unknown keys instead of rejecting reads."""
    merged = defaults()
    if not isinstance(data, dict):
        return merged
    for section, value in data.items():
        if section not in DEFAULTS:
            continue
        if isinstance(DEFAULTS[section], dict):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in DEFAULTS[section]:
                        merged[section][key] = item
        else:
            merged[section] = value
    return merged


def flatten(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, name + "."))
        else:
            flat[name] = value
    return flat


def validate(data: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["设置顶层必须是对象"]
    unknown = sorted(set(data) - set(DEFAULTS))
    for key in unknown:
        errors.append(f"未知设置项：{key}")
    for section, section_default in DEFAULTS.items():
        if section == "version":
            continue
        value = data.get(section)
        if value is None:
            continue
        if isinstance(section_default, dict):
            if not isinstance(value, dict):
                errors.append(f"{section} 必须是对象")
                continue
            unknown_keys = sorted(set(value) - set(section_default))
            for key in unknown_keys:
                errors.append(f"未知设置项：{section}.{key}")
        if isinstance(section_default, bool) and not isinstance(value, bool):
            errors.append(f"{section} 必须是布尔值")

    def check_bool(section: str, key: str) -> None:
        value = (data.get(section) or {}).get(key)
        if value is not None and not isinstance(value, bool):
            errors.append(f"{section}.{key} 必须是布尔值")

    def check_int(section: str, key: str) -> None:
        value = (data.get(section) or {}).get(key)
        if value is None:
            return
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append(f"{section}.{key} 必须是整数")
            return
        low, high = RANGES[(section, key)]
        if not low <= value <= high:
            errors.append(f"{section}.{key} 必须在 {low}..{high} 之间")

    check_int("recall", "budget")
    check_int("recall", "limit")
    check_int("sleep", "budget")
    check_bool("capture", "enabled")
    check_bool("capture", "hook")
    check_bool("advanced", "read_only")

    for (section, key), allowed in ENUMS.items():
        value = (data.get(section) or {}).get(key)
        if value is not None and value not in allowed:
            errors.append(f"{section}.{key} 必须是 {'/'.join(allowed)} 之一")

    target = (data.get("publish") or {}).get("default_target")
    if target is not None and not isinstance(target, str):
        errors.append("publish.default_target 必须是字符串或 null")
    version = data.get("version", SETTINGS_VERSION)
    if not isinstance(version, int) or version < 1:
        errors.append("version 必须是正整数")
    return errors


def deep_merge(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge `incoming` onto `base`: nested dicts merge, everything else wins.

    A console save used to replace the whole document, so a partial write (the
    desktop app sends only the section it changed) reset every omitted value to
    DEFAULTS. Merging first keeps read-modify-write honest.
    """
    merged = copy.deepcopy(base)
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load(home: str | Path) -> dict[str, Any]:
    path = settings_path(home)
    if not path.exists():
        return defaults()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise EngramError(f"设置文件不是合法 JSON：{path}（{exc}）") from exc
    if not isinstance(raw, dict):
        raise EngramError(f"设置文件顶层必须是对象：{path}")
    return normalize(raw)


def save(home: str | Path, data: Any, *, merge: bool = True) -> dict[str, Any]:
    """Validate and write settings atomically.

    By default the incoming document is deep-merged into the stored one first,
    so a partial save preserves every omitted key instead of resetting it to
    DEFAULTS. Pass `merge=False` to replace the document wholesale.
    """
    if merge and isinstance(data, dict):
        data = deep_merge(load(home), data)
    errors = validate(data)
    if errors:
        raise EngramError("设置校验失败：\n- " + "\n- ".join(errors))
    normalized = normalize(data)
    normalized["version"] = SETTINGS_VERSION
    path = settings_path(home)
    Path(home).mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(
        path, (json.dumps(normalized, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    return normalized


def diff(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    left = flatten(before)
    right = flatten(after)
    changes = []
    for key in sorted(set(left) | set(right)):
        if left.get(key) != right.get(key):
            changes.append({"key": key, "before": left.get(key), "after": right.get(key)})
    return changes


# -- compatibility with older files -----------------------------------------


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Fill defaults and bump the version; unknown keys are kept out."""
    merged = normalize(data)
    merged["version"] = SETTINGS_VERSION
    return merged
