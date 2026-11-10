/**
 * Engram hook for DeepSeek Harness.
 *
 * Two jobs, both fail-soft:
 *   - recall: before every model step, look at the last *real* user message and
 *     inject matching memory cards as a runtime-context contribution;
 *   - capture: when a turn ends, hand the session id to `engram capture` (it is
 *     idempotent, so repeated captures of one session are harmless).
 *
 * It never throws into the harness: a broken memory system must not break a
 * conversation. Kill switch: ENGRAM_DISABLED=1.
 */

import { spawn } from "node:child_process";

export const name = "engram-hook";
export const inject = [];

const HEADER = "【Engram 记忆】";
const MAX_CACHE = 64;
/** Child stderr is truncated to its tail: that is all a warning needs. */
const STDERR_LIMIT = 4096;
/** How much of stderr (and of a malformed stdout) a warning quotes. */
const WARN_TAIL = 200;
const QUERY_LIMIT = 400;
/** How long a killed child gets to exit on its own before SIGKILL. */
const KILL_GRACE_MS = 150;
/** A slash command at the very start of a message is a DSH command, not prose. */
const SLASH_COMMAND = /^\s*\/[A-Za-z0-9:_-]+\s*/;

export function normalize(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const recall = source.recall && typeof source.recall === "object" ? source.recall : {};
  const capture = source.capture && typeof source.capture === "object" ? source.capture : {};
  return {
    enabled: source.enabled !== false,
    python: typeof source.python === "string" && source.python ? source.python : "python",
    repo: typeof source.repo === "string" && source.repo ? source.repo : process.cwd(),
    home: typeof source.home === "string" && source.home ? source.home : null,
    host: typeof source.host === "string" && source.host ? source.host : "dsh",
    recall: {
      enabled: recall.enabled !== false,
      limit: Number.isFinite(recall.limit) ? recall.limit : 6,
      budget: Number.isFinite(recall.budget) ? recall.budget : 800,
      timeoutMs: Number.isFinite(recall.timeoutMs) ? recall.timeoutMs : 1500,
      subagents: recall.subagents === true,
      // Prefix-cache knob. The recall block is pushed into the system prompt, so
      // re-querying it on every turn rewrites the cached prefix from that point
      // on and defeats upstream prompt caching. With refreshEvery > 1 a session
      // keeps ONE block for that many user turns; 1 = old per-turn behaviour.
      refreshEvery:
        Number.isFinite(recall.refreshEvery) && recall.refreshEvery >= 1
          ? Math.floor(recall.refreshEvery)
          : 1,
    },
    capture: {
      enabled: capture.enabled === true,
      timeoutMs: Number.isFinite(capture.timeoutMs) ? capture.timeoutMs : 20000,
    },
  };
}

function childEnv(cfg) {
  const env = { ...process.env };
  if (cfg.home) env.ENGRAM_HOME = cfg.home;
  env.PYTHONPATH = cfg.repo;
  env.PYTHONIOENCODING = "utf-8";
  return env;
}

function tail(text, limit) {
  const value = typeof text === "string" ? text : "";
  return value.length <= limit ? value : value.slice(value.length - limit);
}

/**
 * A *real* subagent, per the DSH session header: `origin === "subagent"` or a
 * positive `delegationDepth`.
 *
 * `parentSession` alone is fork lineage — seeded/fork main sessions carry it
 * too — so it must never be read as "this is throwaway work". Doing so skipped
 * recall and capture for every forked main conversation.
 */
export function isSubagent(session) {
  const header = session?.header ?? {};
  return (
    header.origin === "subagent" ||
    (typeof header.delegationDepth === "number" && header.delegationDepth > 0)
  );
}

/**
 * The recall query: drop a leading slash command, collapse whitespace, cap the
 * length. Without this the whole message (command included) went to `engram
 * recall`, which mostly produced 0 cards.
 */
export function queryForRecall(text) {
  const raw = typeof text === "string" ? text : "";
  return raw
    .replace(SLASH_COMMAND, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, QUERY_LIMIT);
}

/**
 * Run a child and resolve `{ ok, stdout, stderr, code }` — never reject.
 *
 * ok is false for a non-zero exit, a timeout, or a spawn error; `code` stays
 * null in the last two cases and a silent timeout is reported as stderr
 * "timeout" so callers have something to log.
 */
export function runProcess(cmd, args, { cwd, env, timeoutMs } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    const fail = (code, stderr) => finish({ ok: false, stdout: "", stderr, code });
    let child;
    try {
      child = spawn(cmd, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
    } catch (error) {
      fail(null, String(error?.message ?? error));
      return;
    }
    let stdout = "";
    let stderr = "";
    let timedOut = false;
    let signalTimer = null;
    const clearTimers = () => {
      clearTimeout(timer);
      clearTimeout(signalTimer);
    };
    const timer = setTimeout(
      () => {
        timedOut = true;
        // Ask the child to stop first, then escalate. Resolve only after "close"
        // so the last stderr bytes are drained and no orphan is left behind; a
        // final backstop covers a child that ignores both signals.
        try {
          child.kill();
        } catch {
          /* already gone */
        }
        signalTimer = setTimeout(() => {
          try {
            child.kill("SIGKILL");
          } catch {
            /* already gone */
          }
          signalTimer = setTimeout(() => fail(null, stderr || "timeout"), 2000);
        }, KILL_GRACE_MS);
      },
      Number.isFinite(timeoutMs) ? Math.max(250, timeoutMs) : 30000,
    );
    child.stdout?.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
    });
    child.stderr?.on("data", (chunk) => {
      stderr = (stderr + chunk.toString("utf8")).slice(-STDERR_LIMIT);
    });
    child.on("error", (error) => {
      clearTimers();
      fail(null, stderr || String(error?.message ?? error));
    });
    child.on("close", (code) => {
      clearTimers();
      if (timedOut) {
        fail(null, stderr || "timeout");
        return;
      }
      if (code === 0) {
        finish({ ok: true, stdout, stderr, code: 0 });
        return;
      }
      fail(typeof code === "number" ? code : null, stderr);
    });
  });
}

/** The newest user-typed message: never a runtime-context snapshot or a relay. */
export function lastUserTurn(session) {
  if (!session || typeof session.snapshotEvents !== "function") return null;
  let events;
  try {
    events = session.snapshotEvents();
  } catch {
    return null;
  }
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (!event || event.type !== "user/message") continue;
    const source = event.data?.source;
    if (source?.kind !== "user") continue;
    if (source?.form === "relay") continue; // forwarded text is not this user's words
    const text = (event.data.content || [])
      .filter((block) => block?.type === "text")
      .map((block) => block.text)
      .join("\n")
      .trim();
    if (text) return { seq: event.seq, text };
  }
  return null;
}

function recallArgs(cfg, query) {
  const args = [
    "-m",
    "engram",
    "--json",
    "recall",
    "--limit",
    String(cfg.recall.limit),
    "--budget",
    String(cfg.recall.budget),
    "--host",
    cfg.host,
    // The audit row must tell an automatic injection apart from a human
    // typing the same command; both share this argv otherwise.
    "--source",
    "hook",
    // `--` ends the options: a query starting with "-" (or "--", or a quote)
    // must reach `recall` as the positional, not as an unknown flag.
    "--",
    query,
  ];
  return args;
}

/**
 * Accept either the new `{ ok, stdout, stderr, code }` contract or the old
 * "stdout string or null/falsy" one, so injected `config.exec` keeps working.
 */
function asRunResult(value) {
  if (typeof value === "string") return { ok: true, stdout: value, stderr: "", code: 0 };
  if (value && typeof value === "object") {
    const ok = value.ok !== false;
    let code = 0;
    if (typeof value.code === "number") code = value.code;
    else if (value.code === null || !ok) code = null;
    return {
      ok,
      stdout: typeof value.stdout === "string" ? value.stdout : "",
      stderr: typeof value.stderr === "string" ? value.stderr : "",
      code,
    };
  }
  return { ok: true, stdout: "", stderr: "", code: 0 };
}

async function fetchRecall(cfg, run, query, warn) {
  if (!query) return null;
  let raw;
  try {
    raw = await run(cfg.python, recallArgs(cfg, query), {
      cwd: cfg.repo,
      env: childEnv(cfg),
      timeoutMs: cfg.recall.timeoutMs,
    });
  } catch (error) {
    warn?.(`recall failed: ${tail(String(error?.message ?? error), WARN_TAIL)}`);
    return null;
  }
  const result = asRunResult(raw);
  if (!result.ok) {
    warn?.(`recall failed (exit ${result.code}): ${tail(result.stderr || "no stderr", WARN_TAIL)}`);
    return null;
  }
  const output = result.stdout;
  if (!output.trim()) return null;
  try {
    const payload = JSON.parse(output);
    const text = typeof payload?.text === "string" ? payload.text.trim() : "";
    return text || null;
  } catch {
    warn?.(`recall output was not JSON: ${tail(output.trim(), WARN_TAIL)}`);
    return null;
  }
}

export function apply(ctx, config = {}) {
  const cfg = normalize(config);
  if (process.env.ENGRAM_DISABLED === "1") {
    ctx.logger?.info?.("engram-hook: disabled by ENGRAM_DISABLED");
    return;
  }
  if (!cfg.enabled) return;
  const run = typeof config.exec === "function" ? config.exec : runProcess;
  const cache = new Map();
  // Per-session turn cursor for the prefix-cache knob: `turns` counts distinct
  // user turns the current block has survived, `bucket` names its cache slot.
  const cursor = new Map();
  let bucketSeq = 0;
  // Warn at most once per session: a broken persona budget must not spam every
  // step of a long turn. Bounded like the recall cache.
  const warned = new Set();
  const warnOnceFor = (session) => {
    const id = String(session?.id ?? "");
    return (message) => {
      if (warned.has(id)) return;
      warned.add(id);
      if (warned.size > MAX_CACHE) warned.delete(warned.keys().next().value);
      ctx.logger?.warn?.(`engram-hook: ${message}`);
    };
  };

  if (cfg.recall.enabled) {
    ctx.on("system-prompt/assemble", async (_assembly, context, next) => {
      const assembly = await next();
      try {
        const session = context?.agent?.session;
        if (!session) return assembly;
        if (isSubagent(session) && !cfg.recall.subagents) return assembly;
        const turn = lastUserTurn(session);
        if (!turn) return assembly;
        // Reuse the previous block for `refreshEvery` turns. Multiple model
        // steps of the SAME turn always share a slot (same seq), which is what
        // keeps the system prefix byte-identical while a turn runs.
        const every = cfg.recall.refreshEvery;
        const sid = String(session.id ?? "");
        let slot = cursor.get(sid);
        if (!slot || (slot.seq !== turn.seq && slot.turns >= every)) {
          slot = { seq: turn.seq, turns: 1, bucket: bucketSeq++ };
          cursor.set(sid, slot);
          if (cursor.size > MAX_CACHE) cursor.delete(cursor.keys().next().value);
        } else if (slot.seq !== turn.seq) {
          slot.seq = turn.seq;
          slot.turns += 1;
        }
        const key = `${sid}:${slot.bucket}`;
        let text = cache.get(key);
        if (text === undefined) {
          text = await fetchRecall(cfg, run, queryForRecall(turn.text), warnOnceFor(session));
          cache.set(key, text);
          if (cache.size > MAX_CACHE) cache.delete(cache.keys().next().value);
        }
        if (!text) return assembly;
        assembly.contexts.push({
          name: "engram:recall",
          text: `${HEADER}\n${text}`,
          interpolate: false,
        });
      } catch (error) {
        ctx.logger?.warn?.(`engram-hook: recall failed: ${String(error)}`);
      }
      return assembly;
    });
  }

  if (cfg.capture.enabled) {
    // One capture per session at a time. A turn that ends while a capture is
    // still running is queued instead of dropped; only the newest is kept, so a
    // burst of turns cannot grow the queue without bound.
    const capturing = new Set();
    const queued = new Set();
    const startCapture = (sessionId) => {
      capturing.add(sessionId);
      let job;
      try {
        job = Promise.resolve(
          run(
            cfg.python,
            ["-m", "engram", "capture", "--session", String(sessionId), "--host", cfg.host],
            { cwd: cfg.repo, env: childEnv(cfg), timeoutMs: cfg.capture.timeoutMs },
          ),
        );
      } catch (error) {
        ctx.logger?.warn?.(`engram-hook: capture failed: ${String(error)}`);
        job = Promise.resolve(null);
      }
      job
        .then(() => null) // capture output is deliberately ignored
        .catch(() => null)
        .finally(() => {
          capturing.delete(sessionId);
          if (queued.delete(sessionId)) startCapture(sessionId);
        });
    };
    ctx.on("session/event", (session, event) => {
      try {
        if (!event || event.type !== "turn/end") return;
        if (!session?.id) return;
        if (isSubagent(session)) return; // subagents are work, not memory
        if (capturing.has(session.id)) {
          queued.add(session.id); // latest wins; re-runs once the current one ends
          return;
        }
        startCapture(session.id);
      } catch (error) {
        ctx.logger?.warn?.(`engram-hook: capture failed: ${String(error)}`);
      }
    });
  }
}
