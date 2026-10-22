// Overview: what exists, what needs a decision, what the last sleep run did.
// Deliberately no cards: a stat strip, two lists, two distributions.

import { api } from "../js/api.js";
import {
  clear, el, emptyState, errorPanel, fmtBytes, relTime, runOnce, shortId, statusPill,
  table, toast, typeLabel,
} from "../js/ui.js";

function stat(label, value, note) {
  return el("div", { class: "stat" },
    el("div", { class: "label" }, label),
    el("div", { class: "value" }, String(value)),
    note ? el("div", { class: "note" }, note) : null);
}

function bars(entries, total, format = (key) => key) {
  const box = el("div", { class: "bars" });
  const max = Math.max(1, ...entries.map(([, value]) => value));
  for (const [key, value] of entries) {
    box.appendChild(el("div", { class: "bar" },
      el("span", { class: "nowrap" }, format(key)),
      el("span", { class: "track" },
        el("span", { class: "fill", attrs: { style: `width:${Math.round((value / max) * 100)}%` } })),
      el("span", { class: "n" }, `${value}${total ? ` · ${Math.round((value / total) * 100)}%` : ""}`)));
  }
  if (!entries.length) box.appendChild(el("div", { class: "dim" }, "还没有数据"));
  return box;
}

function jobRows(run) {
  const jobs = run?.jobs || run?.report?.jobs || [];
  if (!Array.isArray(jobs) || !jobs.length) return el("div", { class: "dim" }, "这条运行没有作业记录");
  return table({
    label: "作业",
    columns: [
      { key: "job", label: "作业", render: (row) => el("span", { class: "mono" }, row.job || row.name || "") },
      { key: "status", label: "结果", render: (row) => statusText(row.status || row.action) },
      { key: "scanned", label: "扫描", align: "right", render: (row) => String(row.scanned ?? 0) },
      { key: "proposals", label: "提案", align: "right", render: (row) => String(row.proposals ?? 0) },
      {
        key: "detail", label: "说明",
        render: (row) => {
          const note = row.reason || (typeof row.detail === "string" ? row.detail : "");
          if (note) return el("span", { class: "dim" }, note);
          if (row.detail && typeof row.detail === "object") {
            return el("span", { class: "dim mono", attrs: { title: JSON.stringify(row.detail) } },
              Object.entries(row.detail).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : v}`).join("  "));
          }
          return el("span", { class: "faint" }, "—");
        },
      },
    ],
    rows: jobs.map((job, index) => ({ ...job, _key: `${job.name || job.job}-${index}` })),
    rowKey: (row) => row._key,
  });
}

function statusText(status) {
  const kind = status === "applied" ? "ok" : status === "proposal" ? "accent" : status === "skipped" ? "muted" : "warn";
  return el("span", { class: `pill pill--${kind}` }, status || "—");
}

export async function render(root, ctx) {
  clear(root);

  // 刷新 used to call ctx.refreshStatus() alone: that updates the shell's
  // status line and the read-only flag but leaves every panel on screen stale.
  // Repaint the panels from a fresh payload (the shell status is refreshed in
  // the same pass) and report the outcome, so the click has a visible result.
  async function reload() {
    try {
      await ctx.refreshStatus();
      const data = await api.get("/api/overview");
      if (ctx.isCurrent && !ctx.isCurrent()) return;
      clear(root);
      paint(root, data, ctx, reload);
      toast("已刷新", "ok");
    } catch (error) {
      toast(`刷新失败：${error.message}`, "bad");
    }
  }

  const data = await api.get("/api/overview");
  paint(root, data, ctx, reload);
}

function paint(root, data, ctx, onRefresh) {
  const counts = data.stats?.counts || {};
  const byType = Object.entries(data.stats?.by_type || {});
  const pending = data.pending_proposals || [];
  const nodeCount = counts.node || 0;

  const refreshButton = el("button", { class: "btn" }, "刷新");
  refreshButton.addEventListener("click", () => void runOnce(refreshButton, onRefresh));
  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "总览"),
      el("div", { class: "sub" }, `${data.home} · schema v${data.stats?.schema_version ?? "?"}`)),
    refreshButton));

  root.appendChild(el("div", { class: "statline" },
    stat("节点", counts.node ?? 0, `证据 ${counts.node_evidence ?? 0}`),
    stat("边", counts.edge ?? 0),
    stat("待裁决", data.pending_proposal_count ?? 0, "复核已通过的提案"),
    stat("池待处理", data.pending_pool_count ?? 0, "打标为 worth_sleep"),
    stat("数据库", fmtBytes(data.db_bytes || 0), "含 WAL"),
    stat("上次睡眠", data.last_run ? relTime(data.last_run.started_at) : "—",
      data.last_run ? `${shortId(data.last_run.id)} · ${data.last_run.status}` : "还没跑过")));

  if (!nodeCount) {
    const empty = el("div", { class: "section" }, emptyState({
      title: "库是空的",
      hint: "先从一个已完成的 DSH 会话生成第一张经验卡。捕获是幂等的，重复执行不会重复建卡。",
      command: "python -m engram capture --session <session-id> --host dsh",
    }));
    root.appendChild(empty);
  }

  const two = el("div", { class: "two-col" });

  // -- pending decisions ---------------------------------------------------
  const pendingSection = el("div", { class: "section" });
  const pendingHeader = el("header", {},
    el("h2", {}, "待裁决"),
    el("span", { class: "count" }, `${pending.length} 条`),
    el("span", { class: "spacer" }),
    el("a", { href: "#/sleep/proposals" }, "全部提案 →"));
  pendingSection.appendChild(pendingHeader);
  if (!pending.length) {
    pendingSection.appendChild(emptyState({
      title: "没有待裁决的提案",
      hint: "睡眠整理只有在复核通过后才会把提案放进这里；0 条也是正常结果。",
      command: "python -m engram sleep run --budget 40 --no-emergence",
    }));
  } else {
    const rows = el("div", { class: "rows" });
    for (const proposal of pending.slice(0, 8)) {
      rows.appendChild(el("div", {
        class: "row-item",
        attrs: { role: "button", tabindex: "0" },
        on: {
          click: () => ctx.navigate(`#/sleep/proposals/${proposal.id}`),
          keydown: (event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              ctx.navigate(`#/sleep/proposals/${proposal.id}`);
            }
          },
        },
      },
        proposal.is_draft ? el("span", { class: "pill pill--warn" }, "DRAFT") : null,
        el("span", { class: "pill pill--accent" }, proposal.kind),
        el("span", { class: "grow" }, proposal.subject || proposal.id),
        el("span", { class: "meta mono" }, shortId(proposal.id)),
        el("span", { class: "meta" }, relTime(proposal.created_at))));
    }
    pendingSection.appendChild(rows);
  }
  two.appendChild(pendingSection);

  // -- last sleep ----------------------------------------------------------
  const runSection = el("div", { class: "section" });
  runSection.appendChild(el("header", {},
    el("h2", {}, "最近一次睡眠"),
    el("span", { class: "spacer" }),
    el("a", { href: "#/sleep" }, "全部运行 →")));
  if (data.last_run) {
    runSection.appendChild(el("div", { class: "dim", attrs: { style: "margin-bottom:8px" } },
      `${shortId(data.last_run.id)} · ${data.last_run.status} · budget ${data.last_run.budget ?? "—"} · ${relTime(data.last_run.started_at)}`));
    runSection.appendChild(jobRows(data.last_run));
  } else {
    runSection.appendChild(emptyState({
      title: "还没跑过睡眠整理",
      hint: "规则类作业不需要显卡；--no-emergence 会跳过本地模型阶段。",
      command: "python -m engram sleep run --budget 40 --no-emergence",
    }));
  }
  two.appendChild(runSection);
  root.appendChild(two);

  // -- distributions -------------------------------------------------------
  const dist = el("div", { class: "section" });
  dist.appendChild(el("header", {}, el("h2", {}, "构成"), el("span", { class: "spacer" }),
    el("a", { href: "#/memory" }, "浏览记忆 →")));
  const distTwo = el("div", { class: "two-col" });
  const typeBox = el("div", {}, el("div", { class: "dim", attrs: { style: "margin-bottom:6px" } }, "按类型"),
    bars(byType, nodeCount, typeLabel));
  const statusBox = el("div", {}, el("div", { class: "dim", attrs: { style: "margin-bottom:6px" } }, "按状态"),
    bars(statusCounts(data), nodeCount));
  distTwo.appendChild(typeBox);
  distTwo.appendChild(statusBox);
  dist.appendChild(distTwo);
  root.appendChild(dist);

  // -- personas ------------------------------------------------------------
  const personaSection = el("div", { class: "section" });
  personaSection.appendChild(el("header", {}, el("h2", {}, "人格"), el("span", { class: "spacer" }),
    el("a", { href: "#/persona" }, "人格与发布 →")));
  if (!(data.personas || []).length) {
    personaSection.appendChild(emptyState({
      title: "还没有 persona",
      hint: "控制台不会替你编造身份文案。要建的话显式执行：",
      command: "python -m engram persona init --host dsh --name <名字> --role <角色>",
    }));
  } else {
    personaSection.appendChild(table({
      label: "人格",
      columns: [
        { key: "host", label: "宿主", render: (row) => el("span", { class: "mono" }, row.host || "—") },
        { key: "mode", label: "模式", render: (row) => el("span", { class: "pill pill--muted" }, row.mode || "work") },
        { key: "version", label: "版本", align: "right", render: (row) => String(row.version ?? "—") },
        { key: "has_overlay", label: "扮演层", render: (row) => (row.has_overlay ? el("span", { class: "pill pill--info" }, "已挂载") : el("span", { class: "dim" }, "—")) },
        { key: "status", label: "状态", render: (row) => statusPill(row.status) },
      ],
      rows: data.personas,
      rowKey: (row) => row.id,
      onRowClick: () => ctx.navigate("#/persona"),
    }));
  }
  root.appendChild(personaSection);
}

function statusCounts(data) {
  const counts = data.stats?.by_status;
  if (counts && typeof counts === "object") return Object.entries(counts);
  return [];
}
