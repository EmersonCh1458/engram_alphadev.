// Memory browser: filterable list + provenance detail. The only place where a
// user can read an episode and see why a node is allowed to exist.

import { api } from "../js/api.js";
import {
  clear, confirmDialog, copyText, debounce, el, emptyState, errorPanel,
  highlight, isReadOnly, jsonView, relTime, runOnce, shortId, statusPill, table,
  toast, typeLabel, typePill,
} from "../js/ui.js";

const PAGE = 40;

const local = { filters: {}, offset: 0, rows: [], selected: "" };

// The filter vocabulary is global (the server answers /api/facets from the
// store, not from the current query), so one fetch per console session is
// enough. Selecting a row used to refetch it on every click; the 刷新 button
// forces a fresh copy.
let facetsCache = null;
let facetsSeq = 0;
// Request generations. A slow response must never paint over a newer one: fast
// j/k steps or typing can resolve out of order, and the older answer wins the
// race otherwise.
let listSeq = 0;
let detailSeq = 0;

function filtersFrom(params) {
  return {
    q: params.q || "",
    type: params.type || "",
    status: params.status || "",
    host: params.host || "",
    active_only: params.active_only === "1",
  };
}

function queryString(filters, offset) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (key === "active_only") {
      if (value) search.set("active_only", "1");
      continue;
    }
    if (value) search.set(key, value);
  }
  if (offset) search.set("offset", String(offset));
  const text = search.toString();
  return text ? `?${text}` : "";
}

export async function render(root, ctx) {
  clear(root);
  // `viewCtx` is reassigned by update(): a selection change re-enters this view
  // without a re-render, and every deferred callback (row click, status action,
  // j/k) must then act on the newest route context instead of a stale one.
  let viewCtx = ctx;
  local.filters = filtersFrom(viewCtx.params);
  local.offset = Number(viewCtx.params.offset || 0) || 0;
  local.selected = viewCtx.id || "";
  let detailCache = null;

  const listPane = el("div", { class: "pane" });
  const detailPane = el("div", { class: "pane detail-pane" });
  const listBody = el("div");
  const pageInfo = el("span", { class: "dim" });

  const toolbar = el("div", { class: "toolbar" });
  const search = el("input", {
    class: "input",
    attrs: { type: "search", placeholder: "搜索标题/正文（≥3 字走 FTS）", "data-search": "" },
    value: local.filters.q,
  });
  search.addEventListener("input", debounce(() => {
    local.filters.q = search.value.trim();
    local.offset = 0;
    void loadList();
  }, 260));

  const typeSelect = el("select", { class: "select", attrs: { "aria-label": "按类型筛选" } },
    el("option", { value: "" }, "全部类型"));
  const statusSelect = el("select", { class: "select", attrs: { "aria-label": "按状态筛选" } },
    el("option", { value: "" }, "全部状态"));
  const hostSelect = el("select", { class: "select", attrs: { "aria-label": "按宿主筛选" } },
    el("option", { value: "" }, "全部宿主"));
  const activeOnly = el("input", { attrs: { type: "checkbox" } });
  activeOnly.checked = local.filters.active_only;
  const activeLabel = el("label", { class: "check" }, activeOnly, "隐藏失效节点");

  const selects = [[typeSelect, "type"], [statusSelect, "status"], [hostSelect, "host"]];
  for (const [select, key] of selects) {
    select.addEventListener("change", () => {
      local.filters[key] = select.value;
      local.offset = 0;
      void loadList();
    });
  }
  activeOnly.addEventListener("change", () => {
    local.filters.active_only = activeOnly.checked;
    local.offset = 0;
    void loadList();
  });

  toolbar.appendChild(el("span", { class: "search" }, search));
  toolbar.appendChild(typeSelect);
  toolbar.appendChild(statusSelect);
  toolbar.appendChild(hostSelect);
  toolbar.appendChild(activeLabel);
  toolbar.appendChild(el("span", { class: "grow" }));
  toolbar.appendChild(el("button", {
    class: "btn btn--ghost",
    // A manual refresh also re-reads the list: the facets are cached now, so
    // the button has to mean "give me current data" on its own.
    on: { click: () => { void refreshFacets({ force: true }).then(() => loadList()); } },
  }, "刷新"));

  const pager = el("div", { class: "toolbar", attrs: { style: "margin-top:8px" } });
  const prev = el("button", { class: "btn btn--sm", on: { click: () => { local.offset = Math.max(0, local.offset - PAGE); void loadList(); } } }, "上一页");
  const next = el("button", { class: "btn btn--sm", on: { click: () => { local.offset += PAGE; void loadList(); } } }, "下一页");
  pager.appendChild(prev);
  pager.appendChild(next);
  pager.appendChild(pageInfo);

  listPane.appendChild(toolbar);
  listPane.appendChild(listBody);
  listPane.appendChild(pager);
  const split = el("div", { class: "split" }, listPane, detailPane);
  root.appendChild(split);

  // Reuse the session-wide facet vocabulary unless a caller forces a refetch.
  async function refreshFacets({ force = false } = {}) {
    if (facetsCache && !force) {
      applyFacets(facetsCache);
      return;
    }
    const seq = ++facetsSeq;
    try {
      const data = await api.get("/api/facets");
      if (seq !== facetsSeq) return;
      facetsCache = data.facets || {};
      applyFacets(facetsCache);
    } catch {
      /* facets are a convenience; the list still works */
    }
  }

  function applyFacets(facets) {
    fill(typeSelect, facets.types || [], typeLabel, "全部类型");
    fill(statusSelect, facets.statuses || [], (value) => value, "全部状态");
    fill(hostSelect, facets.hosts || [], (value) => value, "全部宿主");
    syncControls();
  }

  // Mirror the URL-derived filters into the widgets. A select only adopts its
  // value back when it can represent the filter: a hand-edited URL may name a
  // type/host the facet list does not have yet, and a select without that
  // option reports "" — overwriting the filter with that "" would silently
  // change the query the user asked for.
  function syncControls() {
    for (const [select, key] of selects) {
      const value = local.filters[key] || "";
      select.value = value;
      if (select.value === value) local.filters[key] = value;
    }
    activeOnly.checked = Boolean(local.filters.active_only);
    search.value = local.filters.q;
  }

  function fill(select, values, label, placeholder) {
    const current = select.value;
    clear(select);
    select.appendChild(el("option", { value: "" }, placeholder));
    for (const value of values) {
      select.appendChild(el("option", { value }, label(value)));
    }
    select.value = values.includes(current) ? current : "";
  }

  // Highlight the rows without rebuilding the table: a selection change reuses
  // the mounted list, so its DOM (and the page's scroll offset) stays put.
  function paintSelection() {
    const trs = listBody.querySelectorAll("tbody tr[aria-selected]");
    let index = 0;
    for (const tr of trs) {
      const row = local.rows[index];
      index += 1;
      if (!row) continue;
      tr.setAttribute("aria-selected", String(row.id) === String(local.selected) ? "true" : "false");
    }
  }

  async function loadList() {
    const seq = ++listSeq;
    clear(listBody);
    listBody.appendChild(el("div", { class: "table-wrap" }, el("div", { class: "empty" }, "载入中…")));
    pageInfo.textContent = "";
    try {
      const data = await api.get("/api/nodes", {
        ...local.filters,
        active_only: local.filters.active_only ? "1" : "",
        limit: PAGE,
        offset: local.offset,
      });
      // A stale answer (older filter/page) must not replace a newer one.
      if (seq !== listSeq) return;
      if (viewCtx.isCurrent && !viewCtx.isCurrent()) return;
      local.rows = data.items || [];
      renderList(data);
      syncHash();
    } catch (error) {
      if (seq !== listSeq) return;
      clear(listBody);
      listBody.appendChild(errorPanel(error, () => loadList()));
    }
  }

  function renderList(data) {
    clear(listBody);
    if (!local.rows.length) {
      const hasFilters = Object.values(local.filters).some(Boolean);
      listBody.appendChild(emptyState({
        title: hasFilters ? "没有匹配的记忆" : "还没有记忆",
        hint: hasFilters
          ? "换一个筛选条件，或清空搜索词。"
          : "从一次已完成的会话导出第一张经验卡：",
        command: "python -m engram capture --session <session-id> --host dsh",
      }));
      prev.disabled = local.offset <= 0;
      next.disabled = true;
      return;
    }
    const rows = local.rows.map((row) => ({ ...row, _key: row.id }));
    listBody.appendChild(table({
      label: "记忆列表",
      columns: [
        { key: "type", label: "类型", render: (row) => typePill(row.type) },
        { key: "status", label: "状态", render: (row) => statusPill(row.status) },
        {
          key: "title", label: "标题",
          render: (row) => el("span", { attrs: { title: row.title || row.id } }, row.title || row.id),
        },
        { key: "host", label: "宿主", render: (row) => el("span", { class: "mono dim" }, row.host || "—") },
        { key: "updated_at", label: "更新", render: (row) => el("span", { class: "nowrap dim", attrs: { title: row.updated_at || "" } }, relTime(row.updated_at)) },
      ],
      rows,
      rowKey: (row) => row._key,
      selectedKey: local.selected,
      onRowClick: (row) => viewCtx.navigate(`#/memory/${row.id}${queryString(local.filters, local.offset)}`),
    }));
    prev.disabled = local.offset <= 0;
    next.disabled = !data.has_more;
    const shown = local.offset + 1;
    const last = local.offset + local.rows.length;
    pageInfo.textContent = data.total !== undefined
      ? `第 ${shown}–${last} 条，共 ${data.total} 条${data.mode === "search" ? "（搜索上限 200）" : ""}`
      : `第 ${shown}–${last} 条${data.has_more ? "，还有更多" : ""}`;
  }

  function syncHash() {
    // A stale view must not rewrite the address bar after the user navigated.
    if (viewCtx.isCurrent && !viewCtx.isCurrent()) return;
    const target = `#/memory${local.selected ? `/${local.selected}` : ""}${queryString(local.filters, local.offset)}`;
    history.replaceState(null, "", target);
  }

  // -- detail --------------------------------------------------------------
  async function loadDetail(nodeId) {
    const seq = ++detailSeq;
    clear(detailPane);
    detailPane.appendChild(el("div", { class: "empty" }, "载入中…"));
    try {
      const detail = await api.get(`/api/node/${nodeId}`);
      // j/k can queue several details; only the newest answer may paint. The
      // selection check covers a navigation that already moved on.
      if (seq !== detailSeq || String(nodeId) !== String(local.selected)) return;
      if (viewCtx.isCurrent && !viewCtx.isCurrent()) return;
      detailCache = { id: nodeId, detail };
      renderDetail(detail);
    } catch (error) {
      if (seq !== detailSeq) return;
      clear(detailPane);
      detailPane.appendChild(errorPanel(error, () => loadDetail(nodeId)));
    }
  }

  function renderDetail(detail) {
    clear(detailPane);
    const node = detail.node;
    const head = el("div", { class: "detail-head" },
      el("div", { class: "grow" },
        el("h2", {}, node.title || node.id),
        el("div", { class: "ids" },
          typePill(node.type),
          statusPill(node.status),
          el("span", { class: "mono faint" }, node.id),
          el("button", { class: "btn btn--ghost btn--sm", on: { click: () => copyText(node.id) } }, "复制 id"))),
      el("button", { class: "btn btn--ghost btn--sm", on: { click: () => viewCtx.navigate(`#/memory${queryString(local.filters, local.offset)}`) } }, "关闭"));
    detailPane.appendChild(head);

    const kv = el("dl", { class: "kv" });
    const addRow = (label, value) => {
      kv.appendChild(el("dt", {}, label));
      kv.appendChild(el("dd", {}, value instanceof Node ? value : String(value ?? "—")));
    };
    addRow("宿主", node.host || "—");
    addRow("项目", node.project || "—");
    addRow("范围", node.scope || "—");
    addRow("创建", relTime(node.created_at));
    addRow("更新", relTime(node.updated_at));
    if (node.content_hash) addRow("内容哈希", el("span", { class: "mono" }, node.content_hash));
    detailPane.appendChild(kv);

    if (detail.allowed_statuses?.length) {
      detailPane.appendChild(buildStatusActions(node, detail.allowed_statuses));
    }

    detailPane.appendChild(el("div", { class: "section" }, el("header", {}, el("h2", {}, "正文")),
      renderBody(node.body)));

    const evidence = detail.evidence || [];
    const evidenceSection = el("div", { class: "section" });
    evidenceSection.appendChild(el("header", {}, el("h2", {}, "证据"), el("span", { class: "count" }, `${evidence.length} 条`)));
    if (!evidence.length) {
      evidenceSection.appendChild(el("div", { class: "dim" }, "这条没有证据（只能以 draft 状态存在）。"));
    }
    for (const item of evidence) {
      evidenceSection.appendChild(el("div", { class: "evidence-item" },
        el("span", { class: "grow q" }, item.quote),
        el("button", {
          class: "btn btn--sm",
          on: { click: () => openEpisode(item.episode_id, item.quote) },
        }, shortId(item.episode_id))));
    }
    detailPane.appendChild(evidenceSection);

    const edges = el("div", { class: "two-col" });
    edges.appendChild(edgeList("出边", detail.edges_out || []));
    edges.appendChild(edgeList("入边", detail.edges_in || []));
    detailPane.appendChild(el("div", { class: "section" }, el("header", {}, el("h2", {}, "边")), edges));

    if (node.type === "persona" && detail.persona) {
      detailPane.appendChild(el("div", { class: "section" },
        el("header", {}, el("h2", {}, "人格版本"), el("span", { class: "count" }, `${detail.persona.versions.length}`)),
        table({
          label: "人格版本",
          columns: [
            { key: "version", label: "版本", align: "right" },
            { key: "mode", label: "模式" },
            { key: "hash", label: "hash", render: (row) => el("span", { class: "mono" }, String(row.hash).slice(0, 12)) },
            { key: "created_at", label: "创建", render: (row) => relTime(row.created_at) },
          ],
          rows: detail.persona.versions,
          rowKey: (row) => `${row.version}-${row.hash}`,
        })));
    }
  }

  function renderBody(body) {
    if (!body || typeof body !== "object") return el("div", { class: "dim" }, "—");
    const entries = Object.entries(body);
    if (!entries.length) return el("div", { class: "dim" }, "空正文");
    const dl = el("dl", { class: "kv" });
    for (const [key, value] of entries) {
      dl.appendChild(el("dt", {}, key));
      if (Array.isArray(value)) {
        dl.appendChild(el("dd", {}, value.length
          ? value.map((item) => el("span", { class: "tag", attrs: { style: "margin-right:4px" } }, typeof item === "string" ? item : JSON.stringify(item)))
          : "—"));
      } else if (value && typeof value === "object") {
        dl.appendChild(el("dd", {}, jsonView(value)));
      } else {
        dl.appendChild(el("dd", {}, String(value ?? "—")));
      }
    }
    return dl;
  }

  function buildStatusActions(node, allowed) {
    const select = el("select", { class: "select", attrs: { "aria-label": "目标状态" } },
      ...allowed.map((status) => el("option", { value: status }, status)));
    select.value = node.status;
    const reason = el("input", { class: "input", attrs: { placeholder: "变更原因（置为 expired 时必填）", style: "max-width:260px" } });
    const apply = el("button", { class: "btn" }, "改状态");
    apply.addEventListener("click", async () => {
      if (select.value === node.status) { toast("状态没有变化"); return; }
      apply.disabled = true;
      try {
        await api.post(`/api/node/${node.id}/status`, { status: select.value, reason: reason.value.trim() });
        toast(`已置为 ${select.value}`, "ok");
        // A status change can add a vocabulary value the cached facets lack.
        await refreshFacets({ force: true });
        await loadDetail(node.id);
        await loadList();
        viewCtx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      } finally {
        apply.disabled = false;
      }
    });

    const forget = el("button", { class: "btn btn--danger" }, "遗忘…");
    forget.addEventListener("click", () => void runOnce(forget, async () => {
      try {
        // Preview first: the server refuses unconfirmed forgets, so nothing is
        // written until the person actually says yes.
        const preview = await api.post(`/api/node/${node.id}/forget`, { purge: false, confirm: false });
        const impact = preview.impact || {};
        const neighbours = (impact.neighbours_affected || []).slice(0, 6).join("、");
        const ok = await confirmDialog({
          title: "让这条记忆停止被使用？",
          message: `软遗忘会把它从检索里隐藏，但保留节点与证据（${impact.evidence ?? 0} 条）。${neighbours ? ` 受影响的其它节点：${neighbours}。` : ""}`,
          confirmLabel: "软遗忘",
          danger: true,
        });
        if (!ok) return;
        await api.post(`/api/node/${node.id}/forget`, { purge: false, confirm: true, reason: "console forget" });
        toast("已遗忘（节点保留，检索隐藏）", "ok");
        await refreshFacets({ force: true });
        await loadDetail(node.id);
        await loadList();
        viewCtx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    }));

    const purge = el("button", { class: "btn btn--danger" }, "彻底删除…");
    purge.addEventListener("click", () => void runOnce(purge, async () => {
      try {
        const preview = await api.post(`/api/node/${node.id}/forget`, { purge: true, confirm: false });
        const impact = preview.impact || {};
        const ok = await confirmDialog({
          title: "彻底删除这一条？",
          message: `将删除节点、它的 ${impact.evidence ?? 0} 条证据引用、${impact.edges_in ?? 0} 条入边与 ${impact.edges_out ?? 0} 条出边；episode 原文保留。此操作不可撤销。`,
          confirmLabel: "彻底删除",
          danger: true,
        });
        if (!ok) return;
        await api.post(`/api/node/${node.id}/forget`, { purge: true, confirm: true, reason: "console purge" });
        toast("已彻底删除", "ok");
        // The row is gone: the mounted list would otherwise keep it, because a
        // same-filter navigation is no longer allowed to refetch the nodes.
        local.selected = "";
        detailCache = null;
        await refreshFacets({ force: true });
        await loadList();
        viewCtx.navigate(`#/memory${queryString(local.filters, local.offset)}`);
        viewCtx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    }));

    const readOnly = isReadOnly(viewCtx.state);
    if (readOnly) {
      for (const control of [select, reason, apply, forget, purge]) control.disabled = true;
    }
    return el("div", { class: "actions" },
      select, reason, apply,
      el("span", { class: "grow" }),
      readOnly ? el("span", { class: "pill pill--warn" }, "只读模式") : null,
      forget, purge);
  }

  function edgeList(title, edges) {
    const box = el("div", {});
    box.appendChild(el("div", { class: "dim", attrs: { style: "margin-bottom:4px" } }, `${title} · ${edges.length}`));
    if (!edges.length) {
      box.appendChild(el("div", { class: "faint" }, "—"));
      return box;
    }
    const list = el("div", { class: "rows" });
    for (const edge of edges) {
      const otherId = edge.direction === "in" ? edge.src : edge.dst;
      list.appendChild(el("div", {
        class: "row-item",
        on: { click: () => viewCtx.navigate(`#/memory/${otherId}`) },
      },
        el("span", { class: "tag" }, edge.relation || edge.rel),
        el("span", { class: "grow mono" }, otherId || "—")));
    }
    box.appendChild(list);
    return box;
  }

  // -- episode dialog ------------------------------------------------------
  async function openEpisode(episodeId, quote) {
    const dialog = el("dialog", { attrs: { "aria-label": "episode 原文" } });
    const close = () => { dialog.close(); dialog.remove(); };
    dialog.appendChild(el("div", { class: "dialog-head" },
      el("h2", {}, `episode ${shortId(episodeId)}`),
      el("span", { class: "pill pill--muted" }, "不可变原文"),
      el("span", { class: "spacer" }),
      el("button", { class: "btn btn--sm", on: { click: close } }, "关闭")));
    const body = el("div", { class: "dialog-body" }, el("div", { class: "dim" }, "载入中…"));
    dialog.appendChild(body);
    dialog.appendChild(el("div", { class: "dialog-foot" },
      el("button", { class: "btn btn--ghost", on: { click: () => copyText(episodeId) } }, "复制 episode id"),
      el("button", { class: "btn", on: { click: close } }, "关闭")));
    document.body.appendChild(dialog);
    dialog.showModal();
    dialog.addEventListener("close", () => dialog.remove());
    try {
      const data = await api.get(`/api/episode/${encodeURIComponent(episodeId)}`, { quote });
      clear(body);
      body.appendChild(el("div", { class: "dim", attrs: { style: "margin-bottom:8px" } },
        `${data.total_lines} 行${data.truncated ? ` · 只显示匹配附近 ${data.lines.length} 行` : ""}${data.hit ? " · 命中引文已高亮" : ""}`));
      for (const line of data.lines) {
        const text = typeof line.value === "object" ? JSON.stringify(line.value, null, 2) : String(line.value);
        body.appendChild(el("div", { class: "evidence-item" },
          el("span", { class: "mono faint", attrs: { style: "min-width:48px" } }, String(line.n).padStart(3, "0")),
          el("div", { class: "quote", attrs: { style: "flex:1" } }, data.hit ? highlight(text, quote) : text)));
      }
    } catch (error) {
      clear(body);
      body.appendChild(errorPanel(error));
    }
  }

  // -- keyboard ------------------------------------------------------------
  const onKey = (event) => {
    // j/k only steer the list when the page itself owns the keyboard. A modal
    // dialog or a focused field must keep its own keys.
    if (document.querySelector("dialog[open]")) return;
    if (event.target instanceof HTMLElement && event.target.closest("dialog, input, textarea, select")) return;
    if (event.key !== "j" && event.key !== "k") return;
    if (!local.rows.length) return;
    event.preventDefault();
    const index = local.rows.findIndex((row) => row.id === local.selected);
    const next = event.key === "j" ? Math.min(local.rows.length - 1, index + 1) : Math.max(0, index - 1);
    const row = local.rows[index < 0 && event.key === "k" ? 0 : next];
    if (row) viewCtx.navigate(`#/memory/${row.id}${queryString(local.filters, local.offset)}`);
  };
  window.addEventListener("keydown", onKey);
  const teardown = () => {
    window.removeEventListener("keydown", onKey);
    // Bump both generations so a response still in flight cannot paint into a
    // view that is already gone.
    listSeq += 1;
    detailSeq += 1;
    facetsSeq += 1;
  };
  root.dataset.cleanup = "memory";

  // -- in-place update -----------------------------------------------------
  // The shell calls update() instead of render() when only the locator changed
  // (a row click, j/k, the close button). The list panel stays mounted, so a
  // selection change neither refetches facets nor nodes and keeps the page's
  // scroll offset; only a filter/offset change reloads the list, and only a new
  // id fetches a new detail.
  async function update(nextCtx) {
    if (!nextCtx.isCurrent || !nextCtx.isCurrent()) return;
    viewCtx = nextCtx;
    const nextFilters = filtersFrom(nextCtx.params);
    const nextOffset = Number(nextCtx.params.offset || 0) || 0;
    const nextSelected = nextCtx.id || "";
    const previousKey = queryString(local.filters, local.offset);
    const nextKey = queryString(nextFilters, nextOffset);
    const previousSelected = local.selected;

    local.filters = nextFilters;
    local.offset = nextOffset;
    local.selected = nextSelected;
    syncControls();

    if (nextKey !== previousKey) {
      // The URL named different filters: refill from the cached vocabulary
      // (a fetch only happens on the first paint or the 刷新 button) and reload.
      await refreshFacets();
      await loadList();
    } else {
      paintSelection();
    }

    if (!nextSelected) {
      detailCache = null;
      detailSeq += 1;
      clear(detailPane);
      return;
    }
    if (nextSelected !== previousSelected || !detailCache || detailCache.id !== nextSelected) {
      await loadDetail(nextSelected);
      return;
    }
    // Same node, new route context: repaint from the cached payload so the
    // write controls re-snapshot the (possibly flipped) read-only state without
    // a second round trip.
    renderDetail(detailCache.detail);
  }

  // -- boot ----------------------------------------------------------------
  await refreshFacets();
  await loadList();
  if (local.selected) await loadDetail(local.selected);
  return { teardown, update };
}
