"""Three-stage nightly reflection pipeline with resumable state.

    SNAPSHOT -> SUMMARIZE(4B) -> REFLECT(12B) -> GROUND(4B) -> PROPOSE -> DONE

Every transition is appended to `runs/<run_id>.jsonl` *before* the work runs,
so a crash, sleep or reboot resumes from the last completed unit instead of
starting over. Units are the (updated_at, id) keyset chunks of experiences.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from bridge import StoreBridge
from health import Thermals, check_completion, idle_seconds
import tagger

# `engram` only becomes importable because the bridge pins PYTHONPATH to the
# repo root for its CLI subprocesses; the worker process itself may have been
# started from `p3b/`, so make the repo importable here too.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
try:
    from engram import gitactivity
except ImportError:  # pragma: no cover - only when run outside the repo
    gitactivity = None


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
from prompts import (
    GROUND_SCHEMA,
    REFLECT_SCHEMA,
    SUMMARIZE_SCHEMA,
    ground_messages,
    reflect_messages,
    summarize_messages,
)
from server_mgr import ModelSpec, ServerError, ServerManager, vram_used_mib


def load_config(path: Path) -> dict[str, Any]:
    """JSON on purpose: `tomllib` is 3.11+, and this project targets 3.10."""
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


class BudgetExceeded(RuntimeError):
    """The per-run model-call budget is spent; stop, keep the cursor.

    Raised instead of quietly continuing: a night that overshoots its declared
    budget has broken the contract the sleep job runs under. Propagating lets
    `run()` return `paused`, and every line already in the log keeps the work
    done so far resumable.
    """


def spec_from(config: dict[str, Any], name: str) -> ModelSpec:
    block = config["models"][name]
    mmproj = block.get("mmproj") or None
    return ModelSpec(
        name=name,
        path=Path(block["path"]),
        mmproj=Path(mmproj) if mmproj else None,
        ngl=int(block["ngl"]),
        ctx=int(block["ctx"]),
    )


def _insight_id(event: dict[str, Any]) -> str:
    """Pull the written insight id out of a `remember` CLI result."""
    result = event.get("result") or {}
    payload = result.get("payload") or {}
    for key in ("id", "node", "node_id"):
        value = payload.get(key) or result.get(key)
        if isinstance(value, str) and value:
            return value
    nested = payload.get("node")
    if isinstance(nested, dict) and nested.get("id"):
        return str(nested["id"])
    return ""


def summary_budget(text_len: int) -> int:
    """Output tokens for one summary, scaled to how much there is to describe.

    A real 54k/70k-character session needs room for intent + outcome + actions +
    facts + quotes, while a short one must not waste the shared 4096-token
    context on a long answer. 900 was a flat guess; this keeps 600 for the
    smallest sessions and never exceeds 1100 (which still leaves the transcript
    room inside 4096 tokens).
    """
    return max(600, min(1100, text_len // 8))


def summary_retry_text(text: str, limit: int = 4000) -> str:
    """Window for a retry after a truncated summary.

    The head of a session establishes the intent but the tail carries the
    conclusions and the last user correction, so a long session is retried on
    its tail rather than on the same head that just overflowed the answer.
    """
    return text if len(text) <= limit else text[-limit:]


def extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            value = json.loads(text[start: end + 1])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


class RunLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, event: dict[str, Any]) -> None:
        event = {**event, "ts": round(time.time(), 3)}
        with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")

    def events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def state(self) -> dict[str, Any]:
        state: dict[str, Any] = {
            "summaries": {}, "cursor": None, "done": False, "insights": [],
            "generalizations": [], "calls": 0,
        }
        for event in self.events():
            kind = event.get("event")
            if kind == "summary":
                state["summaries"][event["experience"]] = event["summary"]
            elif kind == "cursor":
                state["cursor"] = event["after"]
            elif kind in ("insight_written", "fact_written"):
                # The reflect path logs `insight_written`, the structure path
                # logs `fact_written`; both write a draft insight. Reading only
                # the first name made a real run report "0 insights" while the
                # log held a written node, so the sleep job queued no proposal.
                node_id = _insight_id(event)
                if node_id and node_id not in state["insights"]:
                    state["insights"].append(node_id)
            elif kind == "generalizations":
                # Kept for the caller: a generalization is a proposal about
                # existing nodes, so it travels as data rather than as a node.
                state["generalizations"] = event.get("items") or []
            elif kind == "llm_call":
                # Counted from the log so a resumed night inherits what it has
                # already spent; a fresh counter would double the budget.
                state["calls"] += 1
            elif kind == "done":
                state["done"] = True
        return state


class Pipeline:
    def __init__(self, config: dict[str, Any], *, home: Path | None = None) -> None:
        self.config = config
        self.home = home or Path(config["engram"]["home"]).expanduser()
        self.bridge = StoreBridge(self.home / "engram.db", cli_home=self.home)
        self.manager = ServerManager(
            exe=Path(config["server"]["exe"]),
            host=config["server"]["host"],
            port=int(config["server"]["port"]),
            log_path=Path(__file__).resolve().parent / "runs" / "llama-server.log",
            vram_limit_mib=int(config["vram"]["limit_mib"]),
            idle_mib=int(config["vram"]["idle_mib"]),
        )
        self.summarizer = spec_from(config, "summarizer")
        self.reflector = spec_from(config, "reflector")
        # Optional: a small dedicated vision model. Without it, vision falls
        # back to whichever other model carries a projector.
        self.vision = spec_from(config, "vision") if "vision" in config["models"] else None
        # Optional: the screening model used by automatic tagging.
        self.tagger = spec_from(config, "tagger") if "tagger" in config["models"] else None
        self.budget = config["budget"]

    # -- accounting ------------------------------------------------------
    def call_model(self, log: RunLog, state: dict[str, Any], stage: str, **kwargs: Any) -> Any:
        """Every model call goes through here so the budget is actually enforced.

        The budget used to be declared in config and read by nothing, which is
        the worst kind of setting: it looks like a limit and silently is not
        one. Counting lives in the run log, so a resumed night inherits what it
        already spent instead of getting a fresh allowance.
        """
        limit = int(self.budget.get("reflect_calls") or 0)
        if limit > 0 and state["calls"] >= limit:
            raise BudgetExceeded(
                f"模型调用预算已用尽（{state['calls']}/{limit}），停在 {stage}"
            )
        result = self.manager.chat(**kwargs)
        state["calls"] += 1
        log.append({"event": "llm_call", "stage": stage, "n": state["calls"],
                    "tok_s": result.get("_tok_s"),
                    "completion_tokens": (result.get("usage") or {}).get("completion_tokens")})
        return result

    # -- stage 0 ---------------------------------------------------------
    def tag(self, log: RunLog, state: dict[str, Any]) -> list[dict[str, Any]]:
        """Screen the week and fill the sleep pool (automatic mode only).

        The result goes through the same `pool` validation as a manual batch:
        an id the screener invented is dropped, and nothing is written that the
        manual path could not have written.
        """
        settings = self.config.get("tagging", {})
        if not settings.get("enabled"):
            log.append({"event": "stage", "stage": "tag", "result": "skipped",
                        "reason": "自动打标未启用（tagging.enabled=false）"})
            return []
        if self.tagger is None:
            log.append({"event": "stage", "stage": "tag", "result": "skipped",
                        "reason": "config 里没有 tagger 模型"})
            return []

        since_days = int(settings.get("since_days", 7))
        with self.bridge.snapshot() as conn:
            rows = self.bridge.experiences(conn, limit=500)
            pooled = {row["experience_id"]: row for row in self.bridge.pool_entries(conn)}
            nodes = self.bridge.active_nodes(conn)
        candidates = []
        for row in rows:
            body = row.get("body") or {}
            entry = pooled.get(row["id"])
            candidates.append({
                "experience_id": row["id"],
                "updated_at": row.get("updated_at", ""),
                "intent": body.get("intent", ""),
                "outcome": body.get("outcome", ""),
                "actions": len(body.get("actions") or []),
                "pooled": entry is not None and entry["state"] != "skipped",
            })
        window = tagger.window_candidates(
            candidates, since_days=since_days, now_iso=_now_iso()
        )
        if not window:
            log.append({"event": "stage", "stage": "tag", "result": "skipped",
                        "reason": f"最近 {since_days} 天没有未打标的会话"})
            return []

        activity_lines: list[str] = []
        activity_error = ""
        if gitactivity is not None:
            activity = gitactivity.collect(
                settings.get("project_root") or None, since_days=since_days
            )
            activity_lines = activity.summary_lines()
            activity_error = activity.error
        log.append({"event": "tag_window", "candidates": len(window),
                    "since_days": since_days,
                    "git_lines": len(activity_lines),
                    "git_error": activity_error})
        self.manager.start(self.tagger)
        try:
            result = self.call_model(
                log, state, "tag",
                messages=tagger.build_messages(
                    window,
                    git_lines=activity_lines,
                    node_titles=[f"{node['type']}: {node['title']}" for node in nodes],
                    since_days=since_days,
                ),
                max_tokens=1200,
                temperature=0.1,
                json_schema=tagger.TAG_SCHEMA,
            )
        finally:
            self.manager.stop()
        check = check_completion(result, require_json=True, parser=extract_json)
        if not check.ok:
            log.append({"event": "output_incomplete", "stage": "tag",
                        "problems": check.problems})
            return []
        text = result["choices"][0]["message"]["content"]
        items = tagger.parse_reply(text, allowed_ids={c["experience_id"] for c in window})
        log.append({"event": "tagged", "kept": len(items), "offered": len(window),
                    "tok_s": result["_tok_s"], "items": items})
        state["tagged"] = items
        return items

    # -- stage 1 ---------------------------------------------------------
    def collect_images(self, episodes: list[str]) -> list[str]:
        """Images from the episodes about to be summarised.

        The cap is per experience, not per episode: a session that pasted ten
        screenshots should not turn one summary into a context explosion.
        """
        limit = int(self.config.get("images", {}).get("per_summary", 2))
        if limit <= 0:
            return []
        found: list[str] = []
        for episode_id in episodes:
            for data in self.bridge.episode_images(episode_id, limit=limit - len(found)):
                found.append(data)
                if len(found) >= limit:
                    return found
        return found

    def vision_spec(self) -> ModelSpec:
        """The model that reads pictures - preferably a small dedicated one.

        Using the 12B reflector for vision worked, but it costs a full 12B
        load (~4.5 tok/s) just to look at a screenshot. A small vision model
        keeps text at 4B speed and only pays the vision tax when an image is
        actually present.
        """
        for spec in (self.vision, self.summarizer, self.reflector):
            if spec is not None and spec.mmproj is not None:
                return spec
        raise ServerError(
            "配置里没有任何模型挂载多模态投影（mmproj），无法处理带图片的会话；"
            "按设计不降级为纯文本"
        )

    def summarize(self, log: RunLog, state: dict[str, Any]) -> None:
        # The small summarizer has no projector; the reflector does. A session
        # with a picture therefore needs the bigger model, because refusing
        # the image (or worse, pretending to read it) would silently lose what
        # the user actually sent. Model swaps are expensive, so this only
        # happens when an image is really there.
        # A machine with no projector at all can still summarise text; only
        # the picture-bearing sessions have to be refused, and refusing them
        # loudly is better than pretending to have read them.
        try:
            vision: ModelSpec | None = self.vision_spec()
        except ServerError as exc:
            vision = None
            log.append({"event": "no_vision_model", "reason": str(exc)})
        active = self.summarizer
        self.manager.start(active)
        try:
            with self.bridge.snapshot() as conn:
                # Only what a tagging run chose. Nothing is summarised just
                # because it exists: a night's cost is proportional to the
                # pool, not to the whole history.
                batch = self.bridge.experiences_in_pool(conn, limit=64)
                if not batch:
                    log.append({"event": "stage", "stage": "summarize", "result": "skipped",
                                "reason": "睡眠池里没有 pending 的 worth_sleep 条目",
                                "db": str(self.bridge.db_path)})
                    return
                for node in batch:
                    if node["id"] in state["summaries"]:
                        log.append({"event": "summary_already_done", "experience": node["id"]})
                        continue
                    episodes = self.bridge.episodes_for(conn, node["id"])
                    text = "\n".join(self.bridge.episode_text(ep) for ep in episodes)
                    log.append({"event": "summary_begin", "experience": node["id"],
                                "episodes": len(episodes), "text_len": len(text.strip())})
                    if not text.strip():
                        log.append(
                            {"event": "summary_skipped", "experience": node["id"],
                             "reason": "no episode text"}
                        )
                        continue
                    images = self.collect_images(episodes)
                    if images and vision is None:
                        log.append(
                            {"event": "summary_skipped", "experience": node["id"],
                             "reason": "会话带图片但没有可用的视觉模型；不降级为纯文本"}
                        )
                        continue
                    wanted = vision if images else self.summarizer
                    assert wanted is not None
                    if wanted.name != active.name:
                        self.manager.start(wanted)
                        active = wanted
                        log.append({"event": "model_switch", "to": active.name,
                                    "reason": "session has images" if images else "text only"})
                    budget = summary_budget(len(text))
                    try:
                        result = self.call_model(
                            log, state, "summarize",
                            messages=summarize_messages(text, image_count=len(images)),
                            max_tokens=budget,
                            json_schema=SUMMARIZE_SCHEMA,
                            images=images or None,
                        )
                    except ServerError as exc:
                        log.append({"event": "summary_failed", "experience": node["id"],
                                    "error": str(exc)})
                        continue
                    # A truncated completion can still be valid JSON; it must
                    # not become a "summary" the rest of the night reasons from.
                    check = check_completion(
                        result, require_json=True, parser=extract_json
                    )
                    if not check.ok and check.finish_reason == "length":
                        # Cut off mid-answer: retry once on the tail with a
                        # brevity instruction instead of losing the session.
                        log.append({"event": "summary_retry",
                                    "experience": node["id"],
                                    "text_len": len(text), "budget": budget})
                        retry_text = summary_retry_text(text)
                        try:
                            result = self.call_model(
                                log, state, "summarize",
                                messages=summarize_messages(
                                    retry_text,
                                    image_count=len(images),
                                    max_chars=len(retry_text),
                                    brevity=True,
                                ),
                                max_tokens=budget,
                                json_schema=SUMMARIZE_SCHEMA,
                                images=images or None,
                            )
                        except ServerError as exc:
                            log.append({"event": "summary_failed",
                                        "experience": node["id"], "error": str(exc)})
                            continue
                        check = check_completion(
                            result, require_json=True, parser=extract_json
                        )
                    if not check.ok:
                        log.append({"event": "output_incomplete",
                                    "experience": node["id"],
                                    "stage": "summarize",
                                    "problems": check.problems,
                                    "finish": check.finish_reason})
                        continue
                    summary = extract_json(result["choices"][0]["message"]["content"])
                    if summary is None:
                        log.append({"event": "summary_failed", "experience": node["id"],
                                    "error": "invalid json"})
                        continue
                    log.append(
                        {"event": "summary", "experience": node["id"],
                         "episodes": episodes, "summary": summary,
                         "images": len(images), "tok_s": result["_tok_s"]}
                    )
                    state["summaries"][node["id"]] = summary
                log.append({"event": "stage", "stage": "summarize", "result": "complete",
                            "summaries": len(state["summaries"])})
        finally:
            self.manager.stop()

    # -- stage 2 ---------------------------------------------------------
    def reflect(self, log: RunLog, state: dict[str, Any]) -> list[dict[str, Any]]:
        summaries = list(state["summaries"].items())
        if len(summaries) < 2:
            log.append({"event": "stage", "stage": "reflect", "result": "skipped",
                        "reason": "need >=2 summaries"})
            return []
        with self.bridge.snapshot() as conn:
            nodes = self.bridge.active_nodes(conn)
        node_list = [f"{node['id']} ({node['status']}) {node['title']}" for node in nodes]
        self.manager.start(self.reflector)
        try:
            result = self.call_model(
                log, state, "reflect",
                messages=reflect_messages([s for _, s in summaries], node_list),
                max_tokens=700,
                temperature=0.4,
                json_schema=REFLECT_SCHEMA,
            )
        finally:
            self.manager.stop()
        # A truncated reflection is worse than none: the emergences below would
        # be parsed out of a half-written object and still look plausible.
        check = check_completion(result, require_json=True, parser=extract_json)
        if not check.ok:
            log.append({"event": "output_incomplete", "stage": "reflect",
                        "problems": check.problems})
            return []
        payload = extract_json(result["choices"][0]["message"]["content"]) or {"emergences": []}
        valid_ids = {node["id"] for node in nodes}
        kept = []
        for item in payload.get("emergences", []):
            support = [s for s in item.get("supported_by", []) if s]
            if len(support) < 2:
                log.append({"event": "emergence_dropped", "pattern": item.get("pattern"),
                            "reason": "fewer than 2 supporting summaries"})
                continue
            related = [n for n in item.get("related_nodes", []) if n in valid_ids]
            if len(related) != len(item.get("related_nodes", [])):
                log.append({"event": "emergence_trimmed", "pattern": item.get("pattern"),
                            "dropped_nodes": [n for n in item.get("related_nodes", [])
                                              if n not in valid_ids]})
            item["related_nodes"] = related
            kept.append(item)
        log.append({"event": "emergences", "items": kept, "tok_s": result["_tok_s"]})

        # Generalizations fold existing nodes together. Like emergences they
        # only become *proposals*; nothing is merged here, and a citation that
        # does not exist is dropped rather than trusted. Only insight-like
        # nodes are mergeable: a 12B run really did put an `experience` into
        # `merges`, which the review pass then (correctly) rejected - so filter
        # by type here instead of shipping a proposal that cannot pass.
        mergeable = {
            node["id"]
            for node in nodes
            if node.get("type") in ("insight", "lesson", "claim")
        }
        general = []
        for item in payload.get("generalizations", []):
            raw = [str(n) for n in item.get("merges", []) if n]
            merges = [n for n in raw if n in valid_ids and n in mergeable]
            support = [s for s in item.get("supported_by", []) if s]
            if len(merges) != len(raw):
                log.append({"event": "generalization_trimmed",
                            "statement": item.get("statement"),
                            "dropped_nodes": [n for n in raw if n not in merges],
                            "reason": "只能合并已存在的 insight/lesson/claim"})
            if len(merges) < 2 or len(support) < 2:
                log.append({"event": "generalization_dropped",
                            "statement": item.get("statement"),
                            "reason": "需要 ≥2 个可合并节点且 ≥2 条摘要支持"})
                continue
            item["merges"] = merges
            general.append(item)
        if general:
            log.append({"event": "generalizations", "items": general})
        return kept

    # -- stage 3 ---------------------------------------------------------
    def ground(self, log: RunLog, state: dict[str, Any], emergences: list[dict[str, Any]]) -> None:
        if not emergences:
            return
        self.manager.start(self.summarizer)
        try:
            for item in emergences:
                # Ground against the REAL episode text, not the summary JSON.
                # Feeding summaries made the pipeline depend on the model
                # happening to copy a literal sentence into `episode_quotes`:
                # when it paraphrased instead, every quote was rejected for a
                # reason that had nothing to do with the finding being wrong.
                episodes: dict[str, str] = {}
                for experience in state["summaries"]:
                    for episode in self._episodes_for_experience(experience):
                        text = self.bridge.episode_text(episode)
                        if text.strip():
                            episodes[episode] = text
                if not episodes:
                    log.append({"event": "ground_skipped", "pattern": item["pattern"],
                                "reason": "没有可用的 episode 原文"})
                    continue
                try:
                    result = self.call_model(
                        log, state, "ground",
                        messages=ground_messages(item["pattern"], item.get("reasoning", ""), episodes),
                        max_tokens=300,
                        json_schema=GROUND_SCHEMA,
                    )
                except ServerError as exc:
                    log.append({"event": "ground_failed", "pattern": item["pattern"],
                                "error": str(exc)})
                    continue
                payload = extract_json(result["choices"][0]["message"]["content"]) or {}
                verified = []
                for quote in payload.get("quotes", []):
                    target = str(quote.get("episode_id", ""))
                    text = quote.get("quote", "")
                    # The model may only quote text it was actually given.
                    source = episodes.get(target, "")
                    if source and text and text in source:
                        verified.append(quote)
                    else:
                        log.append({"event": "quote_rejected", "pattern": item["pattern"],
                                    "episode": target, "quote": text[:120]})
                log.append({"event": "grounded", "pattern": item["pattern"],
                            "verified": verified, "rejected": len(payload.get("quotes", [])) - len(verified)})
                if verified:
                    self.write_insight(log, item, verified)
        finally:
            self.manager.stop()

    def structure_facts(
        self, log: RunLog, state: dict[str, Any]
    ) -> None:
        """Turn 4B's per-session facts into evidence-carrying insight drafts.

        `facts` is the one part of the summary that asserts something lasting,
        so it must clear the same bar as an emergence: a literal quote from the
        episode the model actually read. A fact whose quote cannot be located
        in the source is dropped, not softened.

        These are single-session facts, so `supported_by` is the session itself
        rather than ">= 2 summaries" - that rule belongs to cross-session
        emergences, not to what one session clearly established.
        """
        candidates: list[tuple[str, dict[str, Any], list[str]]] = []
        for experience, summary in state["summaries"].items():
            for fact in summary.get("facts") or []:
                text = str((fact or {}).get("text", "")).strip()
                if not text:
                    continue
                candidates.append((experience, fact, [summary]))
        if not candidates:
            log.append({"event": "stage", "stage": "structure", "result": "skipped",
                        "reason": "没有 %s" % "facts"})
            return

        self.manager.start(self.summarizer)
        try:
            for experience, fact, summaries in candidates:
                episodes = self._episodes_for_experience(experience)
                if not episodes:
                    log.append({"event": "fact_dropped", "text": fact["text"][:60],
                                "reason": "会话没有 episode，无法取原文证据"})
                    continue
                # The grounding model must see the REAL episode text: asking it
                # for a literal quote out of a JSON summary would guarantee
                # every fact is rejected for the wrong reason.
                payload_episodes = {
                    episode: self.bridge.episode_text(episode) for episode in episodes
                }
                payload_episodes = {
                    key: value for key, value in payload_episodes.items() if value.strip()
                }
                if not payload_episodes:
                    log.append({"event": "fact_dropped", "text": fact["text"][:60],
                                "reason": "episode 内容为空"})
                    continue
                try:
                    result = self.call_model(
                        log, state, "structure",
                        messages=ground_messages(fact["text"], fact.get("kind", ""), payload_episodes),
                        max_tokens=200,
                        json_schema=GROUND_SCHEMA,
                    )
                except ServerError as exc:
                    log.append({"event": "fact_ground_failed", "text": fact["text"][:60],
                                "error": str(exc)})
                    continue
                check = check_completion(result, require_json=True, parser=extract_json)
                if not check.ok:
                    log.append({"event": "output_incomplete", "stage": "structure",
                                "problems": check.problems})
                    continue
                payload = extract_json(result["choices"][0]["message"]["content"]) or {}
                verified = [
                    quote for quote in payload.get("quotes", [])
                    if payload_episodes.get(str(quote.get("episode_id", "")), "")
                    and str(quote.get("quote", "")) in payload_episodes.get(
                        str(quote.get("episode_id", "")), "")
                ]
                if not verified:
                    log.append({"event": "fact_dropped", "text": fact["text"][:60],
                                "reason": "找不到可逐字回源的片段"})
                    continue
                body = {
                    "pattern": fact["text"],
                    "confidence": 0.6,
                    "kind": fact.get("kind", "convention"),
                    "supported_by": [experience],
                    "source": "p3b-fact",
                }
                written = self.bridge.remember(
                    "insight",
                    body,
                    episode_text="\n".join(quote["quote"] for quote in verified),
                    quote=verified[0]["quote"],
                    status="draft",
                )
                log.append({
                    "event": "fact_written" if written.get("ok") else "fact_failed",
                    "text": fact["text"][:60],
                    "insight": _insight_id({"result": written}),
                    "result": written,
                })
        finally:
            self.manager.stop()

    def _episodes_for_experience(self, experience: str) -> list[str]:
        with self.bridge.snapshot() as conn:
            return self.bridge.episodes_for(conn, experience)

    def write_insight(
        self, log: RunLog, item: dict[str, Any], verified: list[dict[str, Any]]
    ) -> None:
        """Persist an emergence as a draft insight carrying literal evidence.

        Only verified quotes reach the store: the text was found verbatim in an
        episode the model was actually shown, and `engram remember` re-checks
        the substring before writing. Nodes stay `draft` - promotion belongs to
        the reviewed sleep jobs, not to a model.
        """
        episode_text = "\n".join(quote["quote"] for quote in verified)
        body = {
            "pattern": item["pattern"],
            "confidence": float(item.get("confidence", 0.0)),
            "reasoning": item.get("reasoning", ""),
            "counter_hint": item.get("counter_hint", ""),
            "supported_by": item.get("supported_by", []),
            "related_nodes": item.get("related_nodes", []),
        }
        result = self.bridge.remember(
            "insight",
            body,
            episode_text=episode_text,
            quote=verified[0]["quote"],
            status="draft",
        )
        log.append(
            {
                "event": "insight_written" if result.get("ok") else "insight_failed",
                "pattern": item["pattern"],
                "insight": _insight_id({"result": result}),
                "result": result,
            }
        )

    # -- cooldown --------------------------------------------------------
    def cooldown(self, log: RunLog) -> dict[str, Any]:
        """Stop the server, let the card recover, and confirm it is healthy.

        This is not a decorative pause. The night shift runs one 6 GB Max-Q
        card for hours; between the small and the big model the chassis needs
        to shed heat, and the run must *check* that it did rather than assume
        a fixed sleep was enough.

        The idle pause is a ceiling, not a fixed cost: as soon as the card is
        genuinely cool and stable the run continues, so a healthy machine does
        not sit idle for an hour doing nothing.
        """
        settings = self.config.get("cooldown", {})
        max_idle = idle_seconds(float(settings.get("idle_minutes", 0)))
        pause_c = int(settings.get("pause_c", 80))
        resume_c = int(settings.get("resume_c", 55))
        max_wait = float(settings.get("max_wait_minutes", 15)) * 60.0

        self.manager.stop()
        log.append({"event": "cooldown_start", "max_idle_minutes": max_idle / 60,
                    "resume_c": resume_c, "pause_c": pause_c})

        started = time.monotonic()
        try:
            thermals = Thermals(
                pause_c=pause_c,
                resume_c=resume_c,
                poll_seconds=float(settings.get("poll_seconds", 15)),
                stable_samples=int(settings.get("stable_samples", 2)),
            )
            outcome = thermals.cool_down(max_wait_seconds=max(max_wait, 1.0))
        except HealthError as exc:
            # No nvidia-smi means we cannot prove the card is cool. Say so and
            # keep going: blocking the whole night on a monitoring gap is worse
            # than a recorded warning.
            log.append({"event": "health_warn", "stage": "cooldown", "reason": str(exc)})
            return {"status": "unverified", "reason": str(exc)}

        # Honour the configured floor as an upper bound: if the caller asked for
        # a long idle window, spread the thermals polling across it instead of
        # finishing early. A zero/absent setting means "go when cool".
        spent = time.monotonic() - started
        if max_idle > 0 and spent < max_idle and outcome["status"] == "ready":
            remaining = max_idle - spent
            log.append({"event": "cooldown_hold", "remaining_s": round(remaining, 1)})
            time.sleep(remaining)

        log.append({"event": "cooldown_done", **outcome,
                    "total_s": round(time.monotonic() - started, 1)})
        if outcome["status"] != "ready":
            log.append({"event": "health_warn", "stage": "cooldown",
                        "reason": outcome.get("reason", "")})
        return outcome

    # -- driver ----------------------------------------------------------
    def run(self, *, run_id: str | None = None, resume: bool = False) -> dict[str, Any]:
        run_id = run_id or f"p3b_{uuid.uuid4().hex[:12]}"
        log = RunLog(Path(__file__).resolve().parent / "runs" / f"{run_id}.jsonl")
        if not resume:
            log.append({"event": "start", "run": run_id,
                        "summarizer_ngl": self.summarizer.ngl,
                        "reflector_ngl": self.reflector.ngl})
        state = log.state()
        if state["done"]:
            return {"run": run_id, "status": "already_done", "insights": state["insights"]}
        started = time.monotonic()
        try:
            # Automatic mode screens the week first; manual mode leaves the
            # pool alone because a human already decided what belongs in it.
            self.tag(log, state)
            self.summarize(log, state)
            if time.monotonic() - started > self.budget["minutes"] * 60:
                log.append({"event": "paused", "reason": "wall clock budget"})
                held = log.state()
                return {"run": run_id, "status": "paused", "log": str(log.path),
                        "insights": held["insights"],
                        "generalizations": held.get("generalizations") or []}
            # The small model is done; give the card a real chance to cool
            # before the 12B load, and verify it actually did.
            self.cooldown(log)
            emergences = self.reflect(log, state)
            self.ground(log, state, emergences)
            # 4B closes the loop: single-session facts become evidence-carrying
            # drafts. Cross-session findings already went through `ground`.
            self.structure_facts(log, state)
        except BudgetExceeded as exc:
            # Out of model calls: stop cleanly and keep everything already
            # written, so `--resume` continues instead of starting over.
            log.append({"event": "paused", "reason": str(exc),
                        "calls": state["calls"]})
            held = log.state()
            return {"run": run_id, "status": "paused", "log": str(log.path),
                    "reason": str(exc), "calls": held["calls"],
                    "insights": held["insights"],
                    "generalizations": held.get("generalizations") or []}
        finally:
            self.manager.stop()
        final = log.state()
        log.append({"event": "done", "summaries": len(state["summaries"])})
        return {"run": run_id, "status": "done", "log": str(log.path),
                "summaries": len(state["summaries"]),
                "calls": final["calls"],
                "insights": final["insights"],
                "generalizations": final.get("generalizations") or []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p3b", description="夜间反思流水线")
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    parser.add_argument("--run", help="resume this run id")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--vram", action="store_true", help="只打印显存占用")
    args = parser.parse_args(argv)
    if args.vram:
        print(vram_used_mib())
        return 0
    config = load_config(Path(args.config))
    pipeline = Pipeline(config)
    try:
        result = pipeline.run(run_id=args.run, resume=args.resume)
    finally:
        pipeline.bridge.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

