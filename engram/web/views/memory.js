// Memory browser: a virtualised spine list plus a provenance inspector. The
// only place where a user can read an episode and see why a node may exist.

import { api } from "../js/api.js";
import {
  clear, confirmDialog, copyText, debounce, disableAll, el, emptyState, errorPanel,
  guardCurrent, highlight, isReadOnly, jsonView, relTime, runAction, runOnce, shortId,
  statusBadge, table, toast, typeLabel, typePill,
} from "../js/ui.js";

// PAGE is the fetch unit, not the page size on screen: the spine is one
// continuous 38px-row window (§6 记忆), so a "page" is only how many rows one
// request brings back.
const PAGE = 40;
const ROW_H = 38;
const OVERSCAN = 8;
const POOL = 60;
const SELECTION_HASH_DELAY = 150;
// The core caps a single /api/nodes page window; the spine states the cap in
// its footer instead of repeating the number at the call site.
const SEARCH_CAP = 200;

const local = { filters: {}, selected: "", offset: 0 };

// One fetch per console session is enough for the filter vocabulary; 刷新 asks
// for a fresh copy.
let facetsCache = null;
let facetsSeq = 0;
// Request generations. A slow answer must never paint over a newer one.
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

// Minimal SVG helper: el() builds HTML nodes only, and the trace map is real
// SVG. Every attribute goes through setAttribute, so nothing is parsed as HTML.
const SVG_NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    node.setAttribute(key, String(value));
  }
  for (const child of children) if (child) node.appendChild(child);
  return node;
}

export async function render(root, ctx) {
  clear(root);
  // `viewCtx` is reassigned by update(): a selection change re-enters this view
  // without a re-render, and every deferred callback must act on the newest
  // route context instead of a stale one.
  let viewCtx = ctx;
  local.filters = filtersFrom(viewCtx.params);
  local.offset = Number(viewCtx.params.offset || 0) || 0;
  local.selected = viewCtx.id || "";
  let detailCache = null;

  // -- spine state ---------------------------------------------------------
  const pageCache = new Map();
  const pagePending = new Set();
  let total = 0;
  let cursor = 0;
  let pool = [];
  let viewport = null;
  let spacer = null;
  let frame = 0;
  let hashTimer = 0;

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

  const foot = el("div", { class: "spine-foot" }, pageInfo);
  listPane.appendChild(toolbar);
  listPane.appendChild(listBody);
  listPane.appendChild(foot);
  const split = el("div", { class: "split split--spine" }, listPane, detailPane);
  root.appendChild(split);

  // The inspector is part of the first-screen composition: it takes its rail
  // width from the start and explains itself instead of waiting as a blank
  // column until something is selected.
  function renderDetailEmpty() {
    detailSeq += 1;
    detailCache = null;
    clear(detailPane);
    detailPane.classList.add("is-empty");
    detailPane.appendChild(el("div", { class: "detail-empty" }, emptyState({
      icon: "i-layers",
      title: "未选中记忆",
      hint: "点一行，或按 j / k 在列表里移动；选中后这里显示正文、证据与连接。",
    })));
  }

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

  // -- virtual spine -------------------------------------------------------
  function rowAt(index) {
    const page = Math.floor(index / PAGE);
    const rows = pageCache.get(page);
    if (!rows) return null;
    return rows[index - page * PAGE] || null;
  }

  function requestPage(page) {
    if (page < 0 || pageCache.has(page) || pagePending.has(page)) return;
    if (total && page * PAGE >= total) return;
    const seq = listSeq;
    pagePending.add(page);
    void api.get("/api/nodes", {
      ...local.filters,
      active_only: local.filters.active_only ? "1" : "",
      limit: PAGE,
      offset: page * PAGE,
    }).then((data) => {
      pagePending.delete(page);
      if (seq !== listSeq) return;
      const items = data.items || [];
      pageCache.set(page, items);
      if (typeof data.total === "number") total = data.total;
      else if (!data.has_more) total = Math.min(total || Infinity, page * PAGE + items.length) || (page * PAGE + items.length);
      else total = Math.max(total, page * PAGE + items.length + PAGE);
      viewport?.setAttribute("aria-rowcount", String(total));
      if (spacer) spacer.style.height = `${total * ROW_H}px`;
      renderWindow();
    }).catch((error) => {
      pagePending.delete(page);
      if (seq !== listSeq) return;
      // A page that fails leaves a gap; say so inline instead of a toast (§7).
      clear(listBody);
      listBody.appendChild(errorPanel(error, () => { void loadList(); }));
    });
  }

  // ensure(i) fetches the page holding row i and prefetches ±1 page so a slow
  // j/k ramp does not stall on the next boundary.
  function ensure(index) {
    if (!Number.isFinite(index) || index < 0) return;
    const page = Math.floor(index / PAGE);
    requestPage(page);
    requestPage(page - 1);
    requestPage(page + 1);
  }

  function pixelOffset() {
    if (!viewport || !spacer) return 0;
    return Math.max(0, viewport.getBoundingClientRect().top - spacer.getBoundingClientRect().top);
  }

  function buildSpine() {
    clear(listBody);
    pool = [];
    viewport = el("div", {
      class: "spine",
      attrs: {
        role: "grid",
        "aria-label": "记忆列表",
        "aria-rowcount": String(total),
        "aria-multiselectable": "false",
      },
    });
    spacer = el("div", { class: "spine-spacer", attrs: { role: "rowgroup" } });
    spacer.style.height = `${total * ROW_H}px`;
    for (let i = 0; i < POOL; i += 1) {
      const typeCell = el("span", { class: "spine-cell spine-cell__type", attrs: { role: "gridcell" } });
      const titleCell = el("span", { class: "spine-cell spine-cell__title", attrs: { role: "gridcell" } });
      const metaCell = el("span", { class: "spine-cell spine-cell__meta", attrs: { role: "gridcell" } });
      const row = el("div", {
        class: "spine-row",
        attrs: { role: "row", tabindex: "-1", "aria-selected": "false" },
      }, typeCell, titleCell, metaCell);
      row.addEventListener("click", () => {
        const index = Number(row.dataset.index);
        if (Number.isFinite(index)) selectRow(index);
      });
      pool.push({ row, typeCell, titleCell, metaCell, index: -1 });
      spacer.appendChild(row);
    }
    viewport.appendChild(spacer);
    viewport.addEventListener("scroll", () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        renderWindow();
      });
    });
    listBody.appendChild(viewport);
  }

  function paintSelection() {
    // Selection is painted in place: recycling rows must not move the scroll
    // window (§6 记忆 — selection keeps its position).
    for (const slot of pool) {
      const on = String(slot.row.dataset.id || "") === String(local.selected);
      slot.row.setAttribute("aria-selected", on ? "true" : "false");
      slot.row.tabIndex = slot.index === cursor ? 0 : -1;
    }
  }

  function bindRow(slot, index, row) {
    if (slot.index !== index || slot.row.dataset.id !== String(row.id)) {
      slot.index = index;
      slot.row.dataset.index = String(index);
      slot.row.dataset.id = String(row.id);
      slot.row.setAttribute("aria-rowindex", String(index + 1));
      slot.row.style.transform = `translateY(${index * ROW_H}px)`;
      clear(slot.typeCell);
      slot.typeCell.appendChild(typePill(row.type));
      clear(slot.titleCell);
      slot.titleCell.appendChild(el("span", { attrs: { title: row.title || row.id } }, row.title || row.id));
      clear(slot.metaCell);
      slot.metaCell.appendChild(statusBadge(row.status));
      slot.metaCell.appendChild(el("span", { class: "mono dim" }, row.host || "—"));
      slot.metaCell.appendChild(el("span", { class: "dim nowrap" }, relTime(row.updated_at)));
    }
    const on = String(row.id) === String(local.selected);
    slot.row.setAttribute("aria-selected", on ? "true" : "false");
    slot.row.tabIndex = index === cursor ? 0 : -1;
  }

  function renderWindow() {
    if (!viewport || !spacer) return;
    const height = viewport.clientHeight || 400;
    const top = pixelOffset();
    const first = Math.max(0, Math.floor(top / ROW_H) - OVERSCAN);
    const visible = Math.ceil(height / ROW_H) + OVERSCAN * 2;
    const last = Math.min(total, first + visible);
    ensure(first);
    ensure(Math.max(0, last - 1));
    let used = 0;
    for (let index = first; index < last && used < pool.length; index += 1) {
      const row = rowAt(index);
      if (!row) break;
      bindRow(pool[used], index, row);
      used += 1;
    }
    for (let i = used; i < pool.length; i += 1) {
      const slot = pool[i];
      slot.index = -1;
      slot.row.dataset.index = "";
      slot.row.dataset.id = "";
      slot.row.style.transform = "translateY(-1000px)";
      slot.row.setAttribute("aria-selected", "false");
      slot.row.tabIndex = -1;
    }
    pageInfo.textContent = total
      ? `${total} 条 · 第 ${first + 1}–${last} 行在窗口内${local.filters.q ? `（搜索上限 ${SEARCH_CAP}）` : ""}`
      : "";
  }

  function scrollCursorIntoView() {
    if (!viewport) return;
    const top = pixelOffset();
    const height = viewport.clientHeight || 400;
    const y = cursor * ROW_H;
    if (y < top) viewport.scrollTo({ top: y });
    else if (y + ROW_H > top + height) viewport.scrollTo({ top: y + ROW_H * 3 - height });
  }

  async function loadList() {
    const seq = ++listSeq;
    pageCache.clear();
    pagePending.clear();
    total = 0;
    cursor = 0;
    clear(listBody);
    listBody.appendChild(el("div", { class: "table-wrap" }, el("div", { class: "empty" }, "载入中…")));
    pageInfo.textContent = "";
    try {
      const data = await api.get("/api/nodes", {
        ...local.filters,
        active_only: local.filters.active_only ? "1" : "",
        limit: PAGE,
        offset: 0,
      });
      // A stale answer (older filter) must not replace a newer one.
      if (seq !== listSeq) return;
      if (!guardCurrent(viewCtx)) return;
      const items = data.items || [];
      total = typeof data.total === "number"
        ? data.total
        : items.length + (data.has_more ? PAGE : 0);
      pageCache.set(0, items);
      if (!total) {
        renderEmpty();
        return;
      }
      buildSpine();
      renderWindow();
      const selectedRow = local.selected ? rowAt(cursor) : null;
      if (selectedRow) paintSelection();
      else paintSelection();
    } catch (error) {
      if (seq !== listSeq) return;
      clear(listBody);
      listBody.appendChild(errorPanel(error, () => loadList()));
    }
  }

  function renderEmpty() {
    clear(listBody);
    const hasFilters = Object.values(local.filters).some(Boolean);
    listBody.appendChild(emptyState({
      title: hasFilters ? "没有匹配的记忆" : "还没有记忆",
      hint: hasFilters
        ? "换一个筛选条件，或清空搜索词。"
        : "从一次已完成的会话导出第一张经验卡：",
      command: "python -m engram capture --session <session-id> --host dsh",
    }));
    pageInfo.textContent = "";
  }

  async function selectRow(index) {
    cursor = index;
    const row = rowAt(index);
    if (!row) {
      ensure(index);
      return;
    }
    local.selected = row.id;
    paintSelection();
    scrollCursorIntoView();
    scheduleHash();
    await loadDetail(row.id);
  }

  // The address bar is written with replaceState only (j/k is not history), and
  // only the offset belonging to another fetch page is spelled out — that is
  // the one case where the URL would reload the wrong window.
  function scheduleHash() {
    window.clearTimeout(hashTimer);
    hashTimer = window.setTimeout(() => {
      hashTimer = 0;
      syncHash();
    }, SELECTION_HASH_DELAY);
  }

  function syncHash() {
    // A stale view must not rewrite the address bar after the user navigated.
    if (viewCtx.isCurrent && !viewCtx.isCurrent()) return;
    if (!local.selected) return;
    const page = Math.floor(cursor / PAGE) * PAGE;
    const target = `#/memory/${local.selected}${queryString(local.filters, page)}`;
    history.replaceState(null, "", target);
  }

  // -- detail --------------------------------------------------------------
  async function loadDetail(nodeId) {
    const seq = ++detailSeq;
    clear(detailPane);
    detailPane.classList.remove("is-empty");
    detailPane.appendChild(el("div", { class: "empty" }, "载入中…"));
    try {
      const detail = await api.get(`/api/node/${nodeId}`);
      // j/k can queue several details; only the newest answer may paint.
      if (seq !== detailSeq || String(nodeId) !== String(local.selected)) return;
      if (!guardCurrent(viewCtx)) return;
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
    detailPane.classList.remove("is-empty");
    const node = detail.node;
    const head = el("div", { class: "detail-head" },
      el("div", { class: "grow" },
        el("h2", {}, node.title || node.id),
        el("div", { class: "ids" },
          typePill(node.type),
          statusBadge(node.status),
          el("span", { class: "mono faint" }, node.id),
          el("button", { class: "btn btn--ghost btn--sm", on: { click: () => copyText(node.id) } }, "复制 id"))),
      el("button", { class: "btn btn--ghost btn--sm", on: { click: () => closeDetail() } }, "关闭"));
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

    detailPane.appendChild(traceSection(detail));

    detailPane.appendChild(el("div", { class: "section" }, el("header", {}, el("h2", {}, "正文")),
      renderBody(node.body)));

    const evidence = detail.evidence || [];
    const evidenceSection = el("div", { class: "section" });
    evidenceSection.appendChild(el("header", {},
      el("h2", {}, "证据"),
      el("span", { class: "count" }, `${evidence.length} 条`),
      el("span", { class: "spacer" }),
      evidence.length ? el("span", { class: "dim" }, "Enter 打开首条") : null));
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

    // The raw payload is the escape hatch when a field is missing from the
    // pretty view: keep it collapsed so it never crowds the inspector.
    detailPane.appendChild(el("details", { class: "advanced raw-json" },
      el("summary", {}, "原始 JSON"),
      el("div", { class: "raw-json__body" }, jsonView(detail))));
  }

  // -- trace map (§6 记忆 / §6.107-111) ------------------------------------
  // 218px tall, centre = this node, inner ring = evidence (gold dashed), outer
  // ring = 1-hop neighbours (moss solid). Edges only leave the centre: this is
  // a local trace, not a star map of the whole store.
  function traceSection(detail) {
    const node = detail.node;
    const evidence = (detail.evidence || []).slice(0, 8);
    const peers = [];
    for (const edge of [...(detail.edges_out || []), ...(detail.edges_in || [])]) {
      const other = (edge.direction || "out") === "in" ? edge.src : edge.dst;
      if (!other || other === node.id) continue;
      if (peers.some((peer) => peer.id === other)) continue;
      peers.push({ id: other, relation: edge.relation || edge.rel || "" });
    }
    const room = Math.max(0, 15 - evidence.length);
    const shownPeers = peers.slice(0, Math.min(room, 12));

    const section = el("div", { class: "section trace" });
    section.appendChild(el("header", {},
      el("h2", {}, "Trace Map"),
      el("span", { class: "count" }, `${evidence.length} 证据 · ${peers.length} 邻居`),
      el("span", { class: "spacer" }),
      shownPeers.length < peers.length
        ? el("span", { class: "dim" }, `只画前 ${shownPeers.length} 个邻居`)
        : null));

    const width = 320;
    const height = 218;
    const pad = 26;
    const halfW = Math.max(40, width / 2 - pad);
    const r1 = halfW * 0.30;
    const r2 = halfW * 0.44;
    const cx = width / 2;
    const cy = height / 2;

    const frameSvg = svgEl("svg", {
      class: "trace-svg",
      viewBox: `0 0 ${width} ${height}`,
      role: "img",
      "aria-label": `Trace Map：${evidence.length} 条证据，${peers.length} 个邻居`,
      height: String(height),
      preserveAspectRatio: "xMidYMid meet",
    });
    const layer = svgEl("g", { class: "trace-layer" });

    if (!evidence.length && !shownPeers.length) {
      frameSvg.appendChild(svgEl("circle", { class: "trace-center__ring", cx, cy, r: 9 }));
      frameSvg.appendChild(svgEl("text", {
        class: "trace-empty", x: cx, y: cy + 34, "text-anchor": "middle",
      }, document.createTextNode(`0 stored connections · ${(detail.evidence || []).length} 条证据`)));
    }

    // Pixel-based label fitting: measure in the page font, then trim.
    const measure = document.createElement("canvas").getContext("2d");
    const fontFamily = window.getComputedStyle(document.body).fontFamily || "sans-serif";
    measure.font = `12px ${fontFamily}`;
    const fit = (text, maxWidth) => {
      let value = String(text || "");
      if (measure.measureText(value).width <= maxWidth) return value;
      while (value.length > 1 && measure.measureText(`${value}…`).width > maxWidth) {
        value = value.slice(0, -1);
      }
      return `${value}…`;
    };
    const labelMax = Math.max(60, width / 2 - 34);

    const place = (index, count, radius) => {
      const angle = -Math.PI / 2 + (index * 2 * Math.PI) / Math.max(count, 1);
      return { x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius };
    };

    evidence.forEach((item, index) => {
      const point = place(index, Math.max(evidence.length, 3), r1);
      layer.appendChild(svgEl("line", {
        class: "trace-edge trace-edge--evidence",
        x1: cx, y1: cy, x2: point.x, y2: point.y,
      }));
      layer.appendChild(svgEl("circle", { class: "trace-node trace-node--evidence", cx: point.x, cy: point.y, r: 4.5 }));
      const label = fit(item.quote || item.episode_id || "证据", labelMax);
      layer.appendChild(svgEl("text", {
        class: "trace-label",
        x: Math.min(width - 6, Math.max(6, point.x)),
        y: point.y + (point.y > cy ? 16 : -10),
        "text-anchor": "middle",
      }, document.createTextNode(label)));
    });

    shownPeers.forEach((peer, index) => {
      const point = place(index, Math.max(shownPeers.length, 3), r2);
      layer.appendChild(svgEl("line", {
        class: "trace-edge trace-edge--peer",
        x1: cx, y1: cy, x2: point.x, y2: point.y,
      }));
      layer.appendChild(svgEl("circle", { class: "trace-node trace-node--peer", cx: point.x, cy: point.y, r: 4 }));
      layer.appendChild(svgEl("text", {
        class: "trace-label",
        x: Math.min(width - 6, Math.max(6, point.x)),
        y: point.y + (point.y > cy ? 16 : -10),
        "text-anchor": "middle",
      }, document.createTextNode(fit(shortId(peer.id, 10), labelMax))));
    });

    layer.appendChild(svgEl("circle", { class: "trace-center__ring", cx, cy, r: 9 }));
    layer.appendChild(svgEl("circle", { class: "trace-node trace-node--center", cx, cy, r: 6 }));
    layer.appendChild(svgEl("text", {
      class: "trace-label trace-label--center",
      x: cx, y: Math.min(height - 6, cy + 26), "text-anchor": "middle",
    }, document.createTextNode(fit(node.title || shortId(node.id, 12), labelMax * 1.4))));

    frameSvg.appendChild(layer);
    const wrap = el("div", { class: "trace-wrap" }, frameSvg);
    section.appendChild(wrap);
    // Replay the 180ms fade whenever the node or its edges changed.
    window.requestAnimationFrame(() => {
      layer.classList.remove("trace-in");
      void layer.getBoundingClientRect();
      layer.classList.add("trace-in");
    });
    return section;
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
    const apply = el("button", { class: "btn", attrs: { "data-write": "" } }, "改状态");
    apply.addEventListener("click", async () => {
      if (select.value === node.status) { toast("状态没有变化"); return; }
      // One write pipeline (§7): run the call, report the outcome, then refresh
      // the three surfaces that read it. runOnce owns the busy state.
      void runOnce(apply, () => runAction({
        do: () => api.post(`/api/node/${node.id}/status`, {
          status: select.value, reason: reason.value.trim(),
        }),
        ok: () => toast(`已置为 ${select.value}`, "ok"),
        err: (error) => toast(error.message, "bad"),
        refresh: async () => {
          await refreshFacets({ force: true });
          await loadDetail(node.id);
          await loadList();
          viewCtx.refreshStatus();
        },
      }));
    });

    const forget = el("button", { class: "btn btn--danger", attrs: { "data-write": "" } }, "遗忘…");
    forget.addEventListener("click", () => void runOnce(forget, () => runAction({
      do: async () => {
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
        if (!ok) return null;
        return api.post(`/api/node/${node.id}/forget`, { purge: false, confirm: true, reason: "console forget" });
      },
      ok: (result) => {
        if (result) toast("已遗忘（节点保留，检索隐藏）", "ok");
      },
      err: (error) => toast(error.message, "bad"),
      refresh: async (result) => {
        if (!result) return;
        await refreshFacets({ force: true });
        await loadDetail(node.id);
        await loadList();
        viewCtx.refreshStatus();
      },
    })));

    const purge = el("button", { class: "btn btn--danger", attrs: { "data-write": "" } }, "彻底删除…");
    purge.addEventListener("click", () => void runOnce(purge, () => runAction({
      do: async () => {
        const preview = await api.post(`/api/node/${node.id}/forget`, { purge: true, confirm: false });
        const impact = preview.impact || {};
        const ok = await confirmDialog({
          title: "彻底删除这一条？",
          message: `将删除节点、它的 ${impact.evidence ?? 0} 条证据引用、${impact.edges_in ?? 0} 条入边与 ${impact.edges_out ?? 0} 条出边；episode 原文保留。此操作不可撤销。`,
          confirmLabel: "彻底删除",
          danger: true,
        });
        if (!ok) return null;
        return api.post(`/api/node/${node.id}/forget`, { purge: true, confirm: true, reason: "console purge" });
      },
      ok: (result) => {
        if (result) toast("已彻底删除", "ok");
      },
      err: (error) => toast(error.message, "bad"),
      refresh: async (result) => {
        if (!result) return;
        // The row is gone: the mounted spine would otherwise keep it.
        local.selected = "";
        detailCache = null;
        await refreshFacets({ force: true });
        await loadList();
        closeDetail();
        viewCtx.refreshStatus();
      },
    })));

    const readOnly = isReadOnly(viewCtx.state);
    const box = el("div", { class: "actions" },
      select, reason, apply,
      el("span", { class: "grow" }),
      readOnly ? el("span", { class: "pill pill--warn" }, "只读模式") : null,
      forget, purge);
    // One shared read-only sweep instead of a hand-written disabled loop.
    disableAll(box, readOnly);
    return box;
  }

  function edgeList(title, edges) {
    const box = el("div", {});
    box.appendChild(el("div", { class: "dim edge-title" }, `${title} · ${edges.length}`));
    if (!edges.length) {
      box.appendChild(el("div", { class: "faint" }, "—"));
      return box;
    }
    const list = el("div", { class: "rows" });
    for (const edge of edges) {
      const otherId = edge.direction === "in" ? edge.src : edge.dst;
      const go = () => {
        ensure(0);
        local.selected = otherId;
        cursor = indexOfSelected() ?? cursor;
        void loadDetail(otherId);
        paintSelection();
        scheduleHash();
      };
      list.appendChild(el("div", {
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
        el("span", { class: "tag" }, edge.relation || edge.rel),
        el("span", { class: "grow mono" }, otherId || "—")));
    }
    box.appendChild(list);
    return box;
  }

  function indexOfSelected() {
    if (!local.selected) return null;
    for (const [page, rows] of pageCache) {
      const offset = rows.findIndex((row) => String(row.id) === String(local.selected));
      if (offset >= 0) return page * PAGE + offset;
    }
    return null;
  }

  function closeDetail() {
    local.selected = "";
    renderDetailEmpty();
    paintSelection();
    history.replaceState(null, "", `#/memory${queryString(local.filters, 0)}`);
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

    async function loadEpisode() {
      clear(body);
      body.appendChild(el("div", { class: "dim" }, "载入中…"));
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
        body.appendChild(errorPanel(error, () => loadEpisode()));
      }
    }
    await loadEpisode();
  }

  // -- keyboard ------------------------------------------------------------
  const moveCursor = (delta) => {
    const next = Math.min(Math.max(0, total - 1), cursor + delta);
    if (next === cursor) return;
    ensure(next);
    cursor = next;
    if (total) scrollCursorIntoView();
    paintSelection();
    const row = rowAt(next);
    if (row) {
      local.selected = row.id;
      paintSelection();
      scheduleHash();
      void loadDetail(row.id);
      return;
    }
    // The page is still in flight: requestPage re-renders on arrival.
    pageInfo.textContent = "载入中…";
  };

  const onKey = (event) => {
    // j/k only steer the spine when the page itself owns the keyboard. A modal
    // dialog or a focused field must keep its own keys.
    if (document.querySelector("dialog[open]")) return;
    if (event.target instanceof HTMLElement && event.target.closest("dialog")) return;
    if (!guardCurrent(viewCtx)) return;
    const typing = event.target instanceof HTMLElement
      && event.target.closest("input, textarea, select, dialog");
    if (event.key === "j" || event.key === "k") {
      if (typing) return;
      if (!total) return;
      event.preventDefault();
      moveCursor(event.key === "j" ? 1 : -1);
    }
  };

  const onGridKey = (event) => {
    if (event.target.closest?.("input, textarea, select")) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      moveCursor(event.key === "ArrowDown" ? 1 : -1);
      return;
    }
    if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      ensure(event.key === "Home" ? 0 : Math.max(0, total - 1));
      cursor = event.key === "Home" ? 0 : Math.max(0, total - 1);
      scrollCursorIntoView();
      paintSelection();
      const row = rowAt(cursor);
      if (row) { local.selected = row.id; scheduleHash(); void loadDetail(row.id); }
      return;
    }
    if (event.key === "Enter" || event.key === " ") {
      const row = rowAt(cursor);
      if (!row) return;
      event.preventDefault();
      void selectRow(cursor);
    }
  };
  listBody.addEventListener("keydown", onGridKey);

  // Enter in the inspector opens its first evidence (§6 记忆).
  detailPane.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    if (event.target instanceof HTMLElement && event.target.closest("input, textarea, select, button, a, summary")) return;
    const first = (detailCache?.detail?.evidence || [])[0];
    if (!first) return;
    event.preventDefault();
    void openEpisode(first.episode_id, first.quote);
  });

  window.addEventListener("keydown", onKey);
  const teardown = () => {
    window.removeEventListener("keydown", onKey);
    window.clearTimeout(hashTimer);
    if (frame) window.cancelAnimationFrame(frame);
    // Bump both generations so a response still in flight cannot paint into a
    // view that is already gone.
    listSeq += 1;
    detailSeq += 1;
    facetsSeq += 1;
    pageCache.clear();
    pagePending.clear();
  };
  root.dataset.cleanup = "memory";

  // -- in-place update -----------------------------------------------------
  // The shell calls update() instead of render() when only the locator changed.
  // The spine stays mounted, so a selection change neither refetches facets nor
  // nodes and keeps its scroll position; only a filter change reloads the list,
  // and only a new id fetches a new detail.
  async function update(nextCtx) {
    if (!guardCurrent(nextCtx)) return;
    viewCtx = nextCtx;
    const nextFilters = filtersFrom(nextCtx.params);
    const nextSelected = nextCtx.id || "";
    // Offset is part of the URL but not of the query: the spine is one window,
    // so only a genuine filter change may refetch.
    const previousKey = queryString(local.filters, 0);
    const nextKey = queryString(nextFilters, 0);
    const previousSelected = local.selected;

    local.filters = nextFilters;
    local.offset = Number(nextCtx.params.offset || 0) || 0;
    local.selected = nextSelected;
    syncControls();

    if (nextKey !== previousKey) {
      await refreshFacets();
      await loadList();
    } else {
      const index = indexOfSelected();
      if (index !== null) {
        cursor = index;
        ensure(index);
        scrollCursorIntoView();
      }
      paintSelection();
    }

    if (!nextSelected) {
      renderDetailEmpty();
      return;
    }
    if (nextSelected !== previousSelected || !detailCache || detailCache.id !== nextSelected) {
      await loadDetail(nextSelected);
      return;
    }
    // Same node, new route context: repaint from the cached payload so the
    // write controls re-snapshot the (possibly flipped) read-only state.
    renderDetail(detailCache.detail);
  }

  // -- boot ----------------------------------------------------------------
  renderDetailEmpty();
  await refreshFacets();
  await loadList();
  if (local.selected) {
    const index = indexOfSelected();
    if (index !== null) {
      cursor = index;
      ensure(index);
      scrollCursorIntoView();
      paintSelection();
    }
    await loadDetail(local.selected);
  }
  return { teardown, update };
}
