// Overview: the front page. A stat strip, the three proposals that need a
// decision, the twelve most recent cards, and last night's report as text.
// No cards and no bar charts: counts are words, decisions are rows.

import { api } from "../js/api.js";
import {
  clear, el, emptyState, fmtBytes, guardCurrent, relTime, runOnce, shortId,
  statusBadge, statusLabel, table, toast, typeLabel, typePill, proposalPill,
} from "../js/ui.js";

const PENDING_LIMIT = 3;
const RECENT_LIMIT = 12;

function stat(label, value, note) {
  return el("div", { class: "stat" },
    el("div", { class: "label" }, label),
    el("div", { class: "value" }, String(value)),
    note ? el("div", { class: "note", attrs: { title: note } }, note) : null);
}

// A proposal's subject is sometimes the node id itself. Walking id characters
// into the title column is worse than admitting the proposal has no title:
// "sleep_perception_541f2aeeaa4e74b2e" is data, not a sentence.
const ID_LIKE = /^[a-z0-9_]{12,}$/;

function readableSubject(subject, id) {
  const text = String(subject || "").trim();
  if (!text) return "未命名提案";
  if (ID_LIKE.test(text) && text.includes("_")) return "未命名提案";
  return text;
}


// line one is the type pill plus the title, line two is id, host and time.
function twoLineRow({ pills, title, meta, go }) {
  const row = el("div", {
    class: "row-item row-item--two",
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
    el("div", { class: "row-head" },
      ...(pills || []),
      el("span", { class: "grow", attrs: { title: String(title || "") } }, title || "—")),
    el("div", { class: "row-meta" }, ...(meta || [])));
  return row;
}

function countList(title, entries, total, format) {
  const box = el("div", { class: "lib-col" }, el("h3", {}, title));
  if (!entries.length) {
    box.appendChild(el("div", { class: "dim" }, "还没有数据"));
    return box;
  }
  for (const [key, value] of entries) {
    box.appendChild(el("div", { class: "lib-row" },
      el("span", {}, format(key)),
      el("span", { class: "mono num" }, String(value)),
      el("span", { class: "dim num" }, total ? `${Math.round((value / total) * 100)}%` : "—")));
  }
  return box;
}

// §6: the right column of the overview is last night's report plus the library
// counts. "0 edges written" is a fact about the product, not a counter: sleep
// writes decisions, never semantic edges.
function nightSection(data) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "昨夜 Night Report"),
    el("span", { class: "spacer" }),
    el("a", { href: "#/sleep" }, "睡眠工作台 →")));

  const run = data.last_run;
  if (!run) {
    section.appendChild(emptyState({
      title: "还没有睡眠报告",
      hint: "第一次睡眠整理跑完，这里会写清连上了什么、注意到了什么、还没解决什么。",
      command: "python -m engram sleep run --budget 40 --no-emergence",
    }));
    return section;
  }

  const jobs = Array.isArray(run.jobs) ? run.jobs : [];
  const noticed = [];
  for (const job of jobs) {
    if (!job) continue;
    const name = job.name || job.job || "作业";
    if (job.status === "applied" || job.status === "proposal") {
      noticed.push(`${name}：扫描 ${job.scanned ?? 0}，产出 ${job.proposals ?? 0} 条`);
    } else if (job.status && job.status !== "skipped") {
      noticed.push(`${name}：${job.status}`);
    }
  }
  const unresolved = [];
  if (data.pending_proposal_count) unresolved.push(`${data.pending_proposal_count} 条提案待裁决`);
  if (data.pending_pool_count) unresolved.push(`${data.pending_pool_count} 条池条目待处理`);

  const column = (title, items, emptyText) => el("div", { class: "night-col" },
    el("h3", {}, title),
    items.length
      ? el("ul", {}, ...items.map((text) => el("li", {}, text)))
      : el("div", { class: "dim" }, emptyText));

  section.appendChild(el("div", { class: "night" },
    column("连上了什么", ["0 条语义边 —— 睡眠只记录决定"], "—"),
    column("注意到了什么", noticed, "这次运行没有产出提案"),
    column("还没解决", unresolved, "没有未解决的项")));
  section.appendChild(el("div", { class: "night-foot" },
    el("span", { class: "mono" }, "0 edges written"),
    el("span", {}, `${shortId(run.id)} · ${run.status} · budget ${run.budget ?? "—"} · ${relTime(run.started_at)}`)));
  return section;
}

function librarySection(data) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "文库"),
    el("span", { class: "spacer" }),
    el("a", { href: "#/memory" }, "浏览记忆 →")));
  const byType = Object.entries(data.stats?.by_type || {});
  const byStatus = Object.entries(data.stats?.by_status || {});
  const nodeCount = data.stats?.counts?.node || 0;
  section.appendChild(el("div", { class: "lib" },
    countList("按类型", byType, nodeCount, typeLabel),
    countList("按状态", byStatus, nodeCount, statusLabel)));
  return section;
}

function recentSection(data, ctx) {
  const nodes = Array.isArray(data.recent) ? data.recent : [];
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "最近编年"),
    el("span", { class: "count" }, `${nodes.length} 条`),
    el("span", { class: "spacer" }),
    el("a", { href: "#/memory" }, "全部记忆 →")));
  if (!nodes.length) {
    section.appendChild(emptyState({
      title: "还没有记忆",
      hint: "先从一个已完成的 DSH 会话生成第一张经验卡。捕获是幂等的，重复执行不会重复建卡。",
      command: "python -m engram capture --session <session-id> --host dsh",
    }));
    return section;
  }
  const rows = el("div", { class: "rows" });
  for (const node of nodes) {
    rows.appendChild(twoLineRow({
      pills: [typePill(node.type), statusBadge(node.status)],
      title: node.title || node.id,
      meta: [
        el("span", { class: "mono" }, shortId(node.id)),
        el("span", {}, node.host || "—"),
        el("span", {}, relTime(node.updated_at)),
      ],
      go: () => ctx.navigate(`#/memory/${encodeURIComponent(node.id)}`),
    }));
  }
  section.appendChild(rows);
  return section;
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
      const recent = await api.get("/api/nodes", { limit: RECENT_LIMIT });
      if (!guardCurrent(ctx)) return;
      data.recent = recent.items || [];
      clear(root);
      paint(root, data, ctx, reload);
      toast("已刷新", "ok");
    } catch (error) {
      toast(`刷新失败：${error.message}`, "bad");
    }
  }

  const data = await api.get("/api/overview");
  const recent = await api.get("/api/nodes", { limit: RECENT_LIMIT });
  data.recent = recent.items || [];
  paint(root, data, ctx, reload);
}

function paint(root, data, ctx, onRefresh) {
  const counts = data.stats?.counts || {};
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

  const two = el("div", { class: "two-col two-col--aside" });
  const left = el("div", { class: "col" });
  const right = el("div", { class: "col" });

  // -- pending decisions: at most three, the rest stays one click away ------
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
    for (const proposal of pending.slice(0, PENDING_LIMIT)) {
      // A proposal without a real subject carries its node id AS the subject
      // ("sleep_perception_541f2aeeaa4e74b2e"): unreadable, and it wrapped onto
      // two lines. Treat an id-looking subject as untitled and say so.
      const title = readableSubject(proposal.subject, proposal.id);
      rows.appendChild(twoLineRow({
        pills: [
          proposalPill(proposal.kind),
          proposal.is_draft ? statusBadge("draft") : null,
        ],
        title,
        meta: [
          el("span", { class: "mono" }, shortId(proposal.id)),
          el("span", {}, relTime(proposal.created_at)),
        ],
        go: () => ctx.navigate(`#/sleep/proposals/${proposal.id}`),
      }));
    }
    pendingSection.appendChild(rows);
    if (pending.length > PENDING_LIMIT) {
      pendingSection.appendChild(el("div", { class: "section-note" },
        `另有 ${pending.length - PENDING_LIMIT} 条在睡眠工作台`));
    }
  }
  left.appendChild(pendingSection);

  // -- recent chronicle ----------------------------------------------------
  left.appendChild(recentSection(data, ctx));

  right.appendChild(nightSection(data));
  right.appendChild(librarySection(data));

  two.appendChild(left);
  two.appendChild(right);
  root.appendChild(two);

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
        { key: "status", label: "状态", render: (row) => statusBadge(row.status) },
      ],
      rows: data.personas,
      rowKey: (row) => row.id,
      onRowClick: () => ctx.navigate("#/persona"),
    }));
  }
  root.appendChild(personaSection);
}
