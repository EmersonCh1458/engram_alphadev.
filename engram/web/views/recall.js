// Recall playground. The right pane shows the *exact* text `recall.recall()`
// produced; the console never reassembles it, so what you see is what a host
// would receive.

import { api } from "../js/api.js";
import { clear, copyText, el, emptyState, errorPanel, guardCurrent, jsonView, relTime, scoreBar, shortId, statusPill, table, toast, typePill } from "../js/ui.js";

const local = { query: "", budget: 800, limit: 6, host: "dsh", result: null, selected: "" };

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
    if (!cards.some((card) => card.id === local.selected)) local.selected = cards[0]?.id || "";

    const left = el("div", { class: "pane panel" });
    const right = el("div", { class: "pane panel recall-detail" });
    const listBox = el("div", { class: "rows" });
    let detailSeq = 0;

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
      left.appendChild(listBox);
    }

    // The list is the scan surface; the right pane is where one result is read.
    function paintRows() {
      clear(listBox);
      for (const card of cards) {
        const selected = card.id === local.selected;
        listBox.appendChild(el("button", {
          class: "recall-card",
          attrs: {
            type: "button",
            "aria-pressed": selected ? "true" : "false",
            "data-id": card.id,
            "aria-label": `${card.type} ${card.title || card.id}`,
          },
          on: { click: () => selectCard(card.id) },
        },
          typePill(card.type),
          el("span", { class: "recall-card__title" }, card.title || card.id),
          el("span", { class: "recall-card__via dim" }, viaLabel(card.via)),
          el("span", { class: "recall-card__score mono" }, Number(card.score ?? 0).toFixed(2))));
      }
    }

    function selectCard(id) {
      if (id === local.selected) return;
      local.selected = id;
      paintRows();
      paintDetail();
    }

    function paintDetail() {
      clear(right);
      const card = cards.find((entry) => entry.id === local.selected) || null;
      if (!card) {
        right.appendChild(el("div", { class: "detail-empty" },
          el("div", { class: "empty" },
            el("div", { class: "title" }, "选一张卡片"),
            el("div", { class: "hint" }, "右侧显示它的正文、来源宿主与分数条。分数只解释排序，不是质量分。"))));
        return;
      }
      const seq = ++detailSeq;
      const head = el("div", { class: "detail-head" },
        el("div", { class: "grow" },
          el("h2", { class: "title" }, card.title || card.id),
          el("div", { class: "ids" },
            typePill(card.type),
            statusPill(card.status),
            el("span", { class: "mono faint" }, card.id),
            el("button", { class: "btn btn--ghost btn--sm", on: { click: () => copyText(card.id) } }, "复制 id"))),
        el("a", { class: "btn btn--ghost btn--sm", href: `#/memory/${card.id}` }, "打开节点 →"));
      right.appendChild(el("div", { class: "section" }, el("header", {}, el("h2", {}, "选中卡片")), head));

      const body = el("div", { class: "recall-body" }, el("div", { class: "dim" }, "载入正文…"));
      const kv = el("dl", { class: "kv" });
      const addRow = (label, value) => {
        kv.appendChild(el("dt", {}, label));
        kv.appendChild(el("dd", {}, value instanceof Node ? value : String(value ?? "—")));
      };
      addRow("来源", viaLabel(card.via));
      addRow("宿主", "—");
      addRow("更新", "—");
      right.appendChild(el("div", { class: "section" },
        el("header", {}, el("h2", {}, "正文")),
        body,
        kv,
        el("div", { class: "scores" },
          scoreBar("词法", card.lexical ?? 0, 1),
          scoreBar("近因", card.recency ?? 0, 1),
          scoreBar("总分", card.score ?? 0, 1))));

      // The list response has no body and no host; fetch the node so the pane
      // shows the real thing rather than a placeholder that looks like data.
      void (async () => {
        try {
          const detail = await api.get(`/api/node/${card.id}`);
          if (seq !== detailSeq || card.id !== local.selected) return;
          const node = detail.node || {};
          clear(body);
          if (typeof node.body === "string" && node.body) body.appendChild(el("p", {}, node.body));
          else if (node.body != null) body.appendChild(jsonView(node.body));
          else body.appendChild(el("div", { class: "dim" }, "这条记录没有正文。"));
          const dd = kv.querySelectorAll("dd");
          if (dd[1]) dd[1].textContent = node.host || "—";
          if (dd[2]) dd[2].textContent = relTime(node.updated_at);
        } catch (error) {
          if (seq !== detailSeq) return;
          clear(body);
          body.appendChild(errorPanel(error, () => paintDetail()));
        }
      })();
    }

    paintRows();
    paintDetail();

    // 注入预览 keeps the page's promise — the exact text a host would receive —
    // so it stays, full width under the split instead of sharing the right pane
    // with the ranking detail.
    const tokens = data.tokens ?? 0;
    const budget = data.budget ?? local.budget;
    const meta = el("div", { class: "dim", attrs: { style: "font-size:12px;margin-bottom:8px;display:flex;gap:12px;flex-wrap:wrap" } },
      el("span", {}, `tokens ${tokens}/${budget}`),
      el("span", {}, `丢弃 ${data.dropped ?? 0} 张`),
      el("span", {}, data.anchor ? "含 persona 锚块" : "无 persona 锚块"),
      data.candidates_truncated ? el("span", { class: "pill pill--warn" }, "候选已截断") : null);
    const pre = el("pre", { class: "pre", attrs: { style: "max-height:460px" } }, data.text || "");
    const inject = el("div", { class: "section" },
      el("header", {},
        el("h2", {}, "注入预览"),
        el("span", { class: "count" }, "逐字来自 recall --json"),
        el("span", { class: "spacer" }),
        el("button", { class: "btn btn--sm", on: { click: () => copyText(data.text || "") } }, "复制")),
      meta,
      pre,
      el("p", { class: "faint", attrs: { style: "margin-top:8px;font-size:12px" } },
        "宿主插件会在这段文字外再加一层「不可信数据」边界；这里显示的是 recall 模块的真实输出。"));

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

    result.appendChild(el("div", { class: "split" }, left, right));
    result.appendChild(inject);
    result.appendChild(explainBox);
  }

  if (local.query) {
    await run();
  } else {
    result.appendChild(startPanel());
  }
  return () => {};

  // §5: an empty page is a composed surface, not centred prose floating in a
  // void. Three real queries teach the feature better than a paragraph about it.
  function startPanel() {
    const examples = [
      "DSH 插件改了配置之后要重启吗",
      "睡眠提案什么时候可以裁决",
      "人格的语气是怎么定的",
    ];
    return el("div", { class: "start-panel" },
      el("div", { class: "start-panel__head" },
        el("h2", { class: "title" }, "还没有查询"),
        el("div", { class: "dim" }, "召回是词法的：用你正在处理的问题原文去查，比关键词更容易命中。")),
      el("div", { class: "start-panel__label label" }, "试试这些"),
      el("div", { class: "start-panel__examples" },
        ...examples.map((text) => el("button", {
          class: "btn btn--sm start-panel__example",
          attrs: { type: "button" },
          on: {
            click: () => {
              queryInput.value = text;
              void run();
            },
          },
        }, text))));
  }
}
