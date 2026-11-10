// Recall playground. The right pane shows the *exact* text `recall.recall()`
// produced; the console never reassembles it, so what you see is what a host
// would receive.

import { api } from "../js/api.js";
import { clear, copyText, el, emptyState, errorPanel, guardCurrent, relTime, scoreBar, shortId, statusPill, table, toast, typePill } from "../js/ui.js";

const local = { query: "", budget: 800, limit: 6, host: "dsh", result: null };

export async function render(root, ctx) {
  clear(root);
  local.query = ctx.params.q || "";

  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "召回"),
      el("div", { class: "sub" }, "输入一句正在做的事，看 Engram 会给出哪些卡片、以及它们凭什么排在这里。"))));

  const queryInput = el("textarea", {
    class: "textarea",
    attrs: { placeholder: "例如：DSH 插件改了配置之后要重启吗？", "aria-label": "召回查询", "data-search": "" },
    value: local.query,
  });
  const budgetInput = el("input", {
    class: "input", attrs: { type: "number", min: "100", max: "4000", step: "100", "aria-label": "token 预算", style: "max-width:110px" },
    value: String(local.budget),
  });
  const limitInput = el("select", { class: "select", attrs: { "aria-label": "最多卡片数" } },
    ...[2, 4, 6, 8].map((value) => el("option", { value: String(value) }, `${value} 张`)));
  limitInput.value = String(local.limit);
  const hostInput = el("input", {
    class: "input", attrs: { placeholder: "宿主（可选，用来加 persona 锚块）", "aria-label": "宿主", style: "max-width:220px" },
    value: local.host,
  });
  const runButton = el("button", { class: "btn btn--primary", attrs: { type: "submit" } }, "召回");

  const form = el("form", { attrs: { style: "margin-bottom:16px" } },
    el("div", { attrs: { style: "margin-bottom:8px" } }, queryInput),
    el("div", { class: "toolbar", attrs: { style: "margin-bottom:0" } },
      el("label", { class: "check" }, "预算", budgetInput),
      limitInput,
      hostInput,
      el("span", { class: "grow" }),
      runButton));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void run();
  });
  root.appendChild(form);

  const result = el("div");
  root.appendChild(result);

  async function run() {
    const query = queryInput.value.trim();
    if (!query) {
      queryInput.focus();
      toast("先输入一句要召回的话", "bad");
      return;
    }
    local.query = query;
    local.budget = Number(budgetInput.value) || 800;
    local.limit = Number(limitInput.value) || 6;
    local.host = hostInput.value.trim();
    runButton.disabled = true;
    clear(result);
    result.appendChild(el("div", { class: "dim" }, "召回中…"));
    try {
      const data = await api.get("/api/recall", {
        q: query, budget: local.budget, limit: local.limit, host: local.host,
      });
      local.result = data;
      renderResult(data);
      // guardCurrent also covers the "no isCurrent on this ctx" case.
      if (guardCurrent(ctx)) {
        history.replaceState(null, "", `#/recall?q=${encodeURIComponent(query)}`);
      }
    } catch (error) {
      clear(result);
      result.appendChild(errorPanel(error, () => run()));
    } finally {
      runButton.disabled = false;
    }
  }

  function viaLabel(via) {
    if (!via) return "—";
    if (typeof via === "string") return via;
    if (via.kind === "match") return "词法命中";
    if (via.kind === "edge") return `1 跳 · ${via.relation || via.rel || "edge"}`;
    return JSON.stringify(via);
  }

  function renderResult(data) {
    clear(result);
    const cards = data.cards || [];
    const left = el("div", { class: "pane panel" });
    const right = el("div", { class: "pane panel" });

    left.appendChild(el("div", { class: "section" },
      el("header", {},
        el("h2", {}, "卡片"),
        el("span", { class: "count" }, `${cards.length} 张 · ${data.tokens}/${data.budget} token`),
        el("span", { class: "spacer" }),
        el("span", { class: "dim" }, `候选 ${data.candidates ?? 0}${data.candidates_truncated ? "+" : ""} · 邻居 ${data.neighbors ?? 0}${data.expansion_capped ? "（截断）" : ""}`))));

    if (!cards.length) {
      left.appendChild(emptyState({
        title: "没有召回任何卡片",
        hint: "Engram 只做词法 + 1 跳图扩展：没有词面命中时，空结果才是正确结果。",
        command: "python -m engram recall \"<查询>\" --host dsh",
      }));
    } else {
      const list = el("div", { class: "rows" });
      for (const card of cards) {
        list.appendChild(el("div", { class: "recall-card" },
          el("div", { attrs: { style: "display:flex;gap:8px;align-items:center;margin-bottom:4px" } },
            typePill(card.type),
            statusPill(card.status),
            el("span", { class: "grow", attrs: { style: "font-weight:600" } }, card.title || card.id),
            el("span", { class: "mono faint" }, shortId(card.id))),
          el("div", { class: "dim", attrs: { style: "font-size:12px;margin-bottom:6px" } },
            `${viaLabel(card.via)} · 更新 ${relTime(card.updated_at)}`),
          el("div", { class: "scores" },
            scoreBar("词法", card.lexical ?? 0, 1),
            scoreBar("近因", card.recency ?? 0, 1),
            scoreBar("总分", card.score ?? 0, 1)),
          el("div", { attrs: { style: "margin-top:6px" } },
            el("a", { href: `#/memory/${card.id}` }, "打开节点 →"),
            card.evidence?.length
              ? el("span", { class: "dim mono", attrs: { style: "margin-left:12px" } }, card.evidence.join(", "))
              : null)));
      }
      left.appendChild(list);
    }

    const tokens = data.tokens ?? 0;
    const budget = data.budget ?? local.budget;
    const meta = el("div", { class: "dim", attrs: { style: "font-size:12px;margin-bottom:8px;display:flex;gap:12px;flex-wrap:wrap" } },
      el("span", {}, `tokens ${tokens}/${budget}`),
      el("span", {}, `丢弃 ${data.dropped ?? 0} 张`),
      el("span", {}, data.anchor ? "含 persona 锚块" : "无 persona 锚块"),
      data.candidates_truncated ? el("span", { class: "pill pill--warn" }, "候选已截断") : null);
    const pre = el("pre", { class: "pre", attrs: { style: "max-height:560px" } }, data.text || "");
    right.appendChild(el("div", { class: "section" },
      el("header", {},
        el("h2", {}, "注入预览"),
        el("span", { class: "count" }, "逐字来自 recall --json"),
        el("span", { class: "spacer" }),
        el("button", { class: "btn btn--sm", on: { click: () => copyText(data.text || "") } }, "复制")),
      meta,
      pre,
      el("p", { class: "faint", attrs: { style: "margin-top:8px;font-size:12px" } },
        "宿主插件会在这段文字外再加一层「不可信数据」边界；这里显示的是 recall 模块的真实输出。")));

    // Ranking transparency: same query, per-item scores and provenance.
    const explainBody = el("div");
    const explainButton = el("button", { class: "btn btn--sm" }, "解释排序");
    const explainBox = el("div", { class: "section" },
      el("header", {}, el("h2", {}, "分项分数"), el("span", { class: "spacer" }), explainButton),
      explainBody);
    explainButton.addEventListener("click", async () => {
      explainButton.disabled = true;
      clear(explainBody);
      explainBody.appendChild(el("div", { class: "dim" }, "计算中…"));
      try {
        const explain = await api.get("/api/explain", { q: data.query, limit: 20 });
        clear(explainBody);
        explainBody.appendChild(el("div", { class: "dim", attrs: { style: "font-size:12px;margin-bottom:6px" } },
          `候选 ${explain.candidates}${explain.candidates_truncated ? "+" : ""} · 1 跳邻居 ${explain.neighbors}${explain.expansion_capped ? "（已截断）" : ""}`));
        explainBody.appendChild(table({
          label: "排序解释",
          columns: [
            { key: "id", label: "节点", render: (row) => el("a", { href: `#/memory/${row.id}` }, shortId(row.id)) },
            { key: "type", label: "类型", render: (row) => typePill(row.type) },
            { key: "score", label: "总分", align: "right", render: (row) => Number(row.score).toFixed(2) },
            { key: "lexical", label: "词法", align: "right", render: (row) => Number(row.lexical).toFixed(2) },
            { key: "recency", label: "近因", align: "right", render: (row) => Number(row.recency).toFixed(2) },
            { key: "via", label: "来源", render: (row) => el("span", { class: "dim" }, viaLabel(row.via)) },
          ],
          rows: explain.items || [],
          rowKey: (row) => row.id,
        }));
      } catch (error) {
        clear(explainBody);
        explainBody.appendChild(errorPanel(error, () => explainButton.click()));
      } finally {
        explainButton.disabled = false;
      }
    });
    right.appendChild(explainBox);

    result.appendChild(el("div", { class: "split" }, left, right));
  }

  if (local.query) {
    await run();
  } else {
    result.appendChild(emptyState({
      title: "还没有查询",
      hint: "召回是词法的：用你正在处理的问题去查，比如某个项目名、某个报错、某条约定的原文。",
    }));
  }
  return () => {};
}
