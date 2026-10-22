import assert from "node:assert/strict";
import test from "node:test";

import {
  apply,
  isSubagent,
  lastUserTurn,
  normalize,
  queryForRecall,
  runProcess,
} from "../index.js";

function fakeCtx() {
  const handlers = new Map();
  const warnings = [];
  return {
    warnings,
    ctx: {
      on(event, handler) {
        handlers.set(event, handler);
        return () => handlers.delete(event);
      },
      logger: { info() {}, warn(message) { warnings.push(message); } },
    },
    handler(event) {
      const fn = handlers.get(event);
      assert.ok(fn, `no handler registered for ${event}`);
      return fn;
    },
    events: handlers,
  };
}

function userEvent(message, seq) {
  return {
    seq,
    type: "user/message",
    data: {
      source: message.source ?? { kind: "user" },
      content: [{ type: "text", text: message.text }],
    },
  };
}

function sessionWith(messages, { id = "s1", header = {} } = {}) {
  const events = messages.map((message, index) => userEvent(message, index + 1));
  const session = {
    id,
    header,
    snapshotEvents: () => events,
    add(message) {
      events.push(userEvent(message, events.length + 1));
      return session;
    },
  };
  return session;
}

const assembleContexts = (handler, session) =>
  handler({ contexts: [] }, { agent: { session } }, async () => ({ contexts: [] }));

test("injects recall text once per user turn", async () => {
  const fake = fakeCtx();
  const calls = [];
  apply(fake.ctx, {
    enabled: true,
    python: "py",
    repo: "C:/repo",
    home: "C:/home",
    host: "dsh",
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async (cmd, args) => {
      calls.push({ cmd, args });
      return JSON.stringify({ text: "[engram recall]\n卡片 A" });
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([{ text: "配置一下 DSH 插件" }]);

  const first = await assembleContexts(handler, session);
  assert.equal(first.contexts.length, 1);
  assert.equal(first.contexts[0].name, "engram:recall");
  assert.equal(first.contexts[0].interpolate, false);
  assert.match(first.contexts[0].text, /^【Engram 记忆】/);
  assert.match(first.contexts[0].text, /卡片 A/);
  assert.deepEqual(calls[0].args.slice(0, 4), ["-m", "engram", "--json", "recall"]);
  // The query is the last positional, behind a literal `--`: a message that
  // starts with "-" must not be parsed as a flag.
  assert.equal(calls[0].args.at(-2), "--");
  assert.equal(calls[0].args.at(-1), "配置一下 DSH 插件");
  // The audit row must distinguish an automatic injection from a human typing
  // the same command, so the hook tags its own call.
  const sourceAt = calls[0].args.indexOf("--source");
  assert.notEqual(sourceAt, -1, "hook must pass --source");
  assert.equal(calls[0].args[sourceAt + 1], "hook");

  await assembleContexts(handler, session);
  assert.equal(calls.length, 1, "same user seq must reuse the cached recall");
});

test("ignores runtime-context snapshots and relays", async () => {
  const fake = fakeCtx();
  let called = false;
  apply(fake.ctx, {
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async () => {
      called = true;
      return "{}";
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([
    { text: "runtime context", source: { kind: "runtime-context" } },
    { text: "relayed", source: { kind: "user", form: "relay" } },
  ]);
  const result = await assembleContexts(handler, session);
  assert.equal(result.contexts.length, 0);
  assert.equal(called, false);
});

test("no hits or failures inject nothing and never throw", async () => {
  for (const exec of [async () => "", async () => null, async () => { throw new Error("boom"); }]) {
    const fake = fakeCtx();
    apply(fake.ctx, { recall: { enabled: true }, capture: { enabled: false }, exec });
    const handler = fake.handler("system-prompt/assemble");
    const result = await assembleContexts(handler, sessionWith([{ text: "hi there" }]));
    assert.equal(result.contexts.length, 0);
  }
});

test("subagent sessions do not get recall by default", async () => {
  // Real subagent markers are origin/delegationDepth — never parentSession,
  // which is fork lineage.
  for (const header of [
    { origin: "subagent", delegationDepth: 1, parentSession: "parent-1" },
    { delegationDepth: 2 },
  ]) {
    const fake = fakeCtx();
    let called = false;
    apply(fake.ctx, {
      recall: { enabled: true },
      capture: { enabled: false },
      exec: async () => {
        called = true;
        return JSON.stringify({ text: "x" });
      },
    });
    const handler = fake.handler("system-prompt/assemble");
    const session = sessionWith([{ text: "child task" }], { header });
    const result = await assembleContexts(handler, session);
    assert.equal(result.contexts.length, 0, JSON.stringify(header));
    assert.equal(called, false, JSON.stringify(header));
  }
});

test("fork lineage still gets recall: parentSession alone is not a subagent", async () => {
  const fake = fakeCtx();
  const calls = [];
  apply(fake.ctx, {
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async (cmd, args) => {
      calls.push(args);
      return JSON.stringify({ text: "卡片 F" });
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([{ text: "继续那个任务" }], {
    header: { parentSession: "p", isSeeded: true },
  });

  assert.equal(isSubagent(session), false);
  const result = await assembleContexts(handler, session);
  assert.equal(calls.length, 1, "a fork main session must still query recall");
  assert.equal(result.contexts.length, 1);
  assert.match(result.contexts[0].text, /卡片 F/);
});

test("recall.subagents opts real subagents back in", async () => {
  const fake = fakeCtx();
  apply(fake.ctx, {
    recall: { enabled: true, subagents: true },
    capture: { enabled: false },
    exec: async () => JSON.stringify({ text: "卡片 S" }),
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([{ text: "child task" }], {
    header: { origin: "subagent", delegationDepth: 1 },
  });
  const result = await assembleContexts(handler, session);
  assert.equal(result.contexts.length, 1);
});

test("capture serializes per session and queues the overlapping turn", async () => {
  const fake = fakeCtx();
  const calls = [];
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  apply(fake.ctx, {
    recall: { enabled: false },
    capture: { enabled: true },
    exec: async (cmd, args) => {
      calls.push(args);
      await gate;
      return "";
    },
  });
  const handler = fake.handler("session/event");
  const session = { id: "sess-9", header: {} };
  handler(session, { type: "turn/end", data: { turn: 1 } });
  handler(session, { type: "turn/end", data: { turn: 1 } });
  handler(session, { type: "turn/start", data: { turn: 2 } });
  assert.equal(calls.length, 1, "captures for one session run one at a time");
  assert.deepEqual(calls[0].slice(0, 6), ["-m", "engram", "capture", "--session", "sess-9", "--host"]);
  release();
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(calls.length, 2, "the overlapping capture is queued, not dropped");
  handler(session, { type: "turn/end", data: { turn: 2 } });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(calls.length, 3);
});

test("a burst of captures queues one pending run instead of dropping it", async () => {
  const fake = fakeCtx();
  const calls = [];
  const releases = [];
  apply(fake.ctx, {
    recall: { enabled: false },
    capture: { enabled: true },
    exec: async (cmd, args) => {
      calls.push(args);
      await new Promise((resolve) => releases.push(resolve));
      return "";
    },
  });
  const handler = fake.handler("session/event");
  const session = { id: "sess-q", header: {} };
  handler(session, { type: "turn/end", data: { turn: 1 } });
  handler(session, { type: "turn/end", data: { turn: 2 } });
  handler(session, { type: "turn/end", data: { turn: 3 } });
  assert.equal(calls.length, 1, "only one capture runs at a time");
  assert.equal(releases.length, 1, "the queued capture waits for the running one");
  releases[0]();
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(calls.length, 2, "the second capture lands instead of being dropped");
  releases[1]();
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(calls.length, 2, "pending is capped at one: the queue cannot grow");
});

test("capture skips subagents yet still captures fork main sessions", async () => {
  const fake = fakeCtx();
  const ids = [];
  apply(fake.ctx, {
    recall: { enabled: false },
    capture: { enabled: true },
    // New contract: an object result must be accepted too.
    exec: async (cmd, args) => {
      ids.push(args[4]);
      return { ok: true, stdout: "", stderr: "", code: 0 };
    },
  });
  const handler = fake.handler("session/event");
  handler({ id: "child", header: { origin: "subagent", delegationDepth: 1 } }, { type: "turn/end" });
  handler({ id: "deep", header: { delegationDepth: 2 } }, { type: "turn/end" });
  handler({ id: "fork", header: { parentSession: "p", isSeeded: true } }, { type: "turn/end" });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.deepEqual(ids, ["fork"]);

  const off = fakeCtx();
  apply(off.ctx, { recall: { enabled: false }, capture: { enabled: false } });
  assert.equal(off.events.has("session/event"), false);
});

test("ENGRAM_DISABLED registers nothing", () => {
  process.env.ENGRAM_DISABLED = "1";
  try {
    const fake = fakeCtx();
    apply(fake.ctx, { recall: { enabled: true }, capture: { enabled: true } });
    assert.equal(fake.events.size, 0);
  } finally {
    delete process.env.ENGRAM_DISABLED;
  }
});

test("normalize keeps defaults and accepts overrides", () => {
  const defaults = normalize({});
  assert.equal(defaults.host, "dsh");
  assert.equal(defaults.recall.limit, 6);
  assert.equal(defaults.capture.enabled, false);
  const custom = normalize({ host: "x", recall: { limit: 3, budget: 400 }, capture: { enabled: true } });
  assert.equal(custom.host, "x");
  assert.equal(custom.recall.limit, 3);
  assert.equal(custom.capture.enabled, true);
});

test("lastUserTurn picks the newest user message", () => {
  const session = sessionWith([
    { text: "第一个问题" },
    { text: "snapshot", source: { kind: "runtime-context" } },
    { text: "第二个问题" },
  ]);
  assert.deepEqual(lastUserTurn(session), { seq: 3, text: "第二个问题" });
});

test("queryForRecall drops a leading slash command, collapses whitespace, caps length", () => {
  assert.equal(queryForRecall("/writing-plans 审计一下"), "审计一下");
  assert.equal(queryForRecall("  /engram:recall  多   空白\n换行  "), "多 空白 换行");
  assert.equal(queryForRecall("普通问题\n第二行"), "普通问题 第二行");
  assert.equal(queryForRecall("x".repeat(900)).length, 400);
  assert.equal(queryForRecall("/edit_image"), "");
});

test("recall queries the cleaned message, not the whole message", async () => {
  const fake = fakeCtx();
  const calls = [];
  apply(fake.ctx, {
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async (cmd, args) => {
      calls.push(args);
      return JSON.stringify({ text: "卡片 Q" });
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([{ text: "/writing-plans 审计一下" }]);
  const result = await assembleContexts(handler, session);
  assert.equal(calls[0].at(-1), "审计一下");
  assert.equal(result.contexts.length, 1);

  const empty = sessionWith([{ text: "/edit_image" }], { id: "s2" });
  const second = await assembleContexts(handler, empty);
  assert.equal(second.contexts.length, 0);
  assert.equal(calls.length, 1, "a bare command has no query to spend a recall on");
});

test("a failed recall warns once per session and quotes the stderr tail", async () => {
  const fake = fakeCtx();
  const calls = [];
  apply(fake.ctx, {
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async (cmd, args) => {
      calls.push(args);
      return { ok: false, stdout: "", stderr: "persona 锚块估算 900 token，已超过预算 800", code: 1 };
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const session = sessionWith([{ text: "第一个问题" }]);

  const first = await assembleContexts(handler, session);
  assert.equal(first.contexts.length, 0);
  session.add({ text: "第二个问题" });
  const second = await assembleContexts(handler, session);
  assert.equal(second.contexts.length, 0);

  assert.equal(calls.length, 2, "a new user turn queries recall again");
  assert.equal(fake.warnings.length, 1, "but the same session only warns once");
  assert.match(fake.warnings[0], /锚块/);
  assert.equal(fake.warnings[0].includes("persona 锚块估算 900 token，已超过预算 800"), true);
  assert.ok(fake.warnings[0].length < 300, "the quoted stderr is capped, not dumped whole");
});

test("a recall query starting with a dash survives argv parsing", async () => {
  const fake = fakeCtx();
  const calls = [];
  apply(fake.ctx, {
    recall: { enabled: true },
    capture: { enabled: false },
    exec: async (cmd, args) => {
      calls.push(args);
      return JSON.stringify({ text: "卡片 D" });
    },
  });
  const handler = fake.handler("system-prompt/assemble");
  const result = await assembleContexts(handler, sessionWith([{ text: "--file 是什么" }]));
  // The literal `--` is what lets argparse read a leading-dash query as the
  // positional instead of an unknown option.
  assert.deepEqual(calls[0].slice(-2), ["--", "--file 是什么"]);
  assert.equal(result.contexts.length, 1);
});

test("runProcess reports failures as data instead of throwing", async () => {
  const failed = await runProcess(
    process.execPath,
    ["-e", "process.stderr.write('boom'); process.exit(3)"],
    { timeoutMs: 20000 },
  );
  assert.equal(failed.ok, false);
  assert.equal(failed.code, 3);
  assert.match(failed.stderr, /boom/);
  assert.equal(failed.stdout, "");

  const ok = await runProcess(process.execPath, ["-e", "process.stdout.write('hi')"], {
    timeoutMs: 20000,
  });
  assert.equal(ok.ok, true);
  assert.equal(ok.code, 0);
  assert.equal(ok.stdout, "hi");

  const timedOut = await runProcess(process.execPath, ["-e", "setTimeout(() => {}, 10000)"], {
    timeoutMs: 250,
  });
  assert.equal(timedOut.ok, false);
  assert.equal(timedOut.code, null);
  assert.ok(timedOut.stderr.length > 0, "a silent timeout still reports something");
});
