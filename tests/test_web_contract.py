"""Keeps the console's HTTP surface and its frontend honest.

The frontend is plain ESM with no build step, so a renamed or dropped route is
not caught by a compiler. This test fails when `app.js`/views call an `/api`
path the server does not serve, or when a server route nobody calls appears.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import serve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "engram" / "web"
CALL = re.compile(r"""["'`](/api/[^"'`?]*)""")
# Any placeholder is replaced with a token that also satisfies the narrower
# `ep_<hex>` pattern, so both id shapes match their server route.
TEMPLATE = re.compile(r"\$\{[^}]+\}")
FILLER = "ep_0"

# Routes the console does not call itself (operational probes, the native app's
# contract, and CLI parity endpoints are still part of the surface on purpose).
UNUSED_ALLOWED = {
    r"^/api/health$",
    r"^/api/core$",
    r"^/api/settings$",
    r"^/api/install$",
    r"^/api/uninstall$",
    r"^/api/doctor$",
}


def api_paths_used() -> set[str]:
    used: set[str] = set()
    for path in list(WEB.rglob("*.js")):
        text = path.read_text(encoding="utf-8")
        for match in CALL.finditer(text):
            used.add(TEMPLATE.sub(FILLER, match.group(1)).rstrip("/"))
    return used


def read_web(*parts: str) -> str:
    return WEB.joinpath(*parts).read_text(encoding="utf-8")


def function_body(text: str, name: str) -> str:
    """Return the source of one function, from `function name(` to its `}`."""
    marker = f"function {name}("
    start = text.find(marker)
    if start < 0:
        raise AssertionError(f"{name}() is not defined")
    opening = text.find("{", text.find(")", start))
    depth = 0
    for position in range(opening, len(text)):
        char = text[position]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:position + 1]
    raise AssertionError(f"{name}() has no closing brace")


class WebContractTest(unittest.TestCase):
    def test_every_frontend_call_has_a_route(self) -> None:
        used = api_paths_used()
        self.assertTrue(used, "frontend calls no API at all")
        route_patterns = [pattern for _, pattern, _, _ in serve.ROUTES]
        missing = sorted(
            path for path in used if not any(pattern.match(path) for pattern in route_patterns)
        )
        self.assertEqual(missing, [], f"frontend calls routes the server does not serve: {missing}")

    def test_every_route_is_called_or_allowlisted(self) -> None:
        used = api_paths_used()
        unmapped = [
            pattern.pattern
            for _, pattern, _, _ in serve.ROUTES
            if pattern.pattern not in UNUSED_ALLOWED
            and not any(pattern.match(path) for path in used)
        ]
        self.assertEqual(unmapped, [], f"routes nobody calls: {unmapped}")

    def test_index_references_existing_assets(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        assets = re.findall(r"""(?:src|href)="(/[^"]+)\"""", html)
        self.assertTrue(assets)
        for asset in assets:
            if asset.startswith("/flow"):
                continue
            # A fragment selects a <symbol> inside a file (the icon sprite);
            # the thing that must exist on disk is the part before it.
            target = WEB / asset.split("#", 1)[0].lstrip("/")
            self.assertTrue(target.is_file(), f"index.html references missing {asset}")

    def test_flow_canvas_is_served_from_the_repo(self) -> None:
        canvas = ROOT / "p3b" / "canvas"
        self.assertTrue((canvas / "index.html").is_file())
        self.assertTrue((canvas / "litegraph.js").is_file())
        # The canvas writes through the same token-gated API when served.
        html = (canvas / "index.html").read_text(encoding="utf-8")
        self.assertIn("/api/flow", html)
        self.assertIn("__ENGRAM_TOKEN__", html)


class WebSafetyTest(unittest.TestCase):
    """Static guarantees for the M1 audit: fail-closed read-only, one click one
    write, hosts from the server, focus management, and reduced motion."""

    def test_startup_resolves_read_only_before_first_paint(self) -> None:
        text = read_web("js", "app.js")
        # Unknown status must paint read-only, never "writable by default".
        self.assertIn("readOnly: true", text)
        self.assertIn("await refreshStatus();", text)
        self.assertLess(
            text.index("await refreshStatus();"),
            text.rindex("await route();"),
            "the first route() still runs before the read-only status is known",
        )
        status = function_body(text, "refreshStatus")
        self.assertIn("state.readOnly = true", status)  # failure keeps read-only
        self.assertIn("data.read_only === true", status)  # only explicit true

    def test_status_flip_repaints_the_current_view(self) -> None:
        text = read_web("js", "app.js")
        self.assertIn("scheduleViewRefresh()", function_body(text, "refreshStatus"))
        refresh = function_body(text, "scheduleViewRefresh")
        self.assertIn("void route()", refresh)
        self.assertIn("parseHash()", refresh)

    def test_views_use_the_fail_closed_helper(self) -> None:
        for path in sorted((WEB / "views").glob("*.js")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(view=path.name):
                self.assertNotIn("ctx.state?.readOnly", text)
                self.assertNotIn("ctx.state && ctx.state.readOnly", text)
        for name in ("memory.js", "persona.js", "sleep.js"):
            text = read_web("views", name)
            # The helper must receive a state snapshot. memory.js aliases its
            # route context to `viewCtx` because deferred callbacks reassign it.
            self.assertRegex(text, r"isReadOnly\(\w+\.state\)")

    def test_persona_publish_hosts_come_from_the_payload(self) -> None:
        text = read_web("views", "persona.js")
        self.assertNotIn("SUPPORTED_HOSTS", text)
        self.assertIn("data.hosts", text)
        self.assertIn("FALLBACK_HOSTS", text)
        publish = function_body(text, "renderPublishPanel")
        self.assertIn("hostsFrom(data).map", publish)
        self.assertIn("hostsFrom(data)", function_body(text, "renderCreate"))

    def test_mutations_are_single_flight(self) -> None:
        ui = read_web("js", "ui.js")
        guard = function_body(ui, "runOnce")
        self.assertIn("aria-busy", guard)
        self.assertIn("finally", guard)
        self.assertIn("button.disabled", guard)
        self.assertGreaterEqual(read_web("views", "persona.js").count("runOnce("), 8)
        self.assertGreaterEqual(read_web("views", "sleep.js").count("runOnce("), 2)
        self.assertGreaterEqual(read_web("views", "memory.js").count("runOnce("), 2)
        self.assertIn("runOnce(forget", read_web("views", "memory.js"))
        self.assertIn("runOnce(purge", read_web("views", "memory.js"))
        self.assertIn("runOnce(drop", read_web("views", "sleep.js"))

    def test_clickable_rows_are_keyboard_operable(self) -> None:
        table = function_body(read_web("js", "ui.js"), "table")
        self.assertIn('attrs.tabindex = "0"', table)
        self.assertIn('attrs.role = "row"', table)
        self.assertIn('attrs["aria-selected"]', table)
        self.assertIn('event.key !== "Enter"', table)
        self.assertIn("onRowClick(row)", table)

    def test_layers_trap_and_restore_focus(self) -> None:
        ui = read_web("js", "ui.js")
        for helper in ("rememberFocus", "restoreFocus", "trapFocus", "focusFirst"):
            self.assertIn(f"export function {helper}(", ui)
        dialog = function_body(ui, "confirmDialog")
        self.assertIn("rememberFocus()", dialog)
        self.assertIn("trapFocus(dialog", dialog)
        self.assertIn("restoreFocus(opener)", dialog)
        self.assertIn("focusFirst(dialog)", dialog)
        palette = function_body(read_web("js", "app.js"), "openPalette")
        self.assertIn("trapFocus(layer", palette)
        self.assertIn("restoreFocus(opener)", palette)

    def test_navigation_announces_once_and_moves_focus(self) -> None:
        html = read_web("index.html")
        app = read_web("js", "app.js")
        # The view container is a live region is the old bug: every node of a
        # repaint was read aloud. One explicit announcement per navigation.
        self.assertIn('id="view"', html)
        self.assertIn('aria-live="off"', html)
        self.assertIn('id="announcer"', html)
        self.assertIn('role="status" aria-live="polite"', html)
        self.assertIn("export function announce(", read_web("js", "ui.js"))
        route = function_body(app, "route")
        self.assertIn("announce(", route)
        self.assertIn("root.focus({ preventScroll: true })", route)
        # Skip link must not touch location.hash (the router owns it).
        self.assertIn('id="skip-link"', html)
        self.assertIn('<button type="button" class="skip" id="skip-link"', html)
        self.assertNotIn('<a class="skip"', html)

    def test_palette_exposes_its_selection(self) -> None:
        app = read_web("js", "app.js")
        palette = function_body(app, "openPalette")
        # aria-selected alone is invisible to a screen reader: the combobox must
        # point at the highlighted option.
        self.assertIn('aria-activedescendant', palette)
        self.assertIn('role: "combobox"', palette)
        self.assertIn('"aria-controls": "palette-list"', palette)
        self.assertIn("palette-option-", palette)
        commands = app[app.index("const COMMANDS"):app.index("function openPalette")]
        self.assertIn('"接入与宿主"', commands)

    def test_focus_rings_are_not_removed(self) -> None:
        css = read_web("css", "app.css")
        self.assertNotIn("outline: none", css)
        self.assertIn(".palette input:focus-visible", css)
        self.assertIn("tbody tr:focus-visible", css)

    def test_reduced_motion_disables_animations(self) -> None:
        css = read_web("css", "app.css")
        index = css.index("@media (prefers-reduced-motion: reduce)")
        block = css[index:]
        # Reduced motion is a direct state, not a very short animation: with no
        # transition property nothing animates (and 1ms would still schedule a
        # transitionend). Loops are removed outright.
        self.assertIn("animation: none !important", block)
        self.assertIn("transition-property: none !important", block)
        self.assertNotIn("transition-duration", block)
        self.assertNotIn("infinite", css)
        self.assertNotIn("shimmer", css)

    def test_toast_uses_the_motion_token(self) -> None:
        css = read_web("css", "app.css")
        self.assertIn("toast-in var(--dur)", css)
        self.assertNotIn("toast-in 180ms", css)

    def test_toast_is_dismissible_and_pausable(self) -> None:
        ui = read_web("js", "ui.js")
        self.assertIn("toast__close", ui)
        self.assertIn('"aria-label": "关闭通知"', ui)
        # Errors live longer than confirmations; both pause while being read.
        self.assertIn("kind === \"bad\" ? 6000 : 3200", ui)
        self.assertIn('addEventListener("mouseenter"', ui)
        self.assertIn('addEventListener("focusin"', ui)
        # The newest three only: a failure burst must not bury the page.
        self.assertIn("while (host.children.length >= 3)", ui)

    def test_palette_and_dialog_animate_in_and_out(self) -> None:
        css = read_web("css", "app.css")
        app = read_web("js", "app.js")
        ui = read_web("js", "ui.js")
        # Enter and exit for both layers; a removed dialog used to snap away.
        self.assertIn(".palette--open", css)
        self.assertIn(".palette--closing", css)
        self.assertIn("dialog--closing", css)
        self.assertIn("requestAnimationFrame", function_body(app, "openPalette"))
        self.assertIn('classList.add("palette--closing")', app)
        self.assertIn('classList.add("dialog--closing")', ui)
        # Reduced motion takes the direct path; the timer covers a skipped
        # transition so a layer can never be left in the DOM.
        self.assertIn("prefers-reduced-motion: reduce", app)
        self.assertIn("prefers-reduced-motion: reduce", ui)

    def test_view_transition_does_not_fade_the_chrome(self) -> None:
        css = read_web("css", "app.css")
        self.assertIn("view-transition-name: rail;", css)
        self.assertIn("view-transition-name: topbar;", css)
        # Unique names keep the chrome out of the root crossfade; the old
        # snapshot is removed instead of being crossfaded by the UA.
        self.assertIn("::view-transition-old(rail)", css)
        self.assertIn("::view-transition-old(topbar)", css)
        self.assertIn("display: none", css[css.index("::view-transition-old(rail)"):])

    def test_list_feedback_uses_the_fast_token(self) -> None:
        css = read_web("css", "app.css")
        block = css[css.index("list feedback"):css.index("view transition")]
        self.assertIn("var(--dur-fast)", block)
        for selector in (".nav a", ".row-item", ".recall-card", "tbody tr.clickable"):
            self.assertIn(selector, block)
        # The button must animate too: hover/active used to be a hard switch.
        self.assertIn(".btn", block)

    def test_view_transition_failure_does_not_blank_the_page(self) -> None:
        app = read_web("js", "app.js")
        route = function_body(app, "route")
        self.assertIn("updateCallbackDone", route)
        self.assertIn("finished.catch", route)
        self.assertNotIn("startViewTransition(swap).finished", route)

    def test_memory_jk_does_not_leak_from_dialogs(self) -> None:
        text = read_web("views", "memory.js")
        self.assertIn("dialog[open]", text)
        self.assertIn('closest("dialog', text)


class WebInteractionTest(unittest.TestCase):
    """M2-09: list/refresh interactions must not fight each other.

    A selection change used to refetch facets and nodes and reset the pane's
    scroll offset; a slow answer could paint over a newer one; and a malformed
    hash (``#/memory/100%``) could kill routing outright.
    """

    def test_bad_hash_falls_back_to_overview(self) -> None:
        app = read_web("js", "app.js")
        body = function_body(app, "parseHash")
        self.assertIn("try {", body)
        self.assertIn("decodeURIComponent", body)
        catch = body[body.index("catch"):]
        # Malformed percent escapes must not escape as URIError: the fallback
        # is a plain overview location the caller can route normally.
        self.assertIn("fallback: true", catch)
        self.assertIn('view: "overview"', catch)
        route = function_body(app, "route")
        self.assertIn("parsed.fallback", route)
        self.assertIn("fallbackHash", route)

    def test_memory_selection_does_not_refetch_or_jump(self) -> None:
        app = read_web("js", "app.js")
        memory = read_web("views", "memory.js")
        # Exactly one place inside the router may reset the pane's scroll: a real
        # (re)render. The in-place update path must never touch it, and the only
        # other reset is the skip-link handler (guarded below).
        self.assertEqual(function_body(app, "route").count("scrollTop = 0"), 1)
        self.assertEqual(app.count("scrollTop = 0"), 2)
        self.assertNotIn("scrollTop", memory)
        # Same view + same DOM goes through update() instead of a fresh render.
        self.assertIn("mounted.update(ctx)", app)
        self.assertIn('typeof mounted.update === "function"', app)
        update = function_body(memory, "update")
        self.assertIn("viewCtx = nextCtx;", update)
        filters_changed = update[update.index("if (nextKey !== previousKey)"):update.index("} else {")]
        self.assertIn("await refreshFacets();", filters_changed)
        self.assertIn("await loadList();", filters_changed)
        selection_only = update[update.index("} else {"):update.index("if (!nextSelected)")]
        self.assertIn("paintSelection();", selection_only)
        self.assertNotIn("loadList", selection_only)
        # Facets are a session-wide vocabulary: cached, and only 刷新 refetches.
        facets = function_body(memory, "refreshFacets")
        self.assertIn("facetsCache && !force", facets)
        self.assertIn("++facetsSeq", facets)
        self.assertIn("refreshFacets({ force: true })", memory)

    def test_list_and_detail_requests_are_generation_guarded(self) -> None:
        memory = read_web("views", "memory.js")
        list_body = function_body(memory, "loadList")
        self.assertIn("const seq = ++listSeq;", list_body)
        self.assertIn("seq !== listSeq", list_body)
        detail_body = function_body(memory, "loadDetail")
        self.assertIn("const seq = ++detailSeq;", detail_body)
        self.assertIn("seq !== detailSeq", detail_body)
        # `const teardown = () => {...}` is an arrow function, not `function`.
        start = memory.index("const teardown = () => {")
        teardown = memory[start:memory.index("};", start) + 2]
        self.assertIn("listSeq += 1;", teardown)
        self.assertIn("detailSeq += 1;", teardown)
        # A stale answer must also never rewrite the address bar.
        self.assertIn("viewCtx.isCurrent", function_body(memory, "syncHash"))
        self.assertIn("return { teardown, update };", memory)

    def test_hosts_view_clears_before_render(self) -> None:
        hosts = read_web("views", "hosts.js")
        render = function_body(hosts, "render")
        head = render[render.index("{") + 1:]
        self.assertIn("clear(root)", head)
        self.assertLess(head.index("clear(root)"), head.index("root.appendChild(section)"))
        # The retry path re-enters load(), not render(): appending a second
        # render() into the same root is what duplicated the sections.
        self.assertIn("errorPanel(error, () => void load())", hosts)
        self.assertNotIn("errorPanel(error, () => render(", hosts)
        load = function_body(hosts, "load")
        self.assertLess(load.index("clear(status)"), load.index("await api.get"))

    def test_overview_refresh_repaints_its_panels(self) -> None:
        overview = read_web("views", "overview.js")
        self.assertNotIn("on: { click: () => ctx.refreshStatus() }", overview)
        render = function_body(overview, "render")
        self.assertIn("await ctx.refreshStatus();", render)
        self.assertIn("paint(root, data, ctx, reload)", render)
        reload = function_body(overview, "reload")
        self.assertIn('await api.get("/api/overview")', reload)
        self.assertIn("paint(root, data, ctx, reload)", reload)
        self.assertIn('toast("已刷新", "ok")', reload)
        self.assertIn("刷新失败", reload)
        paint = function_body(overview, "paint")
        self.assertIn("runOnce(refreshButton, onRefresh)", paint)

    def test_status_poll_is_cleared_on_unload(self) -> None:
        app = read_web("js", "app.js")
        self.assertIn("const STATUS_POLL_MS = 20000;", app)
        self.assertIn("let statusTimer = 0;", app)
        start = function_body(app, "startStatusPolling")
        self.assertIn("if (statusTimer || unloading) return;", start)
        self.assertIn("document.hidden", start)
        stop = function_body(app, "stopStatusPolling")
        self.assertIn("clearInterval(statusTimer)", stop)
        self.assertIn("statusTimer = 0", stop)
        self.assertIn('addEventListener("pagehide"', app)
        self.assertIn('addEventListener("beforeunload", stopStatusPolling)', app)
        self.assertIn('addEventListener("pageshow"', app)


class ThemeContractTest(unittest.TestCase):
    """The second theme is a boot decision, not a re-render: it must be right
    on the first paint and switchable without losing the route."""

    def setUp(self) -> None:
        self.index = read_web("index.html")
        self.app = read_web("js", "app.js")
        self.boot = read_web("js", "theme-boot.js")
        self.tokens = read_web("css", "tokens.css")
        self.flow = read_web("views", "flow.js")
        self.canvas = (ROOT / "p3b" / "canvas" / "index.html").read_text(encoding="utf-8")

    def test_index_declares_the_server_theme_placeholder(self) -> None:
        self.assertIn('data-theme="__ENGRAM_THEME__"', self.index)
        self.assertNotIn("<script>", self.index, "CSP script-src 'self' forbids inline scripts")

    def test_theme_boot_runs_before_the_first_stylesheet(self) -> None:
        self.assertIn('src="/js/theme-boot.js"', self.index)
        self.assertLess(
            self.index.index("theme-boot.js"), self.index.index('href="/css/tokens.css"')
        )
        self.assertIn("localStorage", self.boot)
        self.assertIn("data-theme-ready", self.boot)
        self.assertNotIn("import ", self.boot, "the boot script must be classic, not a module")

    def test_tokens_declare_exactly_two_theme_blocks(self) -> None:
        self.assertEqual(1, self.tokens.count(":root {"))
        self.assertEqual(1, self.tokens.count(':root[data-theme="light"] {'))
        light = self.tokens[self.tokens.index(':root[data-theme="light"] {'):]
        self.assertEqual(33, len(re.findall(r"--[a-z0-9-]+:", light.split("}")[0])))

    def test_app_switches_theme_without_leaving_local_storage(self) -> None:
        self.assertIn('const THEME_KEY = "engram.theme";', self.app)
        self.assertIn("const THEME_ORDER = [\"dark\", \"light\", \"system\"];", self.app)
        self.assertIn('root.setAttribute("data-theme", resolvedTheme(pref))', self.app)
        self.assertIn("const COMMANDS = [", self.app)
        self.assertIn('主题：浅色", hint: "chrome", run: () => setThemePref("light")', self.app)
        self.assertIn('btn-theme', self.index)

    def test_canvas_receives_the_theme_from_url_and_message(self) -> None:
        self.assertIn('new URLSearchParams(location.search).get("theme")', self.canvas)
        self.assertIn("engram:theme", self.canvas)
        self.assertIn("event.origin !== location.origin", self.canvas)
        self.assertIn(':root[data-theme="light"]', self.canvas)
        self.assertIn("/flow/?theme=", self.flow)
        self.assertIn('type: "engram:theme"', self.flow)

    def test_serve_injects_the_theme_placeholder(self) -> None:
        source = (ROOT / "engram" / "serve.py").read_text(encoding="utf-8")
        self.assertIn('replace("__ENGRAM_THEME__"', source)
        self.assertIn('appearance.get("theme") == "light"', source)
        self.assertIn("_settings_cached", source)


if __name__ == "__main__":
    unittest.main()
