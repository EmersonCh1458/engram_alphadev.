// DOM helpers. Everything that carries data goes through text nodes: memory is
// untrusted text and must never be parsed as markup.

// Property names a caller may never set through el(): they would let data
// become markup, markup become script, or an element load a document.
const UNSAFE_PROPS = new Set(["innerHTML", "outerHTML", "srcdoc", "html"]);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (UNSAFE_PROPS.has(key) || (key.startsWith("on") && key !== "on")) {
      throw new Error(`ui.el: refusing unsafe property ${key}`);
    }
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = String(value);
    else if (key === "on") {
      for (const [event, handler] of Object.entries(value)) {
        if (typeof handler === "function") node.addEventListener(event, handler);
      }
    } else if (key === "attrs") {
      for (const [name, attr] of Object.entries(value)) {
        if (attr !== undefined && attr !== null && attr !== false) {
          node.setAttribute(name, String(attr));
        }
      }
    } else if (key === "dataset") {
      Object.assign(node.dataset, value);
    } else if (key in node) {
      node[key] = value;
    } else {
      node.setAttribute(key, String(value));
    }
  }
  append(node, children);
  return node;
}

export function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function frag(...children) {
  return append(document.createDocumentFragment(), children);
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

// -- read-only state --------------------------------------------------------

// Only an explicit `false` means writes are allowed. Before /api/overview has
// answered — or after it failed — the status is unknown, and unknown must paint
// read-only instead of enabling buttons whose first click is a 403.
export function isReadOnly(state) {
  return !state || state.readOnly !== false;
}

// -- mutation guard ---------------------------------------------------------

// One click, one mutation. Without this, a second click while the request is in
// flight creates a duplicate version/publish or stacks a second confirm dialog;
// a button already disabled for read-only or "no plan" stays inert.
export async function runOnce(button, task) {
  if (button && button.disabled) return undefined;
  const priorBusy = button ? button.getAttribute("aria-busy") : null;
  if (button) {
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
  }
  try {
    return await task();
  } finally {
    if (button) {
      button.disabled = false;
      if (priorBusy === null) button.removeAttribute("aria-busy");
      else button.setAttribute("aria-busy", priorBusy);
    }
  }
}

// -- read-only fieldset -----------------------------------------------------

// A view marks each write control with data-write; this is the single rule
// that paints them disabled while the status is read-only (or still unknown).
// A control disabled for its own reason stays disabled when writes come back.
export function disableAll(root, on) {
  for (const node of root.querySelectorAll("[data-write]")) {
    if (!(node instanceof HTMLElement)) continue;
    if (on) {
      if (!node.disabled) node.dataset.writeWasEnabled = "1";
      node.disabled = true;
    } else if (node.dataset.writeWasEnabled) {
      delete node.dataset.writeWasEnabled;
      node.disabled = false;
    }
  }
}

// -- async ownership --------------------------------------------------------

// A handler captured on an earlier page must not paint after the route moved.
export function guardCurrent(ctx) {
  return !ctx || typeof ctx.isCurrent !== "function" || ctx.isCurrent();
}

// Monotonic token for "is this still the newest request?"; a late response
// compares its token with the sequencer's current one before touching the DOM.
export function makeSequencer() {
  let token = 0;
  return {
    next() { token += 1; return token; },
    isCurrent(value) { return value === token; },
    invalidate() { token += 1; },
  };
}

// -- one write pipeline -----------------------------------------------------

// do → ok → refresh → navigate, with a single inline error path. Views keep
// runOnce(button, () => runAction({ ... })) so the double-click guard and the
// report stay together. `err` writes an inline banner: a toast only carries the
// result of an action (§7:139), never a validation problem.
export async function runAction({ do: work, ok, err, refresh, navigate: go } = {}) {
  try {
    const result = await work();
    if (ok) ok(result);
    if (refresh) await refresh(result);
    if (go) go(result);
    return result;
  } catch (error) {
    if (err) err(error);
    else toast(error?.message || String(error), "bad");
    return undefined;
  }
}

// -- text formatting --------------------------------------------------------

export function shortId(id, keep = 8) {
  const text = String(id || "");
  const marker = text.indexOf("_");
  if (marker < 0) return text.slice(0, keep);
  return `${text.slice(0, marker + 1)}${text.slice(marker + 1, marker + 1 + keep)}`;
}

export function fmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

export function fmtTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const parts = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(date);
  const pick = (type) => parts.find((part) => part.type === type)?.value || "";
  return `${pick("year")}-${pick("month")}-${pick("day")} ${pick("hour")}:${pick("minute")}`;
}

export function relTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const formatter = new Intl.RelativeTimeFormat("zh-CN", { numeric: "auto" });
  const units = [
    ["year", 31536000], ["month", 2592000], ["week", 604800],
    ["day", 86400], ["hour", 3600], ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size) {
      return formatter.format(Math.round(seconds / size), unit);
    }
  }
  return "刚刚";
}

export function highlight(text, needle) {
  const source = String(text ?? "");
  const target = String(needle ?? "");
  const fragment = document.createDocumentFragment();
  if (!target) {
    fragment.appendChild(document.createTextNode(source));
    return fragment;
  }
  let cursor = 0;
  let index = source.indexOf(target);
  while (index >= 0) {
    if (index > cursor) fragment.appendChild(document.createTextNode(source.slice(cursor, index)));
    fragment.appendChild(el("mark", {}, target));
    cursor = index + target.length;
    index = source.indexOf(target, cursor);
  }
  if (cursor < source.length) fragment.appendChild(document.createTextNode(source.slice(cursor)));
  return fragment;
}

export function jsonView(value) {
  return el("pre", { class: "pre" }, typeof value === "string" ? value : JSON.stringify(value, null, 2));
}

// -- vocabulary -------------------------------------------------------------

const STATUS_KIND = {
  current: "ok", validated: "ok", active: "ok", done: "ok", approved: "ok",
  draft: "warn", proposed: "warn", experimental: "warn", candidate: "warn", paused: "warn",
  running: "info",
  superseded: "muted", deprecated: "muted", expired: "muted", rejected: "muted",
  denied: "muted", failed: "bad", unsupported: "bad", "config-only": "muted",
};

const TYPE_LABEL = {
  persona: "人格", persona_overlay: "扮演层", experience: "经验", lesson: "教训",
  skill: "技能", insight: "洞察", sleep_perception: "睡眠感知", claim: "断言", entity: "实体",
  // Proposal kinds share this map: they are the same small vocabulary seen from
  // the sleep workbench, and an unmapped kind used to print raw English
  // ("contradiction") next to Chinese pills in the same row.
  perception: "睡眠感知", contradiction: "矛盾", decay: "衰减", dedupe: "去重",
  merge: "合并", split: "拆分", promote: "升级", forget: "遗忘", link: "关联",
  conflict: "冲突", resolve: "消解", reinforce: "强化",
};

// DESIGN §2: a type is carried by a 2px bar or a dot, never by filling a pill
// with the accent colour — the accent belongs to interaction, and a row of
// copper pills made every list look like a wall of primary actions.
const TYPE_TONE = {
  experience: "ok",
  lesson: "info", skill: "info", insight: "info",
  claim: "warn",
};

export function statusKind(status) {
  return STATUS_KIND[status] || "muted";
}

// Chinese label for a status enum. Unknown values fall through to the raw
// string so a new server status stays visible instead of rendering blank.
const STATUS_LABEL = {
  current: "当前", validated: "已校验", active: "启用中", done: "已完成",
  approved: "已通过", accepted: "已接受", applied: "已写入", running: "运行中",
  draft: "草稿", proposed: "提案", experimental: "实验性", candidate: "候选",
  paused: "已暂停", pending: "待决", pending_review: "待复核", proposal: "提案待决",
  superseded: "已被替代", deprecated: "已弃用", expired: "已过期",
  rejected: "已拒绝", denied: "已拒绝", failed: "失败", skipped: "已跳过",
  verified: "已验证", "config-only": "配置级", unsupported: "不支持",
};

export function statusLabel(status) {
  return STATUS_LABEL[status] || String(status || "—");
}

// §7: every status renders as the Chinese label plus the raw enum in mono,
// with the raw value in title, so the console, a screenshot and a copy agree.
export function statusBadge(status) {
  if (!status) return el("span", { class: "pill pill--muted" }, "—");
  const raw = String(status);
  const label = statusLabel(raw);
  return el("span", {
    class: `pill pill--${statusKind(raw)}`,
    attrs: { title: raw, "data-status": raw },
  }, label, label === raw ? null : el("span", { class: "pill__raw mono" }, raw));
}

// Kept for call sites that only need the pill: one vocabulary, one behaviour.
export function statusPill(status) {
  return statusBadge(status);
}

export function typeLabel(type) {
  return TYPE_LABEL[type] || type;
}

// A proposal with no human-written subject carries its node id in `subject`,
// so `subject || id` renders `sleep_perception_541f2aeeaa4e74b2e` — the same
// bug the desktop side fixed with Display.ProposalTitle. One rule, both fronts.
const ID_LIKE = /^[a-z0-9_]{12,}$/;

export function subjectTitle(subject, id) {
  const text = typeof subject === "string" ? subject.trim() : "";
  if (!text) return "未命名提案";
  if (ID_LIKE.test(text) && text.includes("_")) return "未命名提案";
  return text;
}

export function typePill(type) {
  const tone = TYPE_TONE[type] || "muted";
  return el("span", { class: "pill pill--muted", title: type },
    el("span", { class: `dot dot--${tone}` }), typeLabel(type));
}

// Sleep proposals are not memories, but their kind is the same size of fact:
// one word, one colour, no accent fill.
export function proposalPill(kind) {
  return typePill(kind || "proposal");
}

export function scoreBar(label, value, max = 1) {
  const ratio = max > 0 ? Math.max(0, Math.min(1, Number(value) / max)) : 0;
  return el("div", { class: "score" },
    el("span", {}, label),
    el("span", { class: "track" }, el("span", { class: "fill", attrs: { style: `width:${(ratio * 100).toFixed(1)}%` } })),
    el("span", { class: "n num" }, Number(value).toFixed(2)),
  );
}

// -- states -----------------------------------------------------------------

export function skeleton(rows = 6, cols = 4) {
  const body = el("tbody");
  for (let index = 0; index < rows; index += 1) {
    const row = el("tr");
    for (let column = 0; column < cols; column += 1) {
      row.appendChild(el("td", {}, el("div", { class: "skeleton-row", attrs: { style: `width:${50 + ((index * 13 + column * 23) % 40)}%` } })));
    }
    body.appendChild(row);
  }
  return el("div", { class: "table-wrap" }, el("table", {}, body));
}

// An empty state may carry one sprite glyph. It has to be built in the SVG
// namespace: document.createElement("svg") produces an HTML element the browser
// never paints as a graphic.
const SVG_NS = "http://www.w3.org/2000/svg";

function spriteIcon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `/icons/sprite.svg#${name}`);
  svg.appendChild(use);
  return svg;
}

export function emptyState({ icon, title, hint, command }) {
  const box = el("div", { class: "empty" });
  if (icon) box.appendChild(spriteIcon(icon));
  if (title) box.appendChild(el("div", { class: "title" }, title));
  if (hint) box.appendChild(el("div", { class: "hint" }, hint));
  if (command) {
    box.appendChild(el("div", { class: "cmd" },
      el("code", {}, command),
      el("button", { class: "btn btn--sm", on: { click: () => copyText(command) } }, "复制"),
    ));
  }
  return box;
}

export function banner(message, kind = "bad", { retry } = {}) {
  const node = el("div", { class: `banner${kind === "ok" ? " banner--ok" : kind === "warn" ? " banner--warn" : ""}` });
  node.appendChild(el("span", { class: "grow" }, message));
  if (retry) node.appendChild(el("button", { class: "btn btn--sm", on: { click: retry } }, "重试"));
  return node;
}

export function errorPanel(error, retry) {
  return banner(error?.message || String(error), "bad", { retry });
}

// One short, deliberate announcement for a whole-view change. The view itself
// is aria-live="off": reading every node of a new page is not an announcement.
export function announce(message) {
  const node = document.getElementById("announcer");
  if (!node) return;
  node.textContent = "";
  window.setTimeout(() => {
    node.textContent = message;
  }, 0);
}

export function toast(message, kind = "") {
  const host = document.getElementById("toasts");
  if (!host) return;
  const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const visibleMs = kind === "bad" ? 6000 : 3200;
  // A burst of failures must not bury the page: keep the newest three.
  while (host.children.length >= 3) host.firstElementChild?.remove();
  const node = el("div", { class: `toast${kind ? ` toast--${kind}` : ""}` });
  node.appendChild(el("span", { class: "toast__msg" }, message));
  let timer = 0;
  let gone = false;
  const dismiss = () => {
    if (gone) return;
    gone = true;
    window.clearTimeout(timer);
    node.classList.add("toast--out");
    if (reduceMotion()) {
      node.remove();
      return;
    }
    let removed = false;
    const finish = () => {
      if (removed) return;
      removed = true;
      node.remove();
    };
    node.addEventListener("transitionend", finish, { once: true });
    window.setTimeout(finish, 200);
  };
  // The close button is the only way out for a long error toast; pointer/focus
  // hover pauses the countdown so a toast cannot expire while being read.
  node.appendChild(el("button", {
    class: "toast__close",
    attrs: { type: "button", "aria-label": "关闭通知" },
    on: { click: dismiss },
  }, "×"));
  host.appendChild(node);
  const arm = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(dismiss, visibleMs);
  };
  node.addEventListener("mouseenter", () => window.clearTimeout(timer));
  node.addEventListener("mouseleave", arm);
  node.addEventListener("focusin", () => window.clearTimeout(timer));
  node.addEventListener("focusout", arm);
  arm();
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("已复制", "ok");
  } catch {
    const area = el("textarea", { attrs: { style: "position:fixed;opacity:0" } });
    area.value = text;
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
      toast("已复制", "ok");
    } catch {
      toast("复制失败，请手动选择", "bad");
    }
    area.remove();
  }
}

// -- focus management -------------------------------------------------------

// Everything a Tab press may land on inside a layer. Hidden/zero-size nodes
// (disabled sections, collapsed panels) are filtered out below.
const FOCUSABLE = [
  "a[href]", "button:not([disabled])", "input:not([disabled])",
  "select:not([disabled])", "textarea:not([disabled])", "[tabindex]:not([tabindex='-1'])",
].join(",");

export function rememberFocus() {
  const active = document.activeElement;
  return active instanceof HTMLElement && active !== document.body ? active : null;
}

export function restoreFocus(target) {
  if (target && target.isConnected) target.focus();
}

function focusableWithin(container) {
  return [...container.querySelectorAll(FOCUSABLE)]
    .filter((node) => node instanceof HTMLElement && node.getClientRects().length > 0);
}

export function focusFirst(container) {
  const [first] = focusableWithin(container);
  if (first) first.focus();
  return first || null;
}

// Tab must not walk out of an open layer: the page behind a modal dialog is
// inert, and a palette that loses focus cannot be operated. Returns true when
// the Tab was handled (and prevented).
export function trapFocus(container, event) {
  if (event.key !== "Tab") return false;
  const items = focusableWithin(container);
  if (!items.length) {
    event.preventDefault();
    return true;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;
  const inside = container.contains(active);
  if (event.shiftKey) {
    if (!inside || active === first) {
      event.preventDefault();
      last.focus();
      return true;
    }
  } else if (!inside || active === last) {
    event.preventDefault();
    first.focus();
    return true;
  }
  return false;
}

export function confirmDialog({ title, message, confirmLabel = "确认", danger = false }) {
  return new Promise((resolve) => {
    // Remember where the user was: closing a dialog must return focus to the
    // control that opened it, not dump it on <body>.
    const opener = rememberFocus();
    const dialog = el("dialog", { attrs: { "aria-label": title } });
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
      const remove = () => {
        dialog.close();
        dialog.remove();
        restoreFocus(opener);
      };
      // Same rule as the palette: exit with the --dur-exit token, then remove.
      // Reduced motion (or a dialog that never opened) takes the direct path.
      if (!dialog.isConnected || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        remove();
        return;
      }
      let closed = false;
      const settle = () => {
        if (closed) return;
        closed = true;
        remove();
      };
      dialog.classList.add("dialog--closing");
      dialog.addEventListener("transitionend", settle, { once: true });
      window.setTimeout(settle, 200);
    };
    dialog.appendChild(el("div", { class: "dialog-head" }, el("h2", {}, title)));
    const body = el("div", { class: "dialog-body" });
    body.appendChild(el("p", {}, message));
    dialog.appendChild(body);
    dialog.appendChild(el("div", { class: "dialog-foot" },
      el("button", { class: "btn", on: { click: () => finish(false) } }, "取消"),
      el("button", {
        class: `btn ${danger ? "btn--danger" : "btn--primary"}`,
        on: { click: () => finish(true) },
      }, confirmLabel),
    ));
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish(false); });
    dialog.addEventListener("close", () => finish(false));
    dialog.addEventListener("keydown", (event) => {
      if (trapFocus(dialog, event)) event.stopPropagation();
    });
    document.body.appendChild(dialog);
    dialog.showModal();
    focusFirst(dialog);
  });
}

export function debounce(fn, wait = 220) {
  let timer = 0;
  return (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), wait);
  };
}

// -- table ------------------------------------------------------------------

export function table({ columns, rows, rowKey, selectedKey, onRowClick, label, empty }) {
  const wrap = el("div", { class: "table-wrap", attrs: { tabindex: "0", role: "region", "aria-label": label || "数据表" } });
  const head = el("thead", {}, el("tr", {}, ...columns.map((column) =>
    el("th", { class: column.align === "right" ? "num" : "", attrs: { scope: "col" } }, column.label))));
  const body = el("tbody");
  if (!rows.length) {
    const cell = el("td", { attrs: { colspan: String(columns.length) } });
    cell.appendChild(empty || el("div", { class: "empty" }, "没有数据"));
    body.appendChild(el("tr", {}, cell));
  }
  for (const row of rows) {
    const key = rowKey ? rowKey(row) : row.id;
    const selected = selectedKey !== undefined && String(key) === String(selectedKey);
    // A click-only row is unreachable without a mouse. Clickable rows become
    // tab stops; Enter/Space activate the same handler, and role/aria-selected
    // keep the table semantics (a row inside a table stays a row).
    const attrs = {};
    if (onRowClick) {
      attrs.tabindex = "0";
      attrs.role = "row";
      attrs["aria-selected"] = selected ? "true" : "false";
    } else if (selected) {
      attrs["aria-selected"] = "true";
    }
    const tr = el("tr", {
      class: onRowClick ? "clickable" : "",
      attrs,
      on: onRowClick ? {
        click: () => onRowClick(row),
        keydown: (event) => {
          // Only the row itself: a nested link/button keeps its own keys.
          if (event.target !== tr) return;
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          onRowClick(row);
        },
      } : {},
    });
    for (const column of columns) {
      const value = column.render ? column.render(row) : row[column.key];
      tr.appendChild(el("td", { class: column.align === "right" ? "num" : "" },
        value instanceof Node ? value : String(value ?? "—")));
    }
    body.appendChild(tr);
  }
  wrap.appendChild(el("table", {}, head, body));
  return wrap;
}
