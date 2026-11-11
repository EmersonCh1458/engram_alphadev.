// Persona: the rendered text a host would inject, its version history, and the
// managed-block publish flow (plan → apply → verify) with a real byte diff.

import { api } from "../js/api.js";
import {
  clear, confirmDialog, copyText, disableAll, el, emptyState, errorPanel, isReadOnly,
  relTime, runOnce, statusPill, table, toast,
} from "../js/ui.js";

// The server owns the host registry (model.HOSTS) and sends it with
// /api/persona. The console must not ship its own copy: the old hardcoded
// three-host list silently hid the other hosts from the publish panel. This
// fallback only applies if an older server sends no `hosts` array at all.
const FALLBACK_HOSTS = ["dsh", "claude-code", "codex"];

function hostsFrom(data) {
  const hosts = data && Array.isArray(data.hosts)
    ? data.hosts.filter((host) => typeof host === "string" && host.trim())
    : [];
  return hosts.length ? hosts : FALLBACK_HOSTS;
}

// Unsaved persona edits are the one thing on this page that a stray click on
// the rail can throw away: one gate records the dirt, and the view asks before
// any in-app link leaves the page (plus a native prompt on tab close).
const editGate = { dirty: false };

function markWrite(...controls) {
  for (const control of controls) if (control) control.setAttribute("data-write", "");
}

async function navigateAway(href, ctx) {
  if (editGate.dirty) {
    const leave = await confirmDialog({
      title: "放弃未保存的改动？",
      message: "本页还有未保存的人格字段修改，离开会丢弃它们。",
      confirmLabel: "放弃并离开",
      danger: true,
    });
    if (!leave) return;
    editGate.dirty = false;
  }
  ctx.navigate(href);
}

export async function render(root, ctx) {
  clear(root);
  editGate.dirty = false;
  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "人格与发布"),
      el("div", { class: "sub" }, "人格是你对助手做的声明，所以由你写：新建先落草稿，点「启用」才进入注入；发布到宿主文件是另一步。"))));

  let data;
  try {
    data = await api.get("/api/persona");
  } catch (error) {
    root.appendChild(errorPanel(error, () => void render(root, ctx)));
    return;
  }
  root.appendChild(renderCreate(data, ctx));
  for (const persona of data.personas || []) {
    root.appendChild(renderPersona(persona, data, ctx));
  }
  root.appendChild(renderPublishPanel(data, ctx));

  // Capture phase: any in-app link (rail, breadcrumb, row) that would change
  // the hash is checked before the router hears about it.
  const onDocumentClick = (event) => {
    if (!editGate.dirty) return;
    const target = event.target instanceof Element ? event.target : null;
    const anchor = target ? target.closest('a[href^="#"]') : null;
    if (!anchor) return;
    const href = anchor.getAttribute("href");
    if (!href || href === location.hash) return;
    event.preventDefault();
    event.stopPropagation();
    void navigateAway(href, ctx);
  };
  const onBeforeUnload = (event) => {
    if (!editGate.dirty) return;
    event.preventDefault();
    event.returnValue = "有未保存的人格改动";
    return "有未保存的人格改动";
  };
  document.addEventListener("click", onDocumentClick, true);
  window.addEventListener("beforeunload", onBeforeUnload);
  return () => {
    document.removeEventListener("click", onDocumentClick, true);
    window.removeEventListener("beforeunload", onBeforeUnload);
    editGate.dirty = false;
  };
}

function renderPersona(persona, data, ctx) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, `persona · ${persona.host || "未绑定宿主"}`),
    el("span", { class: "count" }, `v${persona.version ?? "—"} · ${persona.effective_mode || persona.mode}`),
    el("span", { class: "spacer" }),
    statusPill(persona.status)));

  if (persona.error) {
    section.appendChild(el("div", { class: "banner" }, persona.error));
  }
  const live = persona.status === "active";
  const editable = persona.status === "draft" || live;
  if (persona.status === "draft") {
    const activate = el("button", { class: "btn btn--sm" }, "启用（进入注入）");
    // runOnce also covers the confirm dialog: a double click must not stack two
    // "启用?" dialogs (or fire the POST twice) while the first is open.
    activate.addEventListener("click", () => runOnce(activate, async () => {
      const ok = await confirmDialog({
        title: "启用这份人格？",
        message: "启用后这块身份文案会进入该宿主的每一轮 prompt。之后仍可在本页编辑，每次保存生成新版本。",
        confirmLabel: "启用",
      });
      if (!ok) return;
      try {
        const result = await api.post(`/api/persona/${encodeURIComponent(persona.host)}/activate`, {});
        toast(`已启用（v${result.version}）`, "ok");
        void navigateAway("#/persona", ctx);
        ctx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    }));
    section.appendChild(el("div", { class: "banner banner--warn" },
      el("span", { class: "grow" }, "这是草稿：还没有进入任何宿主的注入。确认内容后再启用。"),
      activate));
  }

  // Lifecycle: retire keeps the row (one persona per host) so restore is always
  // possible; without it a retired persona left the host with no way back.
  const lifecycle = el("div", {
    class: "actions",
    attrs: { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0 2px" },
  });
  if (live) {
    const retire = el("button", { class: "btn btn--sm" }, "停用");
    retire.addEventListener("click", () => runOnce(retire, async () => {
      const ok = await confirmDialog({
        title: "停用这份人格？",
        message: "停用后它不再进入注入，版本历史保留；随时可以在本页「恢复为草稿」。",
        confirmLabel: "停用",
      });
      if (!ok) return;
      try {
        const result = await api.post(`/api/persona/${encodeURIComponent(persona.host)}/retire`, {
          reason: "console retire",
        });
        toast(`已停用（v${result.version}）`, "ok");
        void navigateAway("#/persona", ctx);
        ctx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    }));
    lifecycle.appendChild(el("span", { class: "dim" }, "生效中：这块文案会进入每一轮 prompt。"));
    lifecycle.appendChild(retire);
  }
  if (persona.status === "deprecated" || persona.status === "expired") {
    const restore = el("button", { class: "btn btn--sm" }, "恢复为草稿");
    restore.addEventListener("click", () => runOnce(restore, async () => {
      try {
        const result = await api.post(
          `/api/persona/${encodeURIComponent(persona.host)}/restore`, {},
        );
        toast(`已恢复为草稿（v${result.version}），确认后启用`, "ok");
        void navigateAway("#/persona", ctx);
        ctx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    }));
    lifecycle.appendChild(el("span", { class: "dim" }, "已停用：不进入注入，版本与哈希都还在。"));
    lifecycle.appendChild(restore);
  }
  if (lifecycle.children.length) section.appendChild(lifecycle);

  const two = el("div", { class: "two-col" });
  const rendered = el("div", {});
  rendered.appendChild(el("div", { class: "dim", attrs: { style: "margin-bottom:6px" } }, "渲染结果（宿主会收到的原文）"));
  rendered.appendChild(el("pre", { class: "pre", attrs: { style: "max-height:380px" } }, persona.rendered || "（空）"));
  rendered.appendChild(el("div", { class: "actions" },
    el("button", { class: "btn btn--sm", on: { click: () => copyText(persona.rendered || "") } }, "复制")));
  two.appendChild(rendered);

  const controls = el("div", {});
  const modeSelect = el("select", { class: "select", attrs: { "aria-label": "模式", style: "max-width:160px" } },
    ...(data.modes || ["work", "roleplay"]).map((mode) => el("option", { value: mode }, mode)));
  modeSelect.value = persona.effective_mode || "work";
  const applyMode = el("button", { class: "btn" }, "切换模式");
  applyMode.addEventListener("click", () => runOnce(applyMode, async () => {
    try {
      const result = await api.post(`/api/persona/${encodeURIComponent(persona.host)}/mode`, { mode: modeSelect.value });
      toast(`已切到 ${modeSelect.value}（v${result.version}）`, "ok");
      void navigateAway("#/persona", ctx);
      ctx.refreshStatus();
    } catch (error) {
      toast(error.message, "bad");
    }
  }));

  const overlaySelect = el("select", { class: "select", attrs: { "aria-label": "扮演层", style: "max-width:220px" } },
    el("option", { value: "" }, "选择扮演层…"),
    ...(data.overlays || [])
      .filter((overlay) => overlay.status === "active")
      .map((overlay) => el("option", { value: overlay.id }, overlay.name || overlay.id)));
  const applyOverlay = el("button", { class: "btn" }, "挂载");
  applyOverlay.addEventListener("click", () => {
    if (!overlaySelect.value) { toast("先选一个扮演层", "bad"); return; }
    void runOnce(applyOverlay, async () => {
      try {
        await api.post(`/api/persona/${encodeURIComponent(persona.host)}/overlay`, { action: "apply", overlay_id: overlaySelect.value });
        toast("扮演层已挂载（需切到 roleplay 模式才渲染）", "ok");
        void navigateAway("#/persona", ctx);
      } catch (error) {
        toast(error.message, "bad");
      }
    });
  });
  const clearOverlay = el("button", { class: "btn" }, "卸下");
  clearOverlay.addEventListener("click", () => runOnce(clearOverlay, async () => {
    try {
      await api.post(`/api/persona/${encodeURIComponent(persona.host)}/overlay`, { action: "clear" });
      toast("扮演层已卸下", "ok");
      void navigateAway("#/persona", ctx);
    } catch (error) {
      toast(error.message, "bad");
    }
  }));

  if (!live) {
    // Mode and overlay only mean something for a live persona: offering the
    // buttons on a draft would produce a 400 the user cannot act on.
    controls.appendChild(el("div", { class: "dim" },
      "模式与扮演层在启用后才可操作：草稿还没有进入任何宿主的注入。"));
  } else {
    controls.appendChild(el("div", { class: "dim", attrs: { style: "margin-bottom:6px" } }, "模式"));
    controls.appendChild(el("div", { class: "toolbar" }, modeSelect, applyMode));
    controls.appendChild(el("div", { class: "dim", attrs: { style: "margin:12px 0 6px" } }, `扮演层${persona.overlay ? `（已挂载 ${persona.overlay.id}）` : ""}`));
    controls.appendChild(el("div", { class: "toolbar" }, overlaySelect, applyOverlay, clearOverlay));
  }
  markWrite(modeSelect, applyMode, overlaySelect, applyOverlay, clearOverlay);
  if (persona.overlay?.budget) {
    controls.appendChild(el("div", { class: "faint", attrs: { style: "font-size:12px" } },
      `扮演层预算 ${persona.overlay.budget} token`));
  }
  controls.appendChild(el("div", { class: "dim", attrs: { style: "margin:12px 0 6px" } }, "版本"));
  const versions = persona.versions || [];
  controls.appendChild(versions.length ? table({
    label: "人格版本",
    columns: [
      { key: "version", label: "#", align: "right" },
      { key: "mode", label: "模式" },
      { key: "hash", label: "hash", render: (row) => el("span", { class: "mono" }, String(row.hash).slice(0, 10)) },
      { key: "created_at", label: "时间", render: (row) => relTime(row.created_at) },
    ],
    rows: versions,
    rowKey: (row) => `${row.version}-${row.hash}`,
  }) : el("div", { class: "dim" }, "还没有版本快照。"));
  two.appendChild(controls);
  section.appendChild(two);
  markWrite(activate, retire, restore);
  disableAll(section, isReadOnly(ctx.state));
  if (isReadOnly(ctx.state)) section.appendChild(el("span", { class: "pill pill--warn" }, "只读模式"));
  if (editable) {
    section.appendChild(renderEditor(persona, ctx));
  }
  return section;
}

// -- authoring --------------------------------------------------------------

// The thin persona fields (PLAN §3). The form edits only these; the server's
// normalizer fills the rest, so the console never invents identity content.
function personaFields(body) {
  const value = body || {};
  const identity = value.identity || {};
  const voice = value.voice || {};
  const style = value.working_style || {};
  return {
    name: identity.name || "",
    role: identity.role || "",
    tone: voice.tone || "direct",
    language: voice.language || "zh",
    verbosity: voice.verbosity || "concise",
    autonomy: style.autonomy || "confirm",
    verification: style.verification || "verify",
    planFirst: Boolean(style.plan_first),
    values: (value.values || []).join("\n"),
    boundaries: (value.boundaries || []).join("\n"),
  };
}

function bodyFrom(draft) {
  const lines = (text) => String(text || "").split("\n").map((line) => line.trim()).filter(Boolean);
  return {
    identity: { name: String(draft.name || "").trim(), role: String(draft.role || "").trim() },
    voice: {
      tone: String(draft.tone || "").trim(),
      language: String(draft.language || "").trim(),
      verbosity: String(draft.verbosity || "").trim(),
    },
    working_style: {
      autonomy: String(draft.autonomy || "").trim(),
      verification: String(draft.verification || "").trim(),
      plan_first: Boolean(draft.planFirst),
    },
    values: lines(draft.values),
    boundaries: lines(draft.boundaries),
  };
}

function labeled(label, control) {
  // A narrow label wrapped onto two lines ("验证习惯" over "verification") looked
  // like a layout bug; keep it on one line and give the control room.
  return el("div", { class: "toolbar", attrs: { style: "gap:12px;align-items:center" } },
    el("span", {
      class: "dim",
      attrs: { style: "min-width:150px;white-space:nowrap;flex:0 0 auto" },
    }, label),
    control);
}

function textBox(label, value, onChange, attrs = {}) {
  const input = el("input", { class: "input", attrs: { "aria-label": label, ...attrs } });
  input.value = value ?? "";
  input.addEventListener("input", () => onChange(input.value));
  return input;
}

function areaBox(label, value, onChange) {
  const area = el("textarea", { class: "textarea", attrs: { "aria-label": label, rows: "3" } });
  area.value = value ?? "";
  area.addEventListener("input", () => onChange(area.value));
  return area;
}

function checkBox(label, checked, onChange) {
  const input = el("input", { attrs: { type: "checkbox", "aria-label": label } });
  input.checked = Boolean(checked);
  input.addEventListener("change", () => onChange(input.checked));
  return el("label", { class: "toolbar" }, input, el("span", { class: "dim" }, label));
}

function renderCreate(data, ctx) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "新建人格"),
    el("span", { class: "count" }, "先落草稿 · 启用后才注入")));

  const hosts = hostsFrom(data);
  const taken = new Set((data.personas || []).map((persona) => persona.host));
  const free = hosts.filter((host) => !taken.has(host));
  if (!free.length) {
    section.appendChild(emptyState({
      title: "每个宿主都有人格了",
      hint: "独立性约定：一个宿主只有一份人格（DB 唯一索引兜底）。"
        + "已停用的人格在下方卡片上点「恢复为草稿」就能继续编辑。",
      command: "python -m engram persona show --host dsh",
    }));
    return section;
  }

  const hostSelect = el("select",
    { class: "select", attrs: { "aria-label": "宿主", style: "max-width:160px" } },
    ...free.map((host) => el("option", { value: host }, host)));
  const draft = { name: "", role: "" };
  const nameInput = textBox("名字", draft.name, (value) => { draft.name = value; }, { placeholder: "例如 灵枢" });
  const roleInput = textBox("角色", draft.role, (value) => { draft.role = value; }, { placeholder: "例如 助手" });
  const create = el("button", { class: "btn" }, "新建草稿");
  create.addEventListener("click", () => {
    if (!draft.name.trim()) { toast("先填名字", "bad"); return; }
    void runOnce(create, async () => {
      try {
        const result = await api.post("/api/persona", {
          host: hostSelect.value,
          name: draft.name.trim(),
          role: draft.role.trim(),
        });
        toast(`已建草稿 ${result.id}`, "ok");
        void navigateAway("#/persona", ctx);
        ctx.refreshStatus();
      } catch (error) {
        toast(error.message, "bad");
      }
    });
  });

  section.appendChild(labeled("宿主", hostSelect));
  section.appendChild(labeled("名字", nameInput));
  section.appendChild(labeled("角色", roleInput));
  section.appendChild(el("div", { class: "actions" }, create,
    el("span", { class: "dim" }, "身份文案属于你的决策，控制台不会替你编造内容。")));
  markWrite(hostSelect, nameInput, roleInput, create);
  disableAll(section, isReadOnly(ctx.state));
  if (isReadOnly(ctx.state)) section.appendChild(el("span", { class: "pill pill--warn" }, "只读模式"));
  return section;
}

function renderEditor(persona, ctx) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "编辑字段"),
    el("span", { class: "count" },
      persona.status === "draft" ? "草稿（未生效）" : "生效中 · 保存会生成新版本")));

  const draft = personaFields(persona.body);
  const bind = (key) => (value) => { draft[key] = value; };
  const controls = [
    labeled("名字", textBox("名字", draft.name, bind("name"))),
    labeled("角色", textBox("角色", draft.role, bind("role"))),
    labeled("语气 tone", textBox("语气", draft.tone, bind("tone"))),
    labeled("语言 language", textBox("语言", draft.language, bind("language"))),
    labeled("篇幅 verbosity", textBox("篇幅", draft.verbosity, bind("verbosity"))),
    labeled("自主度 autonomy", textBox("自主度", draft.autonomy, bind("autonomy"))),
    labeled("验证习惯 verification", textBox("验证习惯", draft.verification, bind("verification"))),
    checkBox("先给计划 plan_first", draft.planFirst, bind("planFirst")),
    labeled("价值观 values", areaBox("价值观（一行一条）", draft.values, bind("values"))),
    labeled("边界 boundaries", areaBox("边界（一行一条）", draft.boundaries, bind("boundaries"))),
  ];
  for (const control of controls) section.appendChild(control);

  // Live preview through the same Core renderer the host uses; debounced so a
  // fast typist does not fire one request per keystroke.
  const previewNote = el("div", { class: "dim", attrs: { style: "margin-top:6px" } });
  const dirtyNote = el("span", { class: "pill pill--warn" }, "未保存");
  dirtyNote.hidden = true;
  const saveBanner = el("div");
  const previewBox = el("pre", { class: "pre", attrs: { style: "max-height:220px;display:none" } });
  let previewTimer = null;
  const schedulePreview = () => {
    if (!isReadOnly(ctx.state)) {
      if (previewTimer) clearTimeout(previewTimer);
      previewTimer = setTimeout(async () => {
        try {
          const result = await api.post("/api/persona/preview", {
            host: persona.host, mode: "work", body: bodyFrom(draft),
          });
          previewBox.textContent = result.text;
          previewBox.style.display = "block";
          previewNote.textContent = `预览（未保存）· 约 ${result.tokens} token`;
        } catch (error) {
          previewNote.textContent = "预览不可用：" + error.message;
        }
      }, 250);
    }
  };
  for (const control of section.querySelectorAll("input, textarea")) {
    control.addEventListener("input", schedulePreview);
    control.addEventListener("input", () => {
      editGate.dirty = true;
      dirtyNote.hidden = false;
    });
  }

  const save = el("button", { class: "btn btn--primary" }, "保存");
  save.addEventListener("click", () => runOnce(save, async () => {
    try {
      const result = await api.post(`/api/persona/${encodeURIComponent(persona.host)}`, {
        body: bodyFrom(draft),
        reason: "console edit",
      });
      toast(`已保存（v${result.version}）`, "ok");
      previewBox.style.display = "none";
      previewNote.textContent = "";
      editGate.dirty = false;
      dirtyNote.hidden = true;
      clear(saveBanner);
      void navigateAway("#/persona", ctx);
      ctx.refreshStatus();
    } catch (error) {
      // Save failures belong next to the form (§7: a toast only reports that an
      // action ran, never why it failed).
      clear(saveBanner);
      saveBanner.appendChild(el("div", { class: "banner banner--bad" }, error.message));
    }
  }));
  section.appendChild(el("div", { class: "actions" }, save, dirtyNote,
    el("span", { class: "dim" }, "身份/价值观/边界的复核流程属 P4；这里保存即生成新版本并留下哈希。")));
  section.appendChild(saveBanner);
  section.appendChild(previewNote);
  section.appendChild(previewBox);
  markWrite(save, ...section.querySelectorAll("input, textarea, select"));
  disableAll(section, isReadOnly(ctx.state));
  if (isReadOnly(ctx.state)) section.appendChild(el("span", { class: "pill pill--warn" }, "只读模式"));
  return section;
}

// -- publish ----------------------------------------------------------------

function diffLines(before, after) {
  const a = before.split("\n");
  const b = after.split("\n");
  if (a.length * b.length > 400_000) {
    return { plain: true, a, b };
  }
  const dp = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const rows = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { rows.push({ op: "=", text: a[i] }); i += 1; j += 1; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { rows.push({ op: "-", text: a[i] }); i += 1; }
    else { rows.push({ op: "+", text: b[j] }); j += 1; }
  }
  while (i < a.length) { rows.push({ op: "-", text: a[i] }); i += 1; }
  while (j < b.length) { rows.push({ op: "+", text: b[j] }); j += 1; }
  return { plain: false, rows };
}

function renderDiff(before, after) {
  const diff = diffLines(before || "", after || "");
  const box = el("div", { class: "diff" });
  if (diff.plain) {
    box.appendChild(el("div", {}, el("h3", {}, "变更前"), el("pre", { class: "pre" }, before)));
    box.appendChild(el("div", {}, el("h3", {}, "变更后"), el("pre", { class: "pre" }, after)));
    return box;
  }
  const left = el("div", {});
  const right = el("div", {});
  left.appendChild(el("h3", {}, "变更前"));
  right.appendChild(el("h3", {}, "变更后"));
  const lpre = el("pre", { class: "pre" });
  const rpre = el("pre", { class: "pre" });
  for (const row of diff.rows) {
    if (row.op === "-") {
      lpre.appendChild(el("div", { class: "line-del" }, `- ${row.text}`));
      rpre.appendChild(el("div", { class: "faint" }, " "));
    } else if (row.op === "+") {
      lpre.appendChild(el("div", { class: "faint" }, " "));
      rpre.appendChild(el("div", { class: "line-add" }, `+ ${row.text}`));
    } else {
      lpre.appendChild(el("div", {}, `  ${row.text}`));
      rpre.appendChild(el("div", {}, `  ${row.text}`));
    }
  }
  left.appendChild(lpre);
  right.appendChild(rpre);
  box.appendChild(left);
  box.appendChild(right);
  return box;
}

function renderPublishPanel(data, ctx) {
  const section = el("div", { class: "section" });
  section.appendChild(el("header", {},
    el("h2", {}, "发布到宿主原生面"),
    el("span", { class: "count" }, "受管块 · 块外零改动 · CAS · 备份")));

  // Same source as the create form: the host list the server sends. A
  // hardcoded copy here silently hid every host it did not mention.
  const hostSelect = el("select", { class: "select", attrs: { "aria-label": "发布宿主", style: "max-width:160px" } },
    ...hostsFrom(data).map((host) => el("option", { value: host }, host)));
  const targetInput = el("input", { class: "input", attrs: { placeholder: "目标文件（留空用宿主默认路径）", "aria-label": "目标文件", style: "max-width:420px" } });
  const planButton = el("button", { class: "btn" }, "预览");
  const applyButton = el("button", { class: "btn", attrs: { disabled: "true" } }, "应用");
  const verifyButton = el("button", { class: "btn" }, "校验");
  const out = el("div");

  const path = () => targetInput.value.trim();

  const loadPlan = async () => {
    out.replaceChildren(el("div", { class: "dim" }, "计算中…"));
    try {
      const result = await api.get("/api/publish/plan", { host: hostSelect.value, target: path() });
      clear(out);
      const plan = result.plan;
      out.appendChild(el("dl", { class: "kv" },
        el("dt", {}, "目标"), el("dd", { class: "mono" }, plan.target),
        el("dt", {}, "变更"), el("dd", {}, plan.changed ? "有（会写盘）" : "无（已是最新）"),
        el("dt", {}, "版本"), el("dd", {}, `v${plan.version} · ${plan.mode}`),
        el("dt", {}, "换行"), el("dd", {}, plan.newline),
        el("dt", {}, "块 hash"), el("dd", { class: "mono" }, plan.block_hash)));
      out.appendChild(renderDiff(result.before, result.after));
      applyButton.disabled = !plan.changed;
    } catch (error) {
      clear(out);
      out.appendChild(errorPanel(error, () => planButton.click()));
      applyButton.disabled = true;
    }
  };
  planButton.addEventListener("click", () => runOnce(planButton, loadPlan));

  applyButton.addEventListener("click", () => {
    let written = false;
    void runOnce(applyButton, async () => {
      const ok = await confirmDialog({
        title: "发布受管块？",
        message: "只替换 BEGIN/END ENGRAM PERSONA 之间的内容；会先写备份文件。",
        confirmLabel: "写入",
      });
      if (!ok) return;
      try {
        const result = await api.post("/api/publish/apply", { host: hostSelect.value, target: path() });
        toast(`已发布 v${result.plan.version}（changed=${result.plan.changed}）`, "ok");
        written = true;
      } catch (error) {
        clear(out);
        out.appendChild(el("div", { class: "banner banner--bad" }, error.message));
      }
    }).then(() => {
      // Recompute the plan once the write settled (and focus was restored) so
      // "应用" is not left armed against a diff that no longer exists. Keep it
      // inert until the fresh plan arrives, otherwise a click in this window
      // could apply the already-written block a second time.
      if (written) {
        applyButton.disabled = true;
        void loadPlan();
      }
    });
  });

  verifyButton.addEventListener("click", () => runOnce(verifyButton, async () => {
    try {
      const result = await api.post("/api/publish/verify", { host: hostSelect.value, target: path() });
      clear(out);
      const ok = result.ok !== false;
      // `reason` is the field persona.verify_text() returns; `in_sync` only
      // exists on the success path, so a failure must not claim "in sync".
      const suffix = result.in_sync === false
        ? "（受管块落后于当前版本，需要重新发布）"
        : ok ? "（与当前版本一致）" : "";
      out.appendChild(el("div", { class: `banner ${ok ? "banner--ok" : ""}` },
        `${ok ? "OK" : "FAIL"} · ${result.reason || ""} ${suffix}`));
    } catch (error) {
      clear(out);
      out.appendChild(errorPanel(error, () => verifyButton.click()));
    }
  }));

  const readOnly = isReadOnly(ctx.state);
  markWrite(applyButton);
  disableAll(section, readOnly);
  if (readOnly) applyButton.disabled = true;
  section.appendChild(el("div", { class: "toolbar" }, hostSelect, targetInput, planButton, applyButton, verifyButton,
    readOnly ? el("span", { class: "pill pill--warn" }, "只读模式") : null));
  section.appendChild(out);
  return section;
}
