// Application shell: hash router, nav, status line, command palette.
// Views are plain modules that receive (root, ctx) and render themselves.

import { api } from "./api.js";
import {
  announce, clear, el, errorPanel, fmtBytes, relTime, rememberFocus, restoreFocus, shortId, toast,
  trapFocus,
} from "./ui.js";
import { render as overview } from "../views/overview.js";
import { render as memory } from "../views/memory.js";
import { render as recall } from "../views/recall.js";
import { render as sleep } from "../views/sleep.js";
import { render as persona } from "../views/persona.js";
import { render as hostsView } from "../views/hosts.js";
import { render as flow } from "../views/flow.js";
import { render as models } from "../views/models.js";

const VIEWS = { overview, memory, recall, sleep, flow, persona, hosts: hostsView, models };
const TITLES = {
  overview: "总览", memory: "记忆", recall: "召回", sleep: "睡眠", flow: "流程", persona: "人格",
  hosts: "接入", models: "模型",
};

// `readOnly` starts true: until /api/overview answers, the status is unknown,
// and every view snapshots it on first paint. Starting false (or undefined)
// enabled write buttons that only failed with a 403 on their first click.
export const state = { overview: null, view: "overview", id: "", rest: [], params: {}, readOnly: true };

export function parseHash() {
  const raw = (location.hash || "#/overview").replace(/^#\/?/, "");
  try {
    const [pathPart, queryPart] = raw.split("?");
    const segments = pathPart.split("/").filter(Boolean).map(decodeURIComponent);
    const params = {};
    new URLSearchParams(queryPart || "").forEach((value, key) => { params[key] = value; });
    const view = segments[0] || "overview";
    return {
      view: VIEWS[view] ? view : "overview",
      id: segments[1] || "",
      rest: segments.slice(2),
      params,
      fallback: false,
    };
  } catch {
    // decodeURIComponent throws URIError on a malformed locator such as
    // `#/memory/100%`. Routing must not die with it (that left the page stuck
    // on the previous view with an unhandled rejection): fall back to the
    // overview and let the caller keep the shell usable.
    return { view: "overview", id: "", rest: [], params: {}, fallback: true };
  }
}

export function navigate(path, { replace = false } = {}) {
  const target = path.startsWith("#") ? path : `#${path}`;
  if (replace) {
    history.replaceState(null, "", target);
    void route();
  } else if (location.hash === target) {
    void route();
  } else {
    location.hash = target;
  }
}

function crumbsFor(view, id) {
  const box = document.getElementById("crumbs");
  clear(box);
  box.appendChild(el("span", {}, TITLES[view] || view));
  if (id) {
    box.appendChild(el("span", { class: "sep" }, "/"));
    box.appendChild(el("span", { class: "mono dim" }, shortId(id, 12)));
  }
}

function markNav(view) {
  for (const link of document.querySelectorAll(".nav a[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

// The view currently mounted in #view. Views that can refresh themselves
// in place return `{ teardown, update }`; keeping the mount lets a same-view
// navigation reuse the DOM instead of clearing and refetching everything.
let mounted = null;
let routeGeneration = 0;
let booted = false;
let statusRenderQueued = false;
let fallbackHash = "";

function teardownMount() {
  if (!mounted) return;
  const { teardown } = mounted;
  mounted = null;
  if (!teardown) return;
  try { teardown(); } catch { /* a broken teardown must not block routing */ }
}

// A status flip (read-only toggled, or a failed poll recovering) must update the
// controls in the pane the user is looking at without a page reload. Re-render
// the current view so every button's snapshot of `state.readOnly` is honest; a
// navigation already in flight draws fresh DOM on its own.
function scheduleViewRefresh() {
  if (!booted || statusRenderQueued) return;
  statusRenderQueued = true;
  window.setTimeout(() => {
    statusRenderQueued = false;
    if (!booted) return;
    const { view, id } = parseHash();
    if (view === state.view && id === state.id) void route();
  }, 0);
}

async function route() {
  const generation = ++routeGeneration;
  const parsed = parseHash();
  const { view, id, rest, params } = parsed;
  if (parsed.fallback) {
    // Explain once per distinct broken address; the 20 s poll must not repeat it.
    if (fallbackHash !== location.hash) {
      fallbackHash = location.hash;
      toast("地址无法解析，已回到总览", "bad");
    }
  } else {
    fallbackHash = "";
  }
  state.view = view;
  state.id = id;
  state.rest = rest;
  state.params = params;
  markNav(view);
  crumbsFor(view, id);
  const root = document.getElementById("view");
  const ctx = {
    id,
    rest,
    params,
    navigate,
    refreshStatus,
    state,
    isCurrent: () => generation === routeGeneration,
  };

  // Same view, same DOM: let it update in place. This is what keeps the memory
  // list mounted on a row click (no facet/node refetch, no scroll jump) and
  // avoids a full-page view transition for a selection change.
  if (mounted && mounted.view === view && mounted.root === root && typeof mounted.update === "function") {
    try {
      await mounted.update(ctx);
    } catch (error) {
      if (generation === routeGeneration) {
        teardownMount();
        clear(root);
        root.appendChild(errorPanel(error, () => void route()));
      }
      return;
    }
    if (generation === routeGeneration) updateDocumentTitle(view, id);
    return;
  }

  // Render off-DOM first: a view's data fetch must never freeze the outgoing
  // page inside the 250 ms "old" snapshot of a view transition. The transition
  // then crossfades two finished frames and the swap itself is one paint.
  const stage = document.createElement("div");
  let mountedNow = null;
  const draw = async () => {
    if (generation !== routeGeneration) return;
    teardownMount();
    if (generation !== routeGeneration) return;
    const result = await VIEWS[view](stage, ctx);
    const teardown = typeof result === "function" ? result : (result?.teardown || null);
    if (generation !== routeGeneration) {
      // A newer navigation started while this view was loading; drop its DOM
      // and let it tear down instead of letting a stale view grab listeners.
      if (teardown) teardown();
      return;
    }
    mountedNow = {
      view,
      root,
      update: result && typeof result === "object" ? result.update || null : null,
      teardown,
    };
  };
  const swap = () => {
    if (generation !== routeGeneration) return;
    clear(root);
    while (stage.firstChild) root.appendChild(stage.firstChild);
    root.scrollTop = 0;
    mounted = mountedNow;
  };
  let transition = null;
  try {
    await draw();
    if (generation !== routeGeneration) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (document.startViewTransition && !reduce) {
      // Committed DOM first, animation second: a skipped/aborted transition
      // (the browser can reject `startViewTransition`) must never be treated
      // as a render failure. Awaiting `.finished` inside this try used to fall
      // through to the error panel and wipe a page that had rendered fine.
      transition = document.startViewTransition(swap);
      transition.finished.catch(() => { /* animation skipped; page is fine */ });
      await transition.updateCallbackDone.catch(() => {});
    } else {
      swap();
    }
  } catch (error) {
    if (transition) {
      // The swap already ran; this error came from somewhere else. Do not
      // replace a painted page with an error panel.
      console.error(error);
    } else {
      if (generation !== routeGeneration) return;
      mounted = null;
      clear(root);
      root.appendChild(errorPanel(error, () => route()));
    }
  }
  if (generation !== routeGeneration) return;
  updateDocumentTitle(view, id);
  // One navigation = one announcement, then keyboard focus at the start of the
  // new content unless the view itself already placed it (recall focuses its
  // result, memory focuses the selected row).
  announce(`${TITLES[view] || view} 已打开`);
  const active = document.activeElement;
  if (!active || active === document.body || !root.contains(active)) {
    root.focus({ preventScroll: true });
  }
}

function updateDocumentTitle(view, id) {
  document.title = `${TITLES[view] || "Engram"}${id ? ` · ${shortId(id)}` : ""} · Engram`;
}

// -- status line ------------------------------------------------------------

export async function refreshStatus() {
  const previous = state.readOnly;
  let data;
  try {
    data = await api.get("/api/overview");
  } catch {
    // Unknown status fails closed: stay read-only until a poll succeeds. A
    // console that guesses "writable" 403s on the first click, which is worse
    // than briefly disabling a button that would have worked.
    state.readOnly = true;
    if (previous !== state.readOnly) scheduleViewRefresh();
    return false;
  }
  state.overview = data;
  // Only an explicit `false` means writable; a missing field is unknown.
  state.readOnly = data.read_only === true;
  const line = document.getElementById("statusline");
  clear(line);
  const counts = data.stats?.counts || {};
  const add = (label, value, title) => line.appendChild(el("span", { title }, `${label} `, el("b", {}, String(value))));
  add("节点", counts.node ?? 0);
  line.appendChild(el("span", { class: "dot" }, "·"));
  add("证据", counts.node_evidence ?? 0);
  line.appendChild(el("span", { class: "dot" }, "·"));
  add("待裁决", data.pending_proposal_count ?? 0);
  line.appendChild(el("span", { class: "dot" }, "·"));
  add("DB", fmtBytes(data.db_bytes || 0));
  if (data.last_run) {
    line.appendChild(el("span", { class: "dot" }, "·"));
    line.appendChild(el("span", { title: data.last_run.id },
      "上次睡眠 ", el("b", {}, relTime(data.last_run.started_at || data.last_run.finished_at))));
  }
  if (state.readOnly) {
    line.appendChild(el("span", { class: "dot" }, "·"));
    line.appendChild(el("span", { class: "pill pill--warn", title: "写接口已禁用（--read-only）" }, "只读"));
  }
  const badge = document.getElementById("nav-pending");
  const pending = data.pending_proposal_count || 0;
  badge.textContent = String(pending);
  badge.classList.toggle("hidden", pending === 0);
  const home = document.getElementById("rail-home");
  // A 200px rail cannot hold C:\…\.engram\ui-demo; the old text broke after a
  // backslash and left "ui-demo" alone on its own line. Show the last two
  // segments and keep the whole path in the tooltip.
  const homePath = data.home || "";
  const segments = homePath.split(/[\\/]+/).filter(Boolean);
  home.textContent = segments.length > 2 ? `…\\${segments.slice(-2).join("\\")}` : homePath;
  home.title = homePath;
  document.getElementById("rail-mode").textContent = data.stats
    ? `schema v${data.stats.schema_version} · 本机`
    : "本机";
  // Brand = the installed Engram release; /api/overview only carries the DB
  // schema, so the package version comes from /api/health once per page load.
  const version = document.getElementById("brand-version");
  if (!brandVersionLoaded) {
    brandVersionLoaded = true;
    void api.get("/api/health").then((health) => {
      if (health?.version) version.textContent = `v${health.version}`;
    }).catch(() => {
      // Offline/older core: the bundled version in index.html stays visible.
      if (data.stats) version.textContent = `v${data.stats.schema_version}`;
    });
  }
  if (previous !== state.readOnly) scheduleViewRefresh();
  return true;
}

// -- status polling ---------------------------------------------------------

const STATUS_POLL_MS = 20000;
// Module-level handle: the timer must be stoppable from the unload handlers,
// and startStatusPolling() is idempotent (bfcache restores call it again).
let statusTimer = 0;
// /api/overview has no package version, so it is fetched once per load.
let brandVersionLoaded = false;
let unloading = false;

export function startStatusPolling() {
  if (statusTimer || unloading) return;
  statusTimer = window.setInterval(() => {
    // A background tab keeps its timer but must not hit the API or repaint:
    // its next visible tick catches up.
    if (unloading || document.hidden) return;
    void refreshStatus();
  }, STATUS_POLL_MS);
}

export function stopStatusPolling() {
  if (!statusTimer) return;
  window.clearInterval(statusTimer);
  statusTimer = 0;
}

// -- theme ------------------------------------------------------------------

const THEME_KEY = "engram.theme";
const THEME_LABELS = { dark: "深色", light: "浅色", system: "跟随系统" };
const THEME_ORDER = ["dark", "light", "system"];
const themeMedia = window.matchMedia("(prefers-color-scheme: dark)");

function systemTheme() {
  return themeMedia.matches ? "dark" : "light";
}

// The theme is a per-browser preference (localStorage), never a server write:
// settings.json stays the shared default chosen in the desktop app. "settings"
// means "follow what the server injected".
function currentThemePref() {
  let stored = null;
  try {
    stored = window.localStorage.getItem(THEME_KEY);
  } catch {
    stored = null;
  }
  if (stored === "dark" || stored === "light" || stored === "system") return stored;
  return "settings";
}

function resolvedTheme(pref) {
  if (pref === "system") return systemTheme();
  if (pref === "settings") {
    const server = document.documentElement.getAttribute("data-theme");
    return server === "light" || server === "dark" ? server : "dark";
  }
  return pref;
}

function syncThemeButton() {
  const button = document.getElementById("btn-theme");
  if (!button) return;
  const pref = currentThemePref();
  const theme = document.documentElement.getAttribute("data-theme");
  // The glyph shows the theme you are *in*, not the one a click would pick:
  // the button cycles three preferences, so a single icon can only be honest
  // about the current state.
  const icon = button.querySelector("use");
  if (icon) icon.setAttribute("href", theme === "light" ? "/icons/sprite.svg#i-moon" : "/icons/sprite.svg#i-sun");
  button.title = pref === "settings" ? "主题：设置文件" : `主题：${THEME_LABELS[pref] || pref}`;
  button.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
}

function applyTheme(pref) {
  const root = document.documentElement;
  root.setAttribute("data-theme", resolvedTheme(pref));
  if (pref === "settings") root.removeAttribute("data-theme-pref");
  else root.setAttribute("data-theme-pref", pref);
  syncThemeButton();
}

function setThemePref(pref) {
  try {
    if (pref === "settings") window.localStorage.removeItem(THEME_KEY);
    else window.localStorage.setItem(THEME_KEY, pref);
  } catch {
    // Storage disabled: the choice still applies to this page for its lifetime.
  }
  applyTheme(pref);
  // The flow canvas is an iframe-free sibling document; it cannot observe our
  // <html data-theme>, so the resolved theme travels as an event detail (§13).
  document.dispatchEvent(new CustomEvent("engram:theme", { detail: resolvedTheme(pref) }));
}

themeMedia.addEventListener("change", () => {
  if (currentThemePref() === "system") applyTheme("system");
});

// -- command palette --------------------------------------------------------

const COMMANDS = [
  { label: "总览", hint: "g o", run: () => navigate("#/overview") },
  { label: "记忆", hint: "g m", run: () => navigate("#/memory") },
  { label: "召回", hint: "g r", run: () => navigate("#/recall") },
  { label: "睡眠与提案", hint: "g s", run: () => navigate("#/sleep") },
  { label: "流程画布", hint: "g f", run: () => navigate("#/flow") },
  { label: "人格与发布", hint: "g p", run: () => navigate("#/persona") },
  { label: "模型与迁移", hint: "g d", run: () => navigate("#/models") },
  { label: "接入与宿主", hint: "g h", run: () => navigate("#/hosts") },
  { label: "主题：深色", hint: "chrome", run: () => setThemePref("dark") },
  { label: "主题：浅色", hint: "chrome", run: () => setThemePref("light") },
  { label: "主题：跟随系统", hint: "chrome", run: () => setThemePref("system") },
  { label: "刷新状态", hint: "", run: () => refreshStatus() },
  { label: "打开画布（新窗口）", hint: "", run: () => window.open(`/flow/?theme=${encodeURIComponent(resolvedTheme(currentThemePref()))}`, "_blank", "noopener") },
];

function openPalette() {
  if (document.querySelector(".palette")) return;
  // Closing the palette (Escape, backdrop, running a command) must put focus
  // back on whatever opened it, not drop the user onto <body>.
  const opener = rememberFocus();
  const list = el("ul", { attrs: { role: "listbox", id: "palette-list" } });
  const input = el("input", {
    class: "input",
    attrs: {
      type: "text",
      placeholder: "输入命令或视图名…",
      "aria-label": "命令面板",
      role: "combobox",
      "aria-expanded": "true",
      "aria-controls": "palette-list",
      "aria-autocomplete": "list",
    },
  });
  const box = el("div", { class: "box" }, input, list, el("div", { class: "palette-foot" }, "↑↓ 选择 · Enter 运行 · Esc 关闭"));
  const layer = el("div", { class: "palette", attrs: { role: "dialog", "aria-modal": "true", "aria-label": "命令面板" } }, box);
  let filtered = COMMANDS.slice();
  let cursor = 0;

  const drawList = () => {
    clear(list);
    filtered.forEach((command, index) => {
      const item = el("li", {
        attrs: {
          id: `palette-option-${index}`,
          role: "option",
          "aria-selected": index === cursor ? "true" : "false",
        },
        on: { click: () => run(command) },
      }, command.label, command.hint ? el("span", { class: "k" }, command.hint) : null);
      list.appendChild(item);
    });
    if (!filtered.length) list.appendChild(el("li", { class: "dim" }, "没有匹配项"));
    // Without aria-activedescendant the highlighted option is invisible to a
    // screen reader even though it is visually selected.
    if (filtered.length) input.setAttribute("aria-activedescendant", `palette-option-${cursor}`);
    else input.removeAttribute("aria-activedescendant");
  };

  const run = (command) => {
    // The command may navigate and put focus on the new page; restoring the
    // opener afterwards would steal it back, so a run closes without restore.
    close({ restore: false });
    command.run();
  };

  const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let closing = false;
  const close = ({ restore = true } = {}) => {
    if (closing) return;
    closing = true;
    document.removeEventListener("keydown", onKey, true);
    if (reduceMotion()) {
      layer.remove();
      if (restore) restoreFocus(opener);
      return;
    }
    // Paint the exit first, then remove: reduced motion takes the direct path
    // above. The timer is a fallback for a transition the browser skips.
    let removed = false;
    const finish = () => {
      if (removed) return;
      removed = true;
      layer.remove();
      if (restore) restoreFocus(opener);
    };
    layer.classList.add("palette--closing");
    layer.addEventListener("transitionend", finish, { once: true });
    window.setTimeout(finish, 160);
  };

  const onKey = (event) => {
    if (event.key === "Tab") { trapFocus(layer, event); return; }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); return; }
    if (event.key === "ArrowDown") { event.preventDefault(); cursor = Math.min(cursor + 1, filtered.length - 1); drawList(); return; }
    if (event.key === "ArrowUp") { event.preventDefault(); cursor = Math.max(cursor - 1, 0); drawList(); return; }
    if (event.key === "Enter") {
      event.preventDefault();
      event.stopPropagation();
      if (filtered[cursor]) run(filtered[cursor]);
      return;
    }
    if (event.key === "k" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); close(); }
  };

  input.addEventListener("input", () => {
    const term = input.value.trim().toLowerCase();
    filtered = COMMANDS.filter((command) => command.label.toLowerCase().includes(term));
    cursor = 0;
    drawList();
  });
  layer.addEventListener("mousedown", (event) => { if (event.target === layer) close(); });
  drawList();
  document.body.appendChild(layer);
  document.addEventListener("keydown", onKey, true);
  input.focus();
  // One frame at opacity 0, then the enter fade; a closed-before-paint palette
  // must not re-open itself.
  window.requestAnimationFrame(() => {
    if (!closing) layer.classList.add("palette--open");
  });
}

// -- boot -------------------------------------------------------------------

function isTyping(target) {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

window.addEventListener("hashchange", () => { void route(); });

// The 20 s status poll must not outlive the page: pagehide covers a normal
// navigation (and bfcache), beforeunload covers a close. A bfcache restore
// re-arms it from pageshow instead of leaving the console with a dead status.
window.addEventListener("pagehide", () => {
  unloading = true;
  stopStatusPolling();
});
window.addEventListener("beforeunload", stopStatusPolling);
window.addEventListener("pageshow", (event) => {
  if (!event.persisted && !unloading) return;
  unloading = false;
  startStatusPolling();
});

window.addEventListener("keydown", (event) => {
  const meta = event.ctrlKey || event.metaKey;
  if (meta && event.key.toLowerCase() === "k") {
    event.preventDefault();
    openPalette();
    return;
  }
  if (event.key === "/" && !isTyping(event.target) && !event.altKey && !meta) {
    const search = document.querySelector("[data-search]");
    if (search) { event.preventDefault(); search.focus(); search.select(); }
    return;
  }
  if (event.key === "g" && !isTyping(event.target) && !meta) {
    const next = (key) => {
      const map = { o: "#/overview", m: "#/memory", r: "#/recall", s: "#/sleep", f: "#/flow", p: "#/persona", h: "#/hosts", d: "#/models" };
      if (!map[key]) return;
      event.preventDefault();
      navigate(map[key]);
      document.removeEventListener("keydown", onNext, true);
    };
    const onNext = (second) => {
      document.removeEventListener("keydown", onNext, true);
      if (second.key.length === 1) next(second.key.toLowerCase());
    };
    document.addEventListener("keydown", onNext, true);
  }
});

document.getElementById("btn-palette").addEventListener("click", openPalette);

// Cycles 深色 → 浅色 → 跟随系统 → 深色; palette commands set a value directly.
document.getElementById("btn-theme").addEventListener("click", () => {
  const pref = currentThemePref();
  const index = pref === "settings" ? -1 : THEME_ORDER.indexOf(pref);
  const next = THEME_ORDER[(index + 1) % THEME_ORDER.length];
  setThemePref(next);
  announce(`主题：${THEME_LABELS[next]}`);
});
applyTheme(currentThemePref());

// Skip link: move focus to the content region without touching the hash the
// router parses.
document.getElementById("skip-link").addEventListener("click", () => {
  const view = document.getElementById("view");
  view.scrollTop = 0;
  // Land on the page title: #view is a scroll container whose accessible name
  // is empty, so focusing it dropped the reader into unnamed content (§10).
  const heading = view.querySelector("h1, h2");
  if (heading) {
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  } else {
    view.focus({ preventScroll: true });
  }
});

// Resolve read-only before the first view paints: views snapshot it while
// rendering, so painting first enabled every write control and only 403'd on
// the first click. A failed status call keeps the console read-only.
await refreshStatus();
booted = true;
startStatusPolling();
await route();
