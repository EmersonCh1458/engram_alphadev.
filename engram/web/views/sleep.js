// Sleep: runs, the morning report, the tagging pool, and the proposal queue.
// Decisions go through the same module the CLI uses, including the re-review
// that runs before an approval lands.
//
// The proposal tab is the workbench: night report on top, a fixed-width
// proposal list on the left, the detail on the right, and one action bar that
// spans both columns in normal flow (never a fixed overlay — a fixed bar would
// sit on top of the focused control and steal clicks).

import { api } from "../js/api.js";
import {
  clear, copyText, disableAll, el, emptyState, errorPanel,
  isReadOnly, jsonView, makeSequencer, proposalPill, relTime, runOnce, shortId,
  statusBadge, subjectTitle,
  table, toast,
} from "../js/ui.js";

const TABS = [
  ["runs", "运行"],
  ["dream", "晨报"],
  ["pool", "池"],
  ["proposals", "提案"],
];

const PANEL_ID = "sleep-panel";

// Risk vocabulary (§6: 证据哈希变更 / 复核未过 / 低置信 / 无证据).
const RISK_CHOICES = [
  ["", "全部风险"],
  ["hash", "证据哈希变更"],
  ["review", "复核未过"],
  ["low", "低置信"],
  ["none", "无证据"],
];
const RISK_LABEL = {
  hash: "证据哈希变更",
  review: "复核未过",
  low: "低置信",
  none: "无证据",
};

// A decision POST is not idempotent. Track in-flight ids (not one global
// boolean): a batch and a single decision no longer lock each other out, and a
// repeated click cannot post the same proposal twice.
const decidingIds = new Set();

export async function render(root, ctx) {
  clear(root);
  const tab = TABS.some(([key]) => key === ctx.id) ? ctx.id : "runs";
  const selected = ctx.rest[0] || "";

  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "睡眠与提案"),
      el("div", { class: "sub" }, "规则类作业跑在快照上；模型类作业需要显卡，控制台不启动它们。"))));

  const tabs = el("div", { class: "tabs", attrs: { role: "tablist", "aria-label": "睡眠视图" } });
  for (const [key, label] of TABS) {
    tabs.appendChild(el("button", {
      attrs: {
        role: "tab",
        id: `sleep-tab-${key}`,
        "aria-selected": key === tab ? "true" : "false",
        "aria-controls": PANEL_ID,
        tabindex: key === tab ? "0" : "-1",
      },
      on: { click: () => ctx.navigate(`#/sleep/${key}`) },
    }, label));
  }
  // Tabs are one tab stop: arrows move between them, Home/End jump the ends.
  tabs.addEventListener("keydown", (event) => {
    const keys = TABS.map(([key]) => key);
    const index = keys.indexOf(tab);
    let next = -1;
    if (event.key === "ArrowRight") next = (index + 1) % keys.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + keys.length) % keys.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = keys.length - 1;
    if (next < 0) return;
    event.preventDefault();
    ctx.navigate(`#/sleep/${keys[next]}`);
  });
  root.appendChild(tabs);

  const body = el("div", { attrs: { id: PANEL_ID, role: "tabpanel", "aria-labelledby": `sleep-tab-${tab}`, tabindex: "0" } });
  root.appendChild(body);

  let teardown = () => {};
  if (tab === "runs") await renderRuns(body, ctx, selected);
  else if (tab === "dream") await renderDream(body, ctx);
  else if (tab === "pool") await renderPool(body, ctx);
  else teardown = await renderProposals(body, ctx, selected);
  return teardown;
}

// -- runs -------------------------------------------------------------------

async function renderRuns(root, ctx, selected) {
  const data = await api.get("/api/sleep", { limit: 50 });
  const items = data.items || [];
  // The split is only a split when there is something on the right. Building
  // the grid unconditionally used to hand 40% of the width to a column that
  // `.detail-pane:empty` then hid — the element disappeared, the track did not,
  // so the run table stopped at 445px with the rest of the page blank.
  const left = el("div", { class: "pane" });
  left.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "运行记录"), el("span", { class: "count" }, `${items.length} 次`))));
  if (!items.length) {
    left.appendChild(emptyState({
      title: "还没跑过睡眠整理",
      hint: "规则类作业（衰减 / 去重 / 矛盾 / 感知）不需要显卡；--no-emergence 会跳过模型阶段。",
      command: "python -m engram sleep run --budget 40 --no-emergence",
    }));
  } else {
    left.appendChild(table({
      label: "睡眠运行",
      columns: [
        { key: "id", label: "运行", render: (row) => el("span", { class: "mono" }, shortId(row.id)) },
        { key: "status", label: "状态", render: (row) => statusBadge(row.status) },
        { key: "budget", label: "预算", align: "right" },
        { key: "started_at", label: "开始", render: (row) => el("span", { class: "nowrap dim" }, relTime(row.started_at)) },
      ],
      rows: items,
      rowKey: (row) => row.id,
      selectedKey: selected,
      onRowClick: (row) => ctx.navigate(`#/sleep/runs/${row.id}`),
    }));
  }
  if (!selected) {
    root.appendChild(left);
    return;
  }
  const split = el("div", { class: "split" });
  const right = el("div", { class: "pane detail-pane" });
  split.appendChild(left);
  split.appendChild(right);
  root.appendChild(split);
  await renderRunDetail(right, selected);
}

async function renderRunDetail(pane, runId) {
  clear(pane);
  pane.appendChild(el("div", { class: "dim" }, "载入中…"));
  try {
    const run = await api.get(`/api/sleep/${runId}`);
    clear(pane);
    pane.appendChild(el("div", { class: "detail-head" },
      el("div", { class: "grow" },
        el("h2", {}, `运行 ${shortId(run.id)}`),
        el("div", { class: "ids" }, statusBadge(run.status), el("span", { class: "mono dim" }, run.id)))));
    pane.appendChild(el("dl", { class: "kv" },
      el("dt", {}, "开始"), el("dd", {}, relTime(run.started_at)),
      el("dt", {}, "结束"), el("dd", {}, relTime(run.finished_at)),
      el("dt", {}, "预算"), el("dd", {}, String(run.budget ?? "—"))));
    pane.appendChild(el("div", { class: "section" },
      el("header", {}, el("h2", {}, "作业"), el("span", { class: "count" }, `${(run.jobs || []).length}`)),
      table({
        label: "睡眠作业",
        columns: [
          { key: "name", label: "作业", render: (row) => el("span", { class: "mono" }, row.name) },
          { key: "status", label: "结果", render: (row) => statusBadge(row.status) },
          { key: "scanned", label: "扫描", align: "right" },
          { key: "changed", label: "改动", align: "right" },
          { key: "proposals", label: "提案", align: "right" },
          { key: "reason", label: "说明", render: (row) => el("span", { class: "dim" }, row.reason || "") },
        ],
        rows: run.jobs || [],
        rowKey: (row, index) => `${row.name}-${index}`,
      })));
    pane.appendChild(el("div", { class: "section" },
      el("header", {}, el("h2", {}, "游标")),
      jsonView(run.cursor)));
  } catch (error) {
    clear(pane);
    pane.appendChild(errorPanel(error, () => renderRunDetail(pane, runId)));
  }
}

// -- night report band ------------------------------------------------------

// "0 edges written" is the honest static fact: a decision records a verdict,
// it never writes a semantic edge (§7). The count is fixed, so it is stated in
// words instead of formatted as a number that could drift.
const EDGES_NOTE = "0 edges written · 裁决只记录决定，不写语义边";

function proposalLabel(proposal) {
  const draft = proposal.is_draft ? "[DRAFT] " : "";
  return `${draft}${proposal.kind} · ${subjectTitle(proposal.subject, proposal.id)}`;
}

function nightBand(report, { rendered, compact } = {}) {
  const run = report.run || null;
  const queue = report.queue || [];
  const review = report.pending_review || [];
  const rejected = report.rejected || [];
  const jobs = (run && run.jobs) || [];
  const touched = jobs.filter((job) => job.status === "applied" || job.status === "proposal");

  const connected = el("ul", { class: "night-list" },
    ...(touched.length
      ? touched.slice(0, 6).map((job) => el("li", {},
        el("span", { class: "mono" }, job.name),
        ` · 扫描 ${job.scanned ?? 0}，改动 ${job.changed ?? 0}，提案 ${job.proposals ?? 0}`))
      : [el("li", { class: "dim" }, "这次没有作业改动。")]));

  const noticed = el("ul", { class: "night-list" },
    ...(queue.length
      ? queue.slice(0, 6).map((proposal) => el("li", {}, proposalLabel(proposal)))
      : [el("li", { class: "dim" }, "没有待裁决提案。")]),
    queue.length > 6 ? el("li", { class: "dim" }, `… 另有 ${queue.length - 6} 条`) : null);

  const unresolved = el("ul", { class: "night-list" },
    el("li", {}, `复核未过 ${rejected.length} 条 · 等待复核 ${review.length} 条`),
    ...rejected.slice(0, 3).map((proposal) => el("li", { class: "dim" }, proposalLabel(proposal))),
    ...(rejected.length ? [] : [el("li", { class: "dim" }, "没有未解决的提案。")]));

  const scanned = jobs.reduce((n, job) => n + (job.scanned || 0), 0);
  const changed = jobs.reduce((n, job) => n + (job.changed || 0), 0);
  const proposed = jobs.reduce((n, job) => n + (job.proposals || 0), 0);

  // 提案 tab shows the strip, not the band: the full three-column report lives
  // on 晨报, and at the canonical 1360x860 window the band pushed the decision
  // bar ~400px below the fold, so the queue had no visible way to act.
  const head = compact
    ? el("div", { class: "night-band__head" },
      el("div", { class: "night-band__line" },
        el("h2", {}, "Night Report"),
        el("span", { class: "dim" }, run ? `run ${shortId(run.id)} · ${run.status}` : "还没有睡眠运行。"),
        el("span", { class: "dim" }, `扫描 ${scanned} · 改动 ${changed} · 提案 ${proposed}`),
        el("span", { class: "dim" }, `复核未过 ${rejected.length} 条 · 等待复核 ${review.length} 条`)),
      el("div", { class: "night-band__note" }, EDGES_NOTE))
    : el("div", { class: "night-band__head" },
      el("div", {},
        el("h2", {}, "Night Report"),
        el("div", { class: "dim" }, run ? `run ${shortId(run.id)} · ${run.status}` : "还没有睡眠运行。")),
      el("div", { class: "night-band__note" }, EDGES_NOTE));

  const band = el("section", {
    class: compact ? "night-band night-band--compact" : "night-band",
    attrs: { "aria-label": "Night Report" },
  }, head,
  compact ? null : el("div", { class: "night" },
    el("div", { class: "night-col" }, el("h3", {}, "连上了什么"), connected),
    el("div", { class: "night-col" }, el("h3", {}, "注意到了什么"), noticed),
    el("div", { class: "night-col" }, el("h3", {}, "还没解决"), unresolved)));
  if (rendered) band.dataset.rendered = rendered;
  return band;
}

// -- dream ------------------------------------------------------------------

async function renderDream(root, ctx) {
  const data = await api.get("/api/dream");
  const report = data.report || {};
  const pending = report.queue || [];

  const section = el("div", { class: "section" },
    el("header", {},
      el("h2", {}, "晨报"),
      el("span", { class: "count" }, report.run ? shortId(report.run.id) : "没有运行"),
      el("span", { class: "spacer" }),
      el("button", { class: "btn btn--sm", on: { click: () => copyText(data.rendered || "") } }, "复制文本")));
  section.appendChild(nightBand(report));
  root.appendChild(section);

  root.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "待人工裁决"), el("span", { class: "count" }, `${pending.length} 条`),
      el("span", { class: "spacer" }), el("a", { href: "#/sleep/proposals" }, "去裁决 →"))));
  if (!pending.length) {
    root.appendChild(el("div", { class: "dim" }, "没有待裁决提案。"));
    return;
  }
  const rows = el("div", { class: "rows" });
  for (const proposal of pending) {
    const go = () => ctx.navigate(`#/sleep/proposals/${proposal.id}`);
    rows.appendChild(el("div", {
      class: "row-item",
      attrs: { role: "button", tabindex: "0" },
      on: {
        click: go,
        keydown: (event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          go();
        },
      },
    },
      proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
      proposalPill(proposal.kind),
      el("span", { class: "grow" }, subjectTitle(proposal.subject, proposal.id)),
      el("span", { class: "meta mono" }, shortId(proposal.id))));
  }
  root.appendChild(rows);
}

// -- pool -------------------------------------------------------------------

async function renderPool(root, ctx) {
  const [data, experiences] = await Promise.all([
    api.get("/api/pool"),
    api.get("/api/nodes", { type: "experience", limit: 50 }),
  ]);
  const items = data.items || [];
  const expItems = experiences.items || [];
  const readOnly = isReadOnly(ctx.state);

  const form = el("div", { class: "toolbar" });
  const select = el("select", { class: "select", attrs: { "aria-label": "选择经验卡", "data-write": "" } },
    el("option", { value: "" }, "选择一张经验卡…"),
    ...expItems.map((row) => el("option", { value: row.id }, `${row.title || row.id}`)));
  const tag = el("select", { class: "select", attrs: { "aria-label": "标签", "data-write": "" } },
    ...["worth_sleep", "trivial", "duplicate", "sensitive"].map((value) => el("option", { value }, value)));
  const reason = el("input", { class: "input", attrs: { placeholder: "理由（会写进池记录）", "aria-label": "理由", "data-write": "" } });
  const add = el("button", { class: "btn btn--primary", attrs: { "data-write": "" } }, "打标");
  add.addEventListener("click", async () => {
    if (!select.value) { toast("先选一张经验卡", "bad"); return; }
    add.disabled = true;
    try {
      const result = await api.post("/api/pool/tags", {
        version: 1,
        source: "manual",
        items: [{ experience_id: select.value, tag: tag.value, reason: reason.value.trim() }],
      });
      toast(`已打标 ${result.added ?? 1} 条`, "ok");
      clear(root);
      await renderPool(root, ctx);
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      add.disabled = false;
    }
  });
  form.appendChild(select);
  form.appendChild(tag);
  form.appendChild(reason);
  form.appendChild(add);
  disableAll(form, readOnly);
  if (readOnly) form.appendChild(el("span", { class: "pill pill--warn" }, "只读模式"));
  root.appendChild(form);
  root.appendChild(el("p", { class: "dim" },
    "整批校验：一个 experience_id 不存在就整批拒绝，不会写半批。只有 worth_sleep 会进入下一轮摘要。"));

  if (!items.length) {
    root.appendChild(emptyState({
      title: "池是空的",
      hint: "睡眠流水线只处理被打标为 worth_sleep 的经验卡。",
    }));
    return;
  }
  root.appendChild(table({
    label: "睡眠池",
    columns: [
      { key: "experience_id", label: "经验卡", render: (row) => el("span", { class: "mono" }, shortId(row.experience_id)) },
      { key: "tag", label: "标签", render: (row) => el("span", { class: `pill pill--${row.tag === "worth_sleep" ? "ok" : "muted"}` }, row.tag) },
      { key: "state", label: "状态", render: (row) => el("span", { class: "dim" }, row.state) },
      { key: "reason", label: "理由", render: (row) => el("span", { class: "dim" }, row.reason || "—") },
      { key: "updated_at", label: "更新", render: (row) => el("span", { class: "nowrap dim" }, relTime(row.updated_at)) },
      {
        key: "actions", label: "",
        render: (row) => {
          const drop = el("button", {
            class: "btn btn--sm btn--danger",
            disabled: readOnly,
            attrs: { "data-write": "" },
          }, "移出");
          drop.addEventListener("click", (event) => {
            event.stopPropagation();
            void runOnce(drop, async () => {
              try {
                await api.post(`/api/pool/${row.id}/drop`, { reason: "console drop" });
                toast("已移出池", "ok");
                ctx.navigate("#/sleep/pool");
              } catch (error) {
                toast(error.message, "bad");
              }
            });
          });
          return drop;
        },
      },
    ],
    rows: items,
    rowKey: (row) => row.id,
  }));
}

// -- proposals: the workbench ----------------------------------------------

function evidenceOf(payload) {
  if (!payload || typeof payload !== "object") return [];
  if (Array.isArray(payload.evidence)) return payload.evidence;
  if (Array.isArray(payload.sides)) {
    return payload.sides.flatMap((side) => (Array.isArray(side.evidence) ? side.evidence : []));
  }
  if (Array.isArray(payload.node_ids)) return payload.node_ids;
  return [];
}

// Risks are derived from what the reviewer already recorded; nothing here
// invents a verdict. Order matters: the most concrete risk comes first.
function risksOf(proposal) {
  const risks = [];
  const reviewer = proposal.reviewer || {};
  const rules = reviewer.rules || [];
  if (rules.some((rule) => /hash|digest|evidence/i.test(String(rule.rule)) && !rule.passed)) risks.push("hash");
  if (reviewer.verdict === "fail" || rules.some((rule) => !rule.passed)) risks.push("review");
  if (typeof proposal.confidence === "number" && proposal.confidence < 0.5) risks.push("low");
  if (!evidenceOf(proposal.payload).length) risks.push("none");
  return risks;
}

function matchesFilters(proposal, filters) {
  if (filters.kind && proposal.kind !== filters.kind) return false;
  if (filters.draft === "draft" && !proposal.is_draft) return false;
  if (filters.draft === "ready" && proposal.is_draft) return false;
  if (filters.run && String(proposal.run_id || "") !== filters.run) return false;
  if (filters.risk && !risksOf(proposal).includes(filters.risk)) return false;
  return true;
}

function byRisk(a, b) {
  // Default order is risk-descending: the rows a human must look at first are
  // the ones with the most open questions, not the newest timestamps.
  const delta = risksOf(b).length - risksOf(a).length;
  if (delta) return delta;
  return String(b.created_at || "").localeCompare(String(a.created_at || ""));
}

async function renderProposals(root, ctx, selected) {
  const [data, dream] = await Promise.all([
    api.get("/api/proposals"),
    api.get("/api/dream").catch(() => ({ report: {} })),
  ]);
  const items = data.items || [];
  const report = dream.report || {};
  const readOnly = isReadOnly(ctx.state);

  const state = {
    filters: { kind: "", draft: "", risk: "", run: "" },
    selected: new Set(),
    anchor: -1,
    focusId: selected || "",
    pending: null, // { ids, approve } — zero writes until 确认执行
    running: false,
    notice: "",
    errors: new Map(),
    results: new Map(),
  };
  const deciding = () => Boolean(state.pending || state.running);

  const work = el("div", { class: "sleep-work" });
  work.appendChild(nightBand(report, { compact: true }));
  const main = el("div", { class: "sleep-main" });
  const listCol = el("div", { class: "sleep-list" });
  const detailCol = el("div", { class: "sleep-detail" });
  main.appendChild(listCol);
  main.appendChild(detailCol);
  work.appendChild(main);
  const bar = el("div", { class: "sleep-bar", attrs: { role: "region", "aria-label": "裁决操作条", "data-mode": "empty" } });
  work.appendChild(bar);
  root.appendChild(work);

  const kinds = [...new Set(items.map((item) => item.kind).filter(Boolean))].sort();
  const runs = [...new Set(items.map((item) => item.run_id).filter(Boolean))].sort();

  const kindSelect = el("select", { class: "select", attrs: { "aria-label": "按类型筛选" } },
    el("option", { value: "" }, "全部类型"),
    ...kinds.map((kind) => el("option", { value: kind }, kind)));
  const draftSelect = el("select", { class: "select", attrs: { "aria-label": "按草稿状态筛选" } },
    el("option", { value: "" }, "草稿与正式"),
    el("option", { value: "draft" }, "仅 DRAFT"),
    el("option", { value: "ready" }, "排除 DRAFT"));
  const riskSelect = el("select", { class: "select", attrs: { "aria-label": "按风险筛选" } },
    ...RISK_CHOICES.map(([value, label]) => el("option", { value }, label)));
  const runSelect = el("select", { class: "select", attrs: { "aria-label": "按来源 run 筛选" } },
    el("option", { value: "" }, "全部 run"),
    ...runs.map((run) => el("option", { value: run }, shortId(run))));
  const selectAll = el("button", { class: "btn btn--sm" }, "全选筛选集");

  const filters = el("div", { class: "toolbar sleep-filters" },
    kindSelect, draftSelect, riskSelect, runSelect, selectAll,
    el("span", { class: "spacer" }),
    el("span", { class: "dim sleep-filters__hint" }, "默认风险降序"));

  const list = el("div", {
    class: "prop-list",
    attrs: { role: "listbox", "aria-multiselectable": "true", "aria-label": "待裁决提案" },
  });
  const listEmpty = el("div", { class: "empty" }, "没有匹配当前筛选的提案。");
  const listNote = el("div", { class: "spine-foot dim", attrs: { "data-role": "list-note" } });
  listCol.appendChild(el("div", { class: "section" },
    el("header", {},
      el("h2", {}, "提案"),
      el("span", { class: "count", attrs: { "data-role": "filtered-count" } }, `${items.length} 条待裁决`))));
  listCol.appendChild(filters);
  listCol.appendChild(list);
  listCol.appendChild(listNote);
  listCol.appendChild(listEmpty);

  const byId = (id) => items.find((item) => item.id === id) || null;
  const filtered = () => items.filter((proposal) => matchesFilters(proposal, state.filters)).sort(byRisk);

  function setFilter(name, value) {
    if (deciding()) return;
    state.filters[name] = value;
    state.anchor = -1;
    state.selected = new Set();
    state.notice = "";
    paint();
  }
  kindSelect.addEventListener("change", () => setFilter("kind", kindSelect.value));
  draftSelect.addEventListener("change", () => setFilter("draft", draftSelect.value));
  riskSelect.addEventListener("change", () => setFilter("risk", riskSelect.value));
  runSelect.addEventListener("change", () => setFilter("run", runSelect.value));

  // -- selection ------------------------------------------------------------

  function toggleAt(index, checked, range) {
    if (deciding()) return;
    const rows = filtered();
    const proposal = rows[index];
    if (!proposal) return;
    if (range && state.anchor >= 0 && state.anchor !== index) {
      const from = Math.min(state.anchor, index);
      const to = Math.max(state.anchor, index);
      for (const row of rows.slice(from, to + 1)) {
        if (checked) state.selected.add(row.id);
        else state.selected.delete(row.id);
      }
    } else {
      if (checked) state.selected.add(proposal.id);
      else state.selected.delete(proposal.id);
    }
    state.anchor = index;
    state.notice = "";
    paint();
  }

  function selectAllFiltered() {
    if (deciding()) return;
    const rows = filtered();
    for (const proposal of rows) state.selected.add(proposal.id);
    // Selecting across the fetched window is honest about its own limits: the
    // list endpoint caps at 200, so anything beyond that is not selected.
    const total = Number(data.total ?? data.count ?? items.length) || items.length;
    const unloaded = Math.max(0, total - items.length);
    state.notice = unloaded > 0 ? `含未加载的 ${unloaded} 条（本次未选中）` : "";
    paint();
  }
  selectAll.addEventListener("click", selectAllFiltered);

  // -- rows -----------------------------------------------------------------

  // A row is only "待裁决" while its status is accepted; a decided row stays in
  // the list (the endpoint keeps it, with status applied/rejected), so the
  // header counts the pending subset rather than rows.length — otherwise the
  // number would never move and the tick below would have nothing to animate.
  const pendingTotal = () => items.filter((item) => item.status === "accepted").length;
  let countRoll = null;

  function tokenMs(name) {
    const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const ms = Number.parseFloat(raw);
    return Number.isFinite(ms) ? ms : 0;
  }

  // §8 signature moment, half two: the pending counter ticks to its new value
  // instead of jumping. Both durations come from motion.css, which the reduced
  // block zeroes, so reduced-motion lands on the final string immediately.
  function rollCount(from, to) {
    const counter = listCol.querySelector('[data-role="filtered-count"]');
    const settle = () => {
      countRoll = null;
      if (counter) counter.textContent = `${to} 条待裁决`;
    };
    const ms = tokenMs("--dur-count");
    if (!counter || !ms || from === to) { settle(); return; }
    countRoll = { from };
    const started = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - started) / ms);
      const eased = 1 - (1 - t) ** 3; // ease-out: a counter must never overshoot
      if (t < 1) {
        counter.textContent = `${Math.round(from + (to - from) * eased)} 条待裁决`;
        requestAnimationFrame(tick);
      } else {
        settle();
      }
    };
    requestAnimationFrame(tick);
  }

  // §8 signature moment, half one: the decided row leaves to the left. The
  // duration is --dur-slow, which reduced-motion already zeroes, so this
  // collapses to no wait instead of needing a second code path.
  async function playDecisionExit(id) {
    const row = [...list.querySelectorAll(".prop-row")].find((node) => node.dataset.id === id);
    if (!row) return;
    row.classList.add("prop-row--decided");
    const ms = tokenMs("--dur-slow");
    if (!ms) return;
    await new Promise((resolve) => setTimeout(resolve, ms));
  }

  function paintList() {
    clear(list);
    const rows = filtered();
    listNote.textContent = `${rows.length} / ${items.length} 条 · 通过前会重跑机械复核`;
    rows.forEach((proposal, index) => {
      const risks = risksOf(proposal);
      const checked = state.selected.has(proposal.id);
      const focused = proposal.id === state.focusId;
      const open = () => { state.focusId = proposal.id; openDetail(); paintList(); };
      const row = el("div", {
        class: "prop-row",
        attrs: {
          role: "option",
          tabindex: focused ? "0" : "-1",
          "aria-selected": checked ? "true" : "false",
          "data-id": proposal.id,
          "aria-label": `${proposal.kind} ${subjectTitle(proposal.subject, proposal.id)}`,
        },
        on: {
          click: open,
          keydown: (event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              open();
            } else if (event.key === " ") {
              event.preventDefault();
              toggleAt(index, !checked, event.shiftKey);
            }
          },
        },
      });
      const checkbox = el("input", {
        class: "prop-check",
        attrs: { type: "checkbox", tabindex: "-1", "aria-label": `选择 ${subjectTitle(proposal.subject, proposal.id)}` },
      });
      checkbox.checked = checked;
      checkbox.disabled = deciding() || readOnly;
      checkbox.addEventListener("click", (event) => {
        event.stopPropagation();
        const next = !checked;
        // The input has already flipped natively; restore it and let the
        // single toggle path own the state so a shift range stays atomic.
        checkbox.checked = checked;
        toggleAt(index, next, event.shiftKey);
      });
      row.appendChild(el("label", { class: "prop-checkbox", on: { click: (event) => event.stopPropagation() } }, checkbox));
      row.appendChild(el("div", { class: "prop-main" },
        el("div", { class: "prop-pills" },
          proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
          proposalPill(proposal.kind),
          statusBadge(proposal.status),
          ...risks.map((risk) => el("span", { class: "pill pill--bad" }, RISK_LABEL[risk]))),
        el("div", { class: "prop-subject" }, subjectTitle(proposal.subject, proposal.id)),
        el("div", { class: "prop-meta" },
          el("span", { class: "mono" }, shortId(proposal.id)),
          el("span", {}, relTime(proposal.created_at)),
          proposal.confidence != null ? el("span", {}, `置信 ${proposal.confidence}`) : null,
          proposal.decided_at
            ? el("span", { class: "mono" }, `${proposal.status} · ${proposal.decided_by || "—"} · ${relTime(proposal.decided_at)}`)
            : null),
        state.errors.has(proposal.id)
          ? el("div", { class: "prop-error", attrs: { role: "status" } }, state.errors.get(proposal.id))
          : null,
        state.results.has(proposal.id) && !state.errors.has(proposal.id)
          ? el("div", { class: "prop-result dim" }, `已裁决：${state.results.get(proposal.id)}`)
          : null));
      list.appendChild(row);
    });
    listEmpty.hidden = rows.length > 0;
    const counter = listCol.querySelector('[data-role="filtered-count"]');
    // While a tick is running it owns the text; writing here would fight it.
    if (counter && !countRoll) counter.textContent = `${pendingTotal()} 条待裁决`;
  }

  // -- detail ---------------------------------------------------------------

  // Same ownership pattern as the other views: a late response for the row the
  // reader already left may not repaint the inspector.
  const detailSeq = makeSequencer();

  async function openDetail() {
    const proposal = byId(state.focusId);
    clear(detailCol);
    if (!proposal) {
      detailCol.appendChild(el("div", { class: "empty" }, "从左侧选一条提案查看证据与复核结果。"));
      return;
    }
    const seq = detailSeq.next();
    const paintDetail = (row) => renderProposalDetail(detailCol, row, {
      readOnly,
      onDecide: (approve) => openConfirm(state.selected.size ? [...state.selected] : [row.id], approve),
    });
    // The list row is already complete enough to paint; the single-proposal
    // read fills in reviewer detail that the list drops, and its failure must
    // stay retryable instead of blanking the pane.
    paintDetail(proposal);
    try {
      const full = await api.get(`/api/proposal/${proposal.id}`);
      if (!detailSeq.isCurrent(seq) || state.focusId !== proposal.id) return;
      paintDetail({ ...proposal, ...full });
    } catch (error) {
      if (!detailSeq.isCurrent(seq)) return;
      detailCol.appendChild(errorPanel(error, () => void openDetail()));
    }
  }

  // -- action bar state machine --------------------------------------------

  function modeOf() {
    if (state.pending || state.running) return "confirm";
    if (state.selected.size) return "batch";
    const proposal = byId(state.focusId);
    if (!proposal) return "empty";
    return proposal.status === "accepted" ? "single" : "history";
  }

  function openConfirm(ids, approve) {
    if (readOnly || deciding() || !ids.length) return;
    // Nothing is written here: the bar only holds the intent until 确认执行.
    state.pending = { ids: [...ids], approve };
    paintBar();
  }

  async function executePending() {
    const pending = state.pending;
    if (!pending || state.running) return;
    const snapshot = pending.ids.slice();
    state.pending = null;
    state.running = true;
    paintBar();
    let done = 0;
    let failed = 0;
    const pendingBefore = pendingTotal();
    for (const id of snapshot) {
      if (decidingIds.has(id)) { done += 1; paintBar(done, snapshot.length); continue; }
      decidingIds.add(id);
      try {
        // The endpoint is called one proposal at a time, in order: a partial
        // failure must leave the successful ids committed and the failed ones
        // visible individually.
        const result = await api.post(`/api/proposal/${id}/decide`, { approve: pending.approve });
        state.errors.delete(id);
        state.results.set(id, result.status);
        // Reflecting the verdict locally keeps the row (and its exit) on screen
        // until the animation lands; load() reconciles with the server after.
        const decided = byId(id);
        if (decided) decided.status = result.status;
        done += 1;
        await playDecisionExit(id);
      } catch (error) {
        state.errors.set(id, error.message);
        state.results.delete(id);
        failed += 1;
      } finally {
        decidingIds.delete(id);
      }
      paintBar(done, snapshot.length);
    }
    state.running = false;
    state.selected = new Set(snapshot.filter((id) => state.errors.has(id)));
    state.notice = failed ? `${failed} 条裁决失败，已逐条标在行内。` : "";
    ctx.refreshStatus();
    // Roll before repainting: paintList skips the counter while a tick owns it,
    // so the number never flashes its final value for a frame first.
    rollCount(pendingBefore, pendingTotal());
    paint();
    await load();
  }

  // §6: 「左说明、右按钮」. The caption is one 12px TextDim sentence stating
  // the fact of the current mode; a centred long sentence used to press on both
  // buttons at once. It lives inside paintBar so the bar owns its own copy.
  function paintBar(done = 0, total = 0) {
    function captionFor(mode) {
      if (mode === "empty") {
        // "empty" means "nothing focused", which is not the same as "nothing to
        // decide": with three proposals waiting, that sentence was a lie.
        return items.length
          ? "选一条：a 通过 / d 拒绝 · 确认前不写入"
          : "没有可裁决的提案。";
      }
      if (mode === "history") {
        const proposal = byId(state.focusId);
        if (!proposal) return "";
        const who = proposal.decided_by ? ` · ${proposal.decided_by}` : "";
        const when = proposal.decided_at ? ` · ${relTime(proposal.decided_at)}` : "";
        return `历史 · 只读：已是 ${proposal.status}${who}${when}`;
      }
      if (mode === "confirm") {
        return state.pending
          ? `待确认：${state.pending.approve ? "通过" : "拒绝"} ${state.pending.ids.length} 条 · 确认前零写`
          : `执行中 ${done}/${total || 1}…`;
      }
      if (mode === "batch") return `已选 ${state.selected.size} 条 · 通过=记录裁决，不改节点，不合并`;
      return "通过=记录裁决，不改节点，不合并 · 确认前不会写入";
    }

    const mode = modeOf();
    const rows = filtered();
    const caption = captionFor(mode);
    bar.dataset.mode = mode;
    clear(bar);
    bar.appendChild(el("span", { class: "sleep-bar__caption", attrs: { title: caption } }, caption));
    bar.appendChild(el("span", { class: "sleep-bar__stat" },
      state.notice
        ? `已选 ${state.selected.size} / 筛选 ${rows.length} · ${state.notice}`
        : `已选 ${state.selected.size} / 筛选 ${rows.length}`));
    const actions = el("div", { class: "sleep-bar__actions" });
    bar.appendChild(actions);

    if (mode === "empty" || mode === "history") {
      disableAll(bar, readOnly);
      return;
    }
    if (mode === "confirm") {
      const go = el("button", { class: "btn btn--sm btn--primary", disabled: state.running, attrs: { "data-write": "" } }, "确认执行");
      const cancel = el("button", { class: "btn btn--sm", disabled: state.running }, "取消");
      go.addEventListener("click", () => { void runOnce(go, executePending); });
      cancel.addEventListener("click", () => {
        if (state.running) return;
        state.pending = null;
        paintBar();
      });
      actions.appendChild(go);
      actions.appendChild(cancel);
      disableAll(bar, readOnly);
      return;
    }
    if (mode === "batch") {
      const approve = el("button", { class: "btn btn--sm btn--primary", attrs: { "data-write": "" } }, "通过选中（a）");
      const deny = el("button", { class: "btn btn--sm btn--danger", attrs: { "data-write": "" } }, "拒绝选中（d）");
      const clearSelection = el("button", { class: "btn btn--sm" }, "取消选择");
      approve.addEventListener("click", () => openConfirm([...state.selected], true));
      deny.addEventListener("click", () => openConfirm([...state.selected], false));
      clearSelection.addEventListener("click", () => { state.selected = new Set(); state.anchor = -1; paint(); });
      actions.appendChild(approve);
      actions.appendChild(deny);
      actions.appendChild(clearSelection);
      disableAll(bar, readOnly);
      return;
    }
    const approve = el("button", { class: "btn btn--sm btn--primary", attrs: { "data-write": "" } }, "通过（a）");
    const deny = el("button", { class: "btn btn--sm btn--danger", attrs: { "data-write": "" } }, "拒绝（d）");
    const proposal = byId(state.focusId);
    approve.addEventListener("click", () => openConfirm([proposal.id], true));
    deny.addEventListener("click", () => openConfirm([proposal.id], false));
    actions.appendChild(approve);
    actions.appendChild(deny);
    disableAll(bar, readOnly);
  }

  function paint() {
    // Filters and checkboxes are frozen for the whole confirmation window:
    // the ids being confirmed must not shift under the requests.
    for (const control of [kindSelect, draftSelect, riskSelect, runSelect, selectAll]) {
      control.disabled = deciding() || readOnly;
    }
    paintList();
    paintBar();
  }

  // -- keyboard -------------------------------------------------------------

  function isTyping(target) {
    if (!(target instanceof HTMLElement)) return false;
    if (target.isContentEditable) return true;
    return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
  }

  const onKey = (event) => {
    if (event.defaultPrevented) return;
    if (document.querySelector("dialog[open]")) return;
    if (isTyping(event.target)) return;
    if (event.ctrlKey || event.metaKey) {
      if (event.key.toLowerCase() === "a") {
        event.preventDefault();
        selectAllFiltered();
      }
      return;
    }
    if (event.key !== "a" && event.key !== "d") return;
    if (readOnly) return;
    if (deciding()) return;
    const approve = event.key === "a";
    // With a selection, a/d must never slip a single decision past the batch:
    // both open the batch confirmation instead.
    const ids = state.selected.size ? [...state.selected] : (byId(state.focusId) ? [state.focusId] : []);
    if (!ids.length) return;
    event.preventDefault();
    openConfirm(ids, approve);
  };
  work.addEventListener("keydown", onKey);

  // -- data -----------------------------------------------------------------

  async function load() {
    const next = await api.get("/api/proposals");
    items.length = 0;
    items.push(...(next.items || []));
    state.pending = null;
    if (!byId(state.focusId)) state.focusId = "";
    state.selected = new Set([...state.selected].filter((id) => byId(id)));
    paint();
    void openDetail();
  }

  paint();
  void openDetail();
  return () => { work.removeEventListener("keydown", onKey); };
}

function renderProposalDetail(pane, proposal, { readOnly, onDecide }) {
  clear(pane);
  const payload = proposal.payload || {};
  pane.appendChild(el("div", { class: "detail-head" },
    el("div", { class: "grow" },
      el("h2", {}, subjectTitle(proposal.subject, proposal.id)),
      el("div", { class: "ids" },
        proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
        proposalPill(proposal.kind),
        statusBadge(proposal.status),
        el("span", { class: "mono dim" }, proposal.id)))));

  const accepted = proposal.status === "accepted";
  pane.appendChild(el("dl", { class: "kv" },
    el("dt", {}, "运行"), el("dd", { class: "mono" }, proposal.run_id || "—"),
    el("dt", {}, "置信度"), el("dd", {}, String(proposal.confidence ?? "—")),
    el("dt", {}, "创建"), el("dd", {}, relTime(proposal.created_at)),
    proposal.decided_at ? el("dt", {}, "裁决") : null,
    proposal.decided_at ? el("dd", {}, `${proposal.status} · ${relTime(proposal.decided_at)}`) : null,
    proposal.decided_by ? el("dt", {}, "裁决人") : null,
    proposal.decided_by ? el("dd", { class: "mono" }, proposal.decided_by) : null));

  pane.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "内容")), renderPayload(proposal.kind, payload)));

  const reviewer = proposal.reviewer || {};
  const rules = reviewer.rules || [];
  pane.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "机械复核"), el("span", { class: "count" }, `${rules.filter((rule) => rule.passed).length}/${rules.length} 通过`)),
    rules.length ? table({
      label: "复核规则",
      columns: [
        { key: "rule", label: "规则", render: (row) => el("span", { class: "mono" }, row.rule) },
        { key: "passed", label: "结果", render: (row) => (row.passed ? el("span", { class: "pill pill--ok" }, "通过") : el("span", { class: "pill pill--bad" }, "未通过")) },
        { key: "detail", label: "说明", render: (row) => el("span", { class: "dim" }, row.detail || "") },
      ],
      rows: rules,
      rowKey: (row, index) => `${row.rule}-${index}`,
    }) : el("div", { class: "dim" }, "没有复核记录（可能是人工建立的提案）。")));

  if (accepted) {
    // Detail buttons only stage the same confirmation the bar uses; they never
    // post on their own, so a batch selection cannot be bypassed by a mouse.
    const approve = el("button", { class: "btn", disabled: readOnly, attrs: { "data-write": "" } }, "通过（a）");
    const deny = el("button", { class: "btn btn--danger", disabled: readOnly, attrs: { "data-write": "" } }, "拒绝（d）");
    approve.addEventListener("click", () => onDecide(true));
    deny.addEventListener("click", () => onDecide(false));
    pane.appendChild(el("div", { class: "actions" }, approve, deny,
      el("span", { class: "grow" }),
      readOnly
        ? el("span", { class: "pill pill--warn" }, "只读模式")
        : el("span", { class: "dim" }, "通过前会重跑复核；证据失效则直接拒绝。")));
  } else {
    pane.appendChild(el("div", { class: "actions" },
      el("span", { class: "pill pill--muted" }, "历史 · 只读"),
      el("span", { class: "dim" }, "这条提案已经裁决过，不能再改。")));
  }
}

function renderPayload(kind, payload) {
  if (kind === "contradiction" || kind === "duplicate_claim") {
    const sides = payload.sides || [];
    const box = el("div");
    box.appendChild(el("dl", { class: "kv" },
      el("dt", {}, "subject"), el("dd", {}, String(payload.subject ?? "—")),
      el("dt", {}, "predicate"), el("dd", {}, String(payload.predicate ?? "—"))));
    box.appendChild(table({
      label: "两侧证据",
      columns: [
        { key: "node", label: "节点", render: (row) => el("a", { href: `#/memory/${row.node}` }, shortId(row.node)) },
        { key: "object", label: "取值", render: (row) => el("span", {}, String(row.object ?? "—")) },
        { key: "evidence", label: "证据", render: (row) => el("span", { class: "mono dim" }, (row.evidence || []).join(", ")) },
        { key: "updated_at", label: "更新", render: (row) => el("span", { class: "nowrap dim" }, relTime(row.updated_at)) },
      ],
      rows: sides,
      rowKey: (row) => String(row.node),
    }));
    return box;
  }
  if (kind === "perception" || kind === "emergence" || kind === "generalization") {
    const box = el("div");
    const dl = el("dl", { class: "kv" });
    for (const [key, value] of Object.entries(payload)) {
      if (Array.isArray(value) && value.every((item) => typeof item === "string") && key.includes("evidence")) {
        dl.appendChild(el("dt", {}, key));
        dl.appendChild(el("dd", {}, value.join(", ")));
      } else if (typeof value === "string" || typeof value === "number") {
        dl.appendChild(el("dt", {}, key));
        dl.appendChild(el("dd", {}, String(value)));
      }
    }
    box.appendChild(dl);
    box.appendChild(el("details", {},
      el("summary", { class: "dim" }, "原始 payload"),
      jsonView(payload)));
    return box;
  }
  return jsonView(payload);
}
