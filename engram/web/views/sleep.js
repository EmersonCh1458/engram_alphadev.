// Sleep: runs, the morning report, the tagging pool, and the proposal queue.
// Decisions go through the same module the CLI uses, including the re-review
// that runs before an approval lands.

import { api } from "../js/api.js";
import {
  clear, confirmDialog, copyText, el, emptyState, errorPanel, isReadOnly, jsonView,
  relTime, runOnce, shortId, statusPill, table, toast, typePill,
} from "../js/ui.js";

const TABS = [
  ["runs", "运行"],
  ["dream", "晨报"],
  ["pool", "池"],
  ["proposals", "提案"],
];

export async function render(root, ctx) {
  clear(root);
  const tab = TABS.some(([key]) => key === ctx.id) ? ctx.id : "runs";
  const selected = ctx.rest[0] || "";

  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "睡眠与提案"),
      el("div", { class: "sub" }, "规则类作业跑在快照上；模型类作业需要显卡，控制台不启动它们。"))));

  const tabs = el("div", { class: "tabs", attrs: { role: "tablist" } });
  for (const [key, label] of TABS) {
    const button = el("button", {
      attrs: { role: "tab", "aria-selected": key === tab ? "true" : "false" },
      on: { click: () => ctx.navigate(`#/sleep/${key}`) },
    }, label);
    tabs.appendChild(button);
  }
  root.appendChild(tabs);
  const body = el("div");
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
  const split = el("div", { class: "split" });
  const left = el("div", { class: "pane" });
  const right = el("div", { class: "pane detail-pane" });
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
        { key: "status", label: "状态", render: (row) => statusPill(row.status) },
        { key: "budget", label: "预算", align: "right" },
        { key: "started_at", label: "开始", render: (row) => el("span", { class: "nowrap dim" }, relTime(row.started_at)) },
      ],
      rows: items,
      rowKey: (row) => row.id,
      selectedKey: selected,
      onRowClick: (row) => ctx.navigate(`#/sleep/runs/${row.id}`),
    }));
  }
  split.appendChild(left);
  split.appendChild(right);
  root.appendChild(split);
  if (selected) await renderRunDetail(right, selected);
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
        el("div", { class: "ids" }, statusPill(run.status), el("span", { class: "mono faint" }, run.id)))));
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
          { key: "status", label: "结果", render: (row) => statusPill(row.status) },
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

// -- dream ------------------------------------------------------------------

async function renderDream(root, ctx) {
  const data = await api.get("/api/dream");
  const report = data.report || {};
  const pending = report.queue || [];
  root.appendChild(el("div", { class: "section" },
    el("header", {},
      el("h2", {}, "晨报"),
      el("span", { class: "count" }, report.run ? shortId(report.run.id) : "没有运行"),
      el("span", { class: "spacer" }),
      el("button", { class: "btn btn--sm", on: { click: () => copyText(data.rendered || "") } }, "复制文本"))));
  root.appendChild(el("pre", { class: "pre" }, data.rendered || "还没有睡眠运行。"));

  root.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "待人工裁决"), el("span", { class: "count" }, `${pending.length} 条`),
      el("span", { class: "spacer" }), el("a", { href: "#/sleep/proposals" }, "去裁决 →"))));
  if (!pending.length) {
    root.appendChild(el("div", { class: "dim" }, "没有待裁决提案。"));
    return;
  }
  const rows = el("div", { class: "rows" });
  for (const proposal of pending) {
    rows.appendChild(el("div", {
      class: "row-item",
      on: { click: () => ctx.navigate(`#/sleep/proposals/${proposal.id}`) },
    },
      proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
      el("span", { class: "pill pill--accent" }, proposal.kind),
      el("span", { class: "grow" }, proposal.subject || proposal.id),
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

  const form = el("div", { class: "toolbar" });
  const select = el("select", { class: "select", attrs: { "aria-label": "选择经验卡" } },
    el("option", { value: "" }, "选择一张经验卡…"),
    ...expItems.map((row) => el("option", { value: row.id }, `${row.title || row.id}`)));
  const tag = el("select", { class: "select", attrs: { "aria-label": "标签" } },
    ...["worth_sleep", "trivial", "duplicate", "sensitive"].map((value) => el("option", { value }, value)));
  const reason = el("input", { class: "input", attrs: { placeholder: "理由（会写进池记录）", "aria-label": "理由", style: "max-width:320px" } });
  const add = el("button", { class: "btn btn--primary" }, "打标");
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
  const readOnly = isReadOnly(ctx.state);
  if (readOnly) {
    for (const control of [select, tag, reason, add]) control.disabled = true;
    form.appendChild(el("span", { class: "pill pill--warn" }, "只读模式"));
  }
  root.appendChild(form);
  root.appendChild(el("p", { class: "dim", attrs: { style: "font-size:12px" } },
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
          const drop = el("button", { class: "btn btn--sm btn--danger", disabled: readOnly }, "移出");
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

// -- proposals --------------------------------------------------------------

async function renderProposals(root, ctx, selected) {
  const data = await api.get("/api/proposals");
  const items = data.items || [];
  const split = el("div", { class: "split" });
  const left = el("div", { class: "pane" });
  const right = el("div", { class: "pane detail-pane" });

  const pending = items.filter((item) => item.status === "accepted");
  left.appendChild(el("div", { class: "section" },
    el("header", {},
      el("h2", {}, "提案"),
      el("span", { class: "count" }, `${items.length} 条 · 待裁决 ${pending.length}`))));
  if (!items.length) {
    left.appendChild(emptyState({
      title: "还没有提案",
      hint: "矛盾、重复、感知与涌现都会先生成提案，复核通过后才进人工队列。",
      command: "python -m engram sleep run --budget 40 --no-emergence",
    }));
  } else {
    left.appendChild(table({
      label: "提案",
      columns: [
        { key: "kind", label: "类型", render: (row) => el("span", { class: "pill pill--accent" }, row.kind) },
        { key: "status", label: "状态", render: (row) => statusPill(row.status) },
        { key: "subject", label: "主题", render: (row) => el("span", {}, row.subject || row.id) },
        { key: "created_at", label: "创建", render: (row) => el("span", { class: "nowrap dim" }, relTime(row.created_at)) },
      ],
      rows: items,
      rowKey: (row) => row.id,
      selectedKey: selected,
      onRowClick: (row) => ctx.navigate(`#/sleep/proposals/${row.id}`),
    }));
    if (!selected) left.appendChild(el("p", { class: "faint", attrs: { style: "font-size:12px;margin-top:8px" } },
      "选中后按 a 通过、d 拒绝。裁决前会重跑机械复核，证据变了就拒绝落地。"));
  }
  split.appendChild(left);
  split.appendChild(right);
  root.appendChild(split);

  if (!selected) {
    right.appendChild(el("div", { class: "empty" }, "从左侧选一条提案查看证据与复核结果。"));
    return;
  }

  let proposal;
  try {
    proposal = await api.get(`/api/proposal/${selected}`);
  } catch (error) {
    right.appendChild(errorPanel(error));
    return;
  }
  renderProposalDetail(right, proposal, ctx);

  const onKey = async (event) => {
    if (isReadOnly(ctx.state)) return;
    if (event.target instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
    if (event.key !== "a" && event.key !== "d") return;
    if (proposal.status !== "accepted") return;
    event.preventDefault();
    await decide(proposal, event.key === "a", ctx);
  };
  window.addEventListener("keydown", onKey);
  return () => window.removeEventListener("keydown", onKey);
}

function renderProposalDetail(pane, proposal, ctx) {
  clear(pane);
  const payload = proposal.payload || {};
  pane.appendChild(el("div", { class: "detail-head" },
    el("div", { class: "grow" },
      el("h2", {}, proposal.subject || proposal.id),
      el("div", { class: "ids" },
        proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
        el("span", { class: "pill pill--accent" }, proposal.kind),
        statusPill(proposal.status),
        el("span", { class: "mono faint" }, proposal.id)))));
  pane.appendChild(el("dl", { class: "kv" },
    el("dt", {}, "运行"), el("dd", { class: "mono" }, proposal.run_id || "—"),
    el("dt", {}, "置信度"), el("dd", {}, String(proposal.confidence ?? "—")),
    el("dt", {}, "创建"), el("dd", {}, relTime(proposal.created_at)),
    proposal.decided_at ? el("dt", {}, "裁决") : null,
    proposal.decided_at ? el("dd", {}, `${proposal.status} · ${relTime(proposal.decided_at)}`) : null));

  pane.appendChild(el("div", { class: "section" },
    el("header", {}, el("h2", {}, "内容")), renderPayload(proposal.kind, payload, ctx)));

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

  if (proposal.status === "accepted") {
    const readOnly = isReadOnly(ctx.state);
    const approve = el("button", { class: "btn btn--primary", disabled: readOnly }, "通过（a）");
    const deny = el("button", { class: "btn btn--danger", disabled: readOnly }, "拒绝（d）");
    approve.addEventListener("click", () => decide(proposal, true, ctx, approve));
    deny.addEventListener("click", () => decide(proposal, false, ctx, deny));
    pane.appendChild(el("div", { class: "actions" }, approve, deny,
      el("span", { class: "grow" }),
      readOnly
        ? el("span", { class: "pill pill--warn" }, "只读模式")
        : el("span", { class: "faint", attrs: { style: "font-size:12px" } }, "通过前会重跑复核；证据失效则直接拒绝。")));
  }
}

function renderPayload(kind, payload, ctx) {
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

// The decision POST is not idempotent and the confirmation dialog is modal:
// a double click, a repeated Enter on the focused button, or a rapid a/d must
// not stack dialogs or post two decisions.
let deciding = false;

async function decide(proposal, approve, ctx, button) {
  if (deciding) return;
  deciding = true;
  const label = approve ? "通过" : "拒绝";
  const task = async () => {
    const ok = await confirmDialog({
      title: `${label}这条提案？`,
      message: `${proposal.subject || proposal.id}\n\n裁决会先重跑机械复核；复核不通过时提案直接 rejected。`,
      confirmLabel: label,
      danger: !approve,
    });
    if (!ok) return;
    try {
      const result = await api.post(`/api/proposal/${proposal.id}/decide`, { approve });
      toast(`${label}：${result.status}`, "ok");
      ctx.refreshStatus();
      ctx.navigate(`#/sleep/proposals/${proposal.id}`);
    } catch (error) {
      toast(error.message, "bad");
    }
  };
  try {
    await runOnce(button, task);
  } finally {
    deciding = false;
  }
}
