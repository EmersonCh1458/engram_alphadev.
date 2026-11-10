// 模型：本机模型路径（settings.models）、可用性诊断与目录迁移。
// 读取是只读快照；保存和迁移都是显式动作，只提交改动过的键。迁移在本机
// 后端线程里执行，页面按 job_id 轮询进度，不依赖 SSE。

import { api } from "../js/api.js";
import {
  banner, clear, confirmDialog, el, emptyState, errorPanel, fmtBytes, focusFirst, isReadOnly,
  rememberFocus, restoreFocus, runOnce, skeleton, table, toast, trapFocus,
} from "../js/ui.js";

const SOURCE_LABEL = { settings: "设置", template: "模板", default: "默认" };
// Filesystem root for the picker, derived from a path the core reported. A
// hard-coded "C:\\" breaks on every other drive and on non-Windows hosts.
function rootOf(value) {
  const source = String(value || "").replace(/\\/g, "/");
  const match = /^([A-Za-z]:\/|\/)/.exec(source);
  return match ? match[1] : "";
}

export async function render(root, ctx) {
  clear(root);
  const view = createView(root, ctx);
  await view.load();
  return () => view.teardown();
}

function createView(root, ctx) {
  const local = {
    data: null,
    rootField: null,
    serverField: null,
    roleFields: [],
    candidates: { models: [], mmprojs: [] },
    migrateDest: "",
    jobView: null,
    alive: true,
    saving: false,
    jobRunning: false,
    planBox: null,
    jobBox: null,
    scanBox: null,
    scanTimer: 0,
    scanSeq: 0,
    scanFiles: [],
  };

  const countLabel = el("span", { class: "dim text-meta" }, "");
  const saveButton = el("button", {
    class: "btn btn--primary",
    attrs: { type: "button" },
    on: { click: () => void save() },
  }, "保存");
  saveButton.disabled = true;
  const reloadButton = el("button", {
    class: "btn",
    attrs: { type: "button" },
    on: { click: () => void reread() },
  }, "重新读取");

  const head = el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "模型"),
      el("div", { class: "sub" }, "本机模型路径与迁移 · 修改只在点“保存”后写入设置")),
    countLabel,
    reloadButton,
    saveButton);

  const bannerBox = el("div");
  const pathsBox = el("div");
  const rolesBox = el("div");
  const problemsBox = el("div");
  const migrateBox = el("div");
  root.appendChild(head);
  root.appendChild(bannerBox);
  root.appendChild(pathsBox);
  root.appendChild(rolesBox);
  root.appendChild(problemsBox);
  root.appendChild(migrateBox);

  // -- state helpers --------------------------------------------------------

  function locked() {
    return isReadOnly(ctx.state) || Boolean(local.data && local.data.read_only);
  }

  function field(original, kind) {
    return { original: original || "", value: original || "", mode: "auto", kind, input: null };
  }

  function isDirty(item) {
    return item.mode !== "auto" || item.value !== item.original;
  }

  function valueFor(item) {
    if (item.mode === "null") return null;
    if (item.mode === "clear") return "";
    const text = item.value.trim();
    return text ? text : null;
  }

  function countDirty() {
    let count = 0;
    if (local.rootField && isDirty(local.rootField)) count += 1;
    if (local.serverField && isDirty(local.serverField)) count += 1;
    for (const entry of local.roleFields) {
      if (isDirty(entry.path)) count += 1;
      if (entry.mmproj && isDirty(entry.mmproj)) count += 1;
    }
    return count;
  }

  function payload() {
    const body = {};
    if (local.rootField && isDirty(local.rootField)) body.root = valueFor(local.rootField);
    if (local.serverField && isDirty(local.serverField)) body.server_exe = valueFor(local.serverField);
    const paths = {};
    for (const entry of local.roleFields) {
      const patch = {};
      if (isDirty(entry.path)) patch.path = valueFor(entry.path);
      if (entry.mmproj && isDirty(entry.mmproj)) patch.mmproj = valueFor(entry.mmproj);
      if (Object.keys(patch).length) paths[entry.info.name] = patch;
    }
    if (Object.keys(paths).length) body.paths = paths;
    return body;
  }

  function updateDirty() {
    if (!local.alive) return;
    const count = countDirty();
    countLabel.textContent = local.data
      ? (count ? `${count} 项未保存` : "没有改动")
      : "";
    saveButton.disabled = locked() || local.saving || local.jobRunning || count === 0;
    reloadButton.disabled = local.jobRunning;
    for (const node of root.querySelectorAll("[data-write]")) {
      if (node === saveButton) continue;
      if (node.dataset.write === "migrate") {
        node.disabled = locked() || local.jobRunning || !local.data;
      } else {
        node.disabled = locked();
      }
    }
  }

  function buildFields() {
    const data = local.data || {};
    local.rootField = field(data.root, "root");
    local.serverField = field(data.server_exe, "server");
    local.roleFields = (data.roles || []).map((info) => ({
      info,
      path: field(info.path, "path"),
      mmproj: info.mmproj ? field(info.mmproj, "mmproj") : null,
    }));
    if (!local.migrateDest) {
      local.migrateDest = data.root || data.common_root || "";
    }
  }

  // -- data -----------------------------------------------------------------

  async function load() {
    clear(bannerBox);
    clear(rolesBox);
    rolesBox.appendChild(skeleton(3, 3));
    let data;
    try {
      data = await api.get("/api/models");
    } catch (error) {
      if (!local.alive) return;
      clear(rolesBox);
      bannerBox.appendChild(errorPanel(error, () => void load()));
      return;
    }
    if (!local.alive) return;
    local.data = data;
    buildFields();
    paint();
  }

  async function reread() {
    if (countDirty()) {
      const discard = await confirmDialog({
        title: "放弃未保存的改动？",
        message: "重新读取会丢弃尚未保存的路径修改。",
        confirmLabel: "放弃并重新读取",
        danger: true,
      });
      if (!discard) return;
    }
    await reload();
  }

  async function reload() {
    clear(bannerBox);
    let data;
    try {
      data = await api.get("/api/models");
    } catch (error) {
      if (!local.alive) return;
      bannerBox.appendChild(errorPanel(error, () => void reload()));
      return;
    }
    if (!local.alive) return;
    local.data = data;
    local.jobView = null;
    buildFields();
    paint();
  }

  async function save() {
    if (locked() || local.saving) return;
    const body = payload();
    if (!Object.keys(body).length) {
      toast("没有需要保存的改动", "");
      return;
    }
    await runOnce(saveButton, async () => {
      local.saving = true;
      updateDirty();
      try {
        const result = await api.post("/api/models", body);
        if (!local.alive) return;
        local.data = result;
        local.jobView = null;
        buildFields();
        paint();
        const count = (result.changes || []).length;
        toast(`已保存 ${count} 项`, "ok");
      } catch (error) {
        if (!local.alive) return;
        toast(error.message, "bad");
      } finally {
        local.saving = false;
        updateDirty();
      }
    });
    updateDirty();
  }

  // -- painting -------------------------------------------------------------

  function paint() {
    paintBanner();
    paintPaths();
    paintRoles();
    paintProblems();
    paintMigrate();
    updateDirty();
    if (local.data && local.data.root) scheduleScan(0);
  }

  function paintBanner() {
    clear(bannerBox);
    const data = local.data;
    if (locked()) {
      bannerBox.appendChild(banner("控制台处于只读模式：保存与迁移已禁用。", "warn"));
    }
    if (!data.available) {
      bannerBox.appendChild(banner(`模型管道不可用：${data.reason || "原因未知"}`, "bad"));
    }
  }

  function paintPaths() {
    clear(pathsBox);
    const data = local.data;
    const section = el("section", { class: "section" });
    section.appendChild(el("header", {},
      el("h2", {}, "路径"),
      el("span", { class: "count" }, data.available ? "可用" : "不可用")));
    section.appendChild(el("p", { class: "dim text-meta" },
      "相对路径按模型根目录解析。留空表示继承 p3b/config.json 模板。"));
    section.appendChild(pathRow({
      label: "服务端",
      field: local.serverField,
      ok: data.server_exists,
      note: "llama.cpp 服务端可执行文件",
      browse: () => void browseInto(local.serverField, "file"),
    }));
    section.appendChild(pathRow({
      label: "模型根",
      field: local.rootField,
      ok: data.root_exists,
      note: data.common_root ? `当前文件公共目录：${data.common_root}` : "",
      browse: () => void browseInto(local.rootField, "dir").then(() => scheduleScan(0)),
      onInput: () => scheduleScan(),
    }));
    const scanButton = el("button", {
      class: "btn btn--sm",
      attrs: { type: "button" },
      on: { click: () => void scanNow(local.rootField.value) },
    }, "扫描目录");
    section.appendChild(el("div", { class: "toolbar" },
      scanButton,
      el("span", { class: "grow" }),
      el("span", { class: "dim text-meta" },
        "扫描后可在每个角色下用下拉直接选文件")));
    local.scanBox = el("div", { class: "meta dim text-meta mt-1" },
      "未扫描：填写模型根目录后自动扫描");
    section.appendChild(local.scanBox);
    section.appendChild(el("p", { class: "dim mono text-meta mt-2" },
      "设置文件 ", data.settings_path, " · 模板 ", data.config_path));
    pathsBox.appendChild(section);
  }

  function pathRow({ label, field: item, ok, note, browse, onInput }) {
    const input = el("input", {
      class: "input mono",
      attrs: { type: "text", spellcheck: "false", "aria-label": label },
    });
    input.value = item.value;
    item.input = input;
    input.addEventListener("input", () => {
      item.value = input.value;
      item.mode = "auto";
      updateDirty();
      if (onInput) onInput();
    });
    const browseButton = el("button", {
      class: "btn btn--sm",
      attrs: { type: "button" },
      on: { click: browse },
    }, "浏览…");
    // A null path is not an error: the template supplies it. Only a path that
    // is actually set can be "missing".
    const state = item.original
      ? (ok ? ["ok", "存在"] : ["bad", "缺失"])
      : ["muted", "未设置"];
    return el("div", { class: "path-field" },
      el("span", { class: "label" }, label),
      el("div", { class: "path-control" },
        input,
        browseButton,
        el("span", { class: `pill pill--${state[0]}` }, state[1])),
      note ? el("div", { class: "meta dim" }, note) : null);
  }

  function paintRoles() {
    clear(rolesBox);
    const roles = local.data.roles || [];
    const section = el("section", { class: "section" });
    section.appendChild(el("header", {},
      el("h2", {}, "角色"),
      el("span", { class: "count" }, `${roles.length} 个`)));
    if (!roles.length) {
      section.appendChild(emptyState({
        title: "没有可用的角色",
        hint: "检查 p3b/config.json 模板是否声明了模型角色。",
      }));
      rolesBox.appendChild(section);
      return;
    }
    const list = el("div", { class: "rows" });
    for (const entry of local.roleFields) list.appendChild(roleCard(entry));
    section.appendChild(list);
    rolesBox.appendChild(section);
  }

  function roleCard(entry) {
    const info = entry.info;
    const head = el("div", { class: "role-head" },
      el("b", {}, info.name),
      el("span", { class: `pill pill--${info.required ? "accent" : "muted"}` },
        info.required ? "必需" : "可选"),
      el("span", { class: "pill pill--muted" }, SOURCE_LABEL[info.source] || info.source || "—"),
      el("span", { class: `pill pill--${info.exists ? "ok" : "bad"}` },
        info.exists ? "存在" : "缺失"),
      el("span", { class: "grow" }),
      el("span", { class: "dim num" }, fmtBytes(info.size_bytes || 0)));
    const card = el("div", { class: "row-item role-card" },
      head,
      el("div", { class: "mono dim role-path", attrs: { title: info.path || "" } },
        info.path || "（未设置）"));
    card.appendChild(roleField(entry.path, "路径", "path", info.exists, () => syncFromInput(entry, "path")));
    card.appendChild(roleSelect(entry, "选择模型文件", "path"));
    if (entry.mmproj) {
      card.appendChild(roleField(entry.mmproj, "mmproj", "mmproj", info.mmproj_exists,
        () => syncFromInput(entry, "mmproj")));
      card.appendChild(roleSelect(entry, "选择投影文件", "mmproj"));
    }
    return card;
  }

  function roleSelect(entry, label, key) {
    const select = el("select", {
      class: "input mono",
      attrs: { "aria-label": `${entry.info.name} ${label}` },
      dataset: { write: "edit" },
    });
    select.addEventListener("change", () => {
      const item = entry[key];
      const picked = select.value;
      if (!item || !picked) return;
      item.value = picked;
      item.mode = "auto";
      if (item.input) {
        item.input.value = picked;
        item.input.placeholder = "";
      }
      updateDirty();
    });
    entry[`${key}Select`] = select;
    fillSelect(select, key === "path" ? local.candidates.models : local.candidates.mmprojs);
    setSelectValue(select, entry[key] ? entry[key].value : "");
    return el("div", { class: "path-field role-field" },
      el("span", { class: "label" }, label),
      el("div", { class: "path-control" }, select));
  }

  function fillSelect(select, files) {
    clear(select);
    select.appendChild(el("option", { attrs: { value: "" } },
      files.length ? "从扫描结果选择…" : "先扫描模型根目录"));
    for (const file of files) {
      select.appendChild(el("option", { attrs: { value: file.rel_path, title: file.rel_path } },
        `${file.name} · ${fmtBytes(file.size_bytes || 0)}`));
    }
  }

  function setSelectValue(select, value) {
    const text = String(value || "").trim();
    const match = Array.from(select.options).find((option) => option.value === text
      && option.value !== "");
    select.value = match ? match.value : "";
  }

  function roleField(item, label, key, exists, onInput) {
    const input = el("input", {
      class: "input mono",
      attrs: { type: "text", spellcheck: "false", "aria-label": label },
      dataset: { write: "edit" },
    });
    input.value = item.value;
    item.input = input;
    input.addEventListener("input", () => {
      item.value = input.value;
      item.mode = "auto";
      updateDirty();
      if (onInput) onInput();
    });
    const reset = el("button", {
      class: "btn btn--sm btn--ghost",
      attrs: { type: "button" },
      dataset: { write: "edit" },
    }, "还原为模板");
    reset.addEventListener("click", () => {
      item.mode = "null";
      item.value = "";
      input.value = "";
      input.placeholder = "继承模板";
      if (onInput) onInput();
      updateDirty();
    });
    const controls = el("div", { class: "path-control" }, input, reset);
    if (key === "mmproj") {
      controls.appendChild(el("span", { class: `pill pill--${exists ? "ok" : "bad"}` },
        exists ? "存在" : "缺失"));
      const clearButton = el("button", {
        class: "btn btn--sm btn--ghost",
        attrs: { type: "button" },
        dataset: { write: "edit" },
      }, "清空");
      clearButton.addEventListener("click", () => {
        item.mode = "clear";
        item.value = "";
        input.value = "";
        input.placeholder = "不使用 mmproj";
        if (onInput) onInput();
        updateDirty();
      });
      controls.appendChild(clearButton);
    }
    return el("div", { class: "path-field role-field" },
      el("span", { class: "label" }, label),
      controls);
  }

  function paintProblems() {
    clear(problemsBox);
    const problems = local.data.problems || [];
    const section = el("section", { class: "section" });
    section.appendChild(el("header", {},
      el("h2", {}, "问题"),
      el("span", { class: "count" }, `${problems.length} 条`)));
    if (!problems.length) {
      section.appendChild(el("p", { class: "dim" }, "没有发现问题。"));
      problemsBox.appendChild(section);
      return;
    }
    const list = el("div", { class: "rows" });
    for (const problem of problems) {
      list.appendChild(el("div", { class: "row-item" },
        el("span", { class: `pill pill--${problem.level === "error" ? "bad" : "warn"}` },
          problem.level === "error" ? "错误" : "警告"),
        el("span", { class: "grow" }, problem.message),
        problem.role ? el("span", { class: "mono faint" }, problem.role) : null));
    }
    section.appendChild(list);
    problemsBox.appendChild(section);
  }

  // -- scanning -------------------------------------------------------------

  function isAbsolutePath(value) {
    return /^[A-Za-z]:[\\/]/.test(value) || value.startsWith("/");
  }

  function setScanSummary(text) {
    if (local.scanBox) local.scanBox.textContent = text;
  }

  function scheduleScan(waitMs = 500) {
    if (!local.alive) return;
    window.clearTimeout(local.scanTimer);
    const root = (local.rootField && local.rootField.value || "").trim();
    if (!root || !isAbsolutePath(root)) {
      // Options scanned under an older root would point at files this root may
      // not contain; drop them instead of offering stale choices.
      dropCandidates();
      setScanSummary(root
        ? "模型根目录需要是绝对路径（如 C:\\models）"
        : "未扫描：填写模型根目录后自动扫描");
      return;
    }
    local.scanTimer = window.setTimeout(() => void scanNow(root), waitMs);
  }

  function dropCandidates() {
    if (!local.candidates.models.length && !local.candidates.mmprojs.length) return;
    local.candidates = { models: [], mmprojs: [] };
    local.scanFiles = [];
    for (const entry of local.roleFields) syncCandidates(entry);
  }

  async function scanNow(rootText) {
    if (!local.alive) return;
    const root = String(rootText || "").trim();
    if (!root) {
      setScanSummary("先填写模型根目录");
      return;
    }
    if (!isAbsolutePath(root)) {
      setScanSummary("模型根目录需要是绝对路径（如 C:\\models）");
      return;
    }
    const seq = ++local.scanSeq;
    setScanSummary(`正在扫描 ${root}…`);
    let result;
    try {
      result = await api.get("/api/models/scan", { root });
    } catch (error) {
      if (!local.alive || seq !== local.scanSeq) return;
      local.scanFiles = [];
      local.candidates = { models: [], mmprojs: [] };
      for (const entry of local.roleFields) syncCandidates(entry);
      setScanSummary(`扫描失败：${error.message}`);
      return;
    }
    if (!local.alive || seq !== local.scanSeq) return;
    local.scanFiles = result.files || [];
    local.candidates = {
      models: local.scanFiles.filter((file) => !file.is_mmproj),
      mmprojs: local.scanFiles.filter((file) => file.is_mmproj),
    };
    for (const entry of local.roleFields) syncCandidates(entry);
    const models = local.candidates.models.length;
    const mmprojs = local.candidates.mmprojs.length;
    setScanSummary(
      `${result.root}：${models} 个模型`
      + (mmprojs ? `、${mmprojs} 个投影` : "")
      + (result.truncated ? "（结果已截断）" : ""));
  }

  function syncCandidates(entry) {
    if (entry.pathSelect) {
      fillSelect(entry.pathSelect, local.candidates.models);
      setSelectValue(entry.pathSelect, entry.path.value);
    }
    if (entry.mmprojSelect) {
      fillSelect(entry.mmprojSelect, local.candidates.mmprojs);
      setSelectValue(entry.mmprojSelect, entry.mmproj ? entry.mmproj.value : "");
    }
  }

  function syncFromInput(entry, key) {
    const select = entry[`${key}Select`];
    if (!select) return;
    setSelectValue(select, entry[key] ? entry[key].value : "");
  }

  // -- migration ------------------------------------------------------------

  function paintMigrate() {
    clear(migrateBox);
    const details = el("details", { class: "advanced" },
      el("summary", {}, "高级：把模型文件迁移到新目录"));
    details.appendChild(el("p", { class: "dim text-meta" },
      "把当前模型文件复制到新的根目录并改写设置；移动模式在复制校验通过后删除源文件。"));

    const destInput = el("input", {
      class: "input mono",
      attrs: { type: "text", spellcheck: "false", placeholder: "迁移目标目录（绝对路径）", "aria-label": "迁移目标目录" },
    });
    destInput.value = local.migrateDest;
    destInput.addEventListener("input", () => { local.migrateDest = destInput.value; });
    const destBrowse = el("button", {
      class: "btn btn--sm",
      attrs: { type: "button" },
      on: {
        click: async () => {
          const picked = await picker(local.migrateDest, "dir");
          if (!picked) return;
          local.migrateDest = picked;
          destInput.value = picked;
        },
      },
    }, "浏览…");

    const moveBox = el("input", { attrs: { type: "checkbox" } });
    const overwriteBox = el("input", { attrs: { type: "checkbox" } });
    const previewButton = el("button", {
      class: "btn",
      attrs: { type: "button" },
      dataset: { write: "migrate" },
    }, "预览计划");
    const startButton = el("button", {
      class: "btn btn--danger",
      attrs: { type: "button" },
      dataset: { write: "migrate" },
    }, "开始迁移");
    previewButton.addEventListener("click", () => void preview(moveBox, overwriteBox, previewButton));
    startButton.addEventListener("click", () => void migrate(moveBox, overwriteBox, startButton));

    const destRow = el("div", { class: "path-field" },
      el("span", { class: "label" }, "目标目录"),
      el("div", { class: "path-control" }, destInput, destBrowse));
    const buttons = el("div", { class: "toolbar" },
      el("label", { class: "check" }, moveBox, "移动（复制校验后删除源文件）"),
      el("label", { class: "check" }, overwriteBox, "覆盖已存在文件"),
      el("span", { class: "grow" }),
      previewButton,
      startButton);
    local.planBox = el("div");
    // Progress and the final report are pure status output: expose them as a
    // polite live region instead of leaving the numbers sighted-only (§10).
    local.jobBox = el("div", { attrs: { role: "status", "aria-live": "polite", "aria-atomic": "true" } });
    details.append(destRow, buttons, local.planBox, local.jobBox);
    migrateBox.appendChild(el("section", { class: "section" }, details));
    renderJob();
  }

  async function preview(moveBox, overwriteBox, button) {
    const to = local.migrateDest.trim();
    if (!to) {
      toast("请先填写迁移目标目录", "bad");
      return;
    }
    await runOnce(button, async () => {
      try {
        const result = await api.post("/api/models/migrate", {
          to,
          move: moveBox.checked,
          overwrite: overwriteBox.checked,
          dry_run: true,
        });
        if (!local.alive) return;
        paintPlan(result.plan);
      } catch (error) {
        if (!local.alive) return;
        clear(local.planBox);
        local.planBox.appendChild(errorPanel(error, () => void preview(moveBox, overwriteBox, button)));
      }
    });
    updateDirty();
  }

  async function migrate(moveBox, overwriteBox, button) {
    const to = local.migrateDest.trim();
    if (!to) {
      toast("请先填写迁移目标目录", "bad");
      return;
    }
    const confirmed = await confirmDialog({
      title: "开始迁移",
      message: `把模型文件复制到 ${to}，可能需要复制数 GB，期间请保持控制台打开。`
        + (moveBox.checked ? "移动模式会在复制校验通过后删除源文件。" : ""),
      confirmLabel: "开始迁移",
      danger: true,
    });
    if (!confirmed) return;
    await runOnce(button, async () => {
      try {
        const result = await api.post("/api/models/migrate", {
          to,
          move: moveBox.checked,
          overwrite: overwriteBox.checked,
        });
        if (!local.alive) return;
        paintPlan(result.plan);
        startJob(result.job);
      } catch (error) {
        if (!local.alive) return;
        clear(local.planBox);
        local.planBox.appendChild(errorPanel(error, () => void migrate(moveBox, overwriteBox, button)));
      }
    });
    updateDirty();
  }

  function paintPlan(plan) {
    clear(local.planBox);
    if (!plan) return;
    for (const message of plan.errors || []) {
      local.planBox.appendChild(banner(message, "bad"));
    }
    for (const message of plan.warnings || []) {
      local.planBox.appendChild(banner(message, "warn"));
    }
    const files = plan.files || [];
    local.planBox.appendChild(el("div", { class: "statline" },
      stat("目标目录", plan.dest_root || "—"),
      stat("需要复制", fmtBytes(plan.total_bytes || 0)),
      stat("已存在跳过", fmtBytes(plan.skip_bytes || 0)),
      stat("目标剩余", plan.free_bytes === null || plan.free_bytes === undefined ? "—" : fmtBytes(plan.free_bytes))));
    if (!files.length) {
      local.planBox.appendChild(emptyState({
        title: "没有需要迁移的文件",
        hint: "当前没有解析到模型文件路径；先保存有效的模型路径再迁移。",
      }));
      return;
    }
    local.planBox.appendChild(table({
      label: "迁移计划",
      columns: [
        {
          key: "file", label: "文件",
          render: (row) => el("span", {},
            el("span", { class: "mono" }, row.tail || row.source),
            el("span", { class: "faint ml-2" },
              `${row.role}${row.kind === "mmproj" ? " · mmproj" : ""}`)),
        },
        {
          key: "action", label: "动作",
          render: (row) => el("span", {
            class: `pill pill--${row.action === "copy" ? "info" : row.action === "skip" ? "muted" : "bad"}`,
          }, row.action === "copy" ? "复制" : row.action === "skip" ? "已存在" : "冲突"),
        },
        {
          key: "size", label: "大小", align: "right",
          render: (row) => el("span", { class: "num" }, fmtBytes(row.size || 0)),
        },
      ],
      rows: files,
      rowKey: (row) => `${row.role}:${row.kind}:${row.target}`,
    }));
  }

  function stat(label, value, note) {
    return el("div", { class: "stat" },
      el("div", { class: "label" }, label),
      el("div", { class: "value" }, value),
      note ? el("div", { class: "note" }, note) : null);
  }

  function startJob(job) {
    local.jobRunning = true;
    local.jobView = { job };
    renderJob();
    updateDirty();
    void pollJob(job.job_id);
  }

  async function pollJob(jobId) {
    let misses = 0;
    while (local.alive && local.jobRunning) {
      await delay(1000);
      if (!local.alive || !local.jobRunning) return;
      let snapshot;
      try {
        snapshot = await api.get(`/api/models/migrate/${encodeURIComponent(jobId)}`);
        misses = 0;
      } catch (error) {
        misses += 1;
        if (misses < 3) continue;
        local.jobRunning = false;
        local.jobView = { job: { status: "failed", error: error.message } };
        renderJob();
        updateDirty();
        return;
      }
      if (!local.alive || !local.jobRunning) return;
      local.jobView = { job: snapshot.job };
      if (snapshot.job.status === "running") {
        renderJob();
        continue;
      }
      local.jobRunning = false;
      updateDirty();
      if (snapshot.job.status === "done") {
        toast("迁移完成", "ok");
        await reload();
      } else {
        renderJob();
        toast(snapshot.job.error || "迁移失败", "bad");
      }
      return;
    }
  }

  function renderJob() {
    if (!local.jobBox) return;
    clear(local.jobBox);
    if (!local.jobView) return;
    const job = local.jobView.job;
    if (job.status === "running") {
      local.jobBox.appendChild(el("div", { class: "migrate-progress" },
        progressBar(job.bytes_done || 0, job.bytes_total || 0,
          `${fmtBytes(job.bytes_done || 0)} / ${fmtBytes(job.bytes_total || 0)}`),
        progressBar(job.files_done || 0, job.files_total || 0,
          `${job.files_done || 0} / ${job.files_total || 0} 个文件`),
        el("p", { class: "dim text-meta" },
          "正在处理 ", el("span", { class: "mono" }, job.current || "…"))));
      return;
    }
    const report = job.report || {};
    if (job.status === "done") {
      local.jobBox.appendChild(banner(
        `迁移完成：${job.files_done || 0}/${job.files_total || 0} 个文件，`
        + `${fmtBytes(job.bytes_done || 0)}。`, "ok"));
    } else {
      local.jobBox.appendChild(errorPanel({ message: job.error || report.error || "迁移失败" }));
    }
    if (report.deleted && report.deleted.length) {
      local.jobBox.appendChild(pathList("已删除源文件", report.deleted, "ok"));
    }
    if (report.kept && report.kept.length) {
      local.jobBox.appendChild(pathList("保留（未能删除）", report.kept, "warn"));
    }
  }

  function progressBar(done, total, label) {
    const ratio = total > 0 ? Math.max(0, Math.min(1, done / total)) : 0;
    return el("div", { class: "bar" },
      el("span", {}, label),
      el("span", { class: "track" },
        el("span", { class: "fill", attrs: { style: `width:${(ratio * 100).toFixed(1)}%` } })),
      el("span", { class: "n" }, `${Math.round(ratio * 100)}%`));
  }

  function pathList(title, items, kind) {
    const section = el("section", { class: "section" },
      el("header", {},
        el("h3", {}, title),
        el("span", { class: "count" }, `${items.length}`)));
    const list = el("div", { class: "rows" });
    for (const item of items) {
      list.appendChild(el("div", { class: "row-item" },
        el("span", { class: `pill pill--${kind === "ok" ? "ok" : "warn"}` }, kind === "ok" ? "删除" : "保留"),
        el("span", { class: "mono text-meta mono-wrap" }, item)));
    }
    section.appendChild(list);
    return section;
  }

  // -- directory picker -----------------------------------------------------

  function browseInto(item, mode) {
    return (async () => {
      const start = item.value.trim() || local.data.root || local.data.common_root || "";
      const picked = await picker(start, mode);
      if (!picked) return;
      item.value = picked;
      item.mode = "auto";
      if (item.input) item.input.value = picked;
      updateDirty();
    })();
  }

  function picker(startPath, mode) {
    return new Promise((resolve) => {
      const opener = rememberFocus();
      const dialog = el("dialog", { attrs: { "aria-label": mode === "dir" ? "选择目录" : "选择文件" } });
      let settled = false;
      let current = "";
      const finish = (value) => {
        if (settled) return;
        settled = true;
        dialog.close();
        dialog.remove();
        restoreFocus(opener);
        resolve(value);
      };
      const rootsRow = el("div", { class: "picker-roots" });
      const currentLine = el("div", { class: "mono picker-path" }, "读取中…");
      const list = el("div", { class: "rows picker-list" });
      const parentButton = el("button", {
        class: "btn btn--sm",
        attrs: { type: "button" },
        on: { click: () => void navigate(upFrom(current)) },
      }, "↑ 上一级");
      parentButton.disabled = true;
      const chooseButton = el("button", {
        class: "btn btn--primary",
        attrs: { type: "button" },
      }, "选择当前目录");
      const cancelButton = el("button", {
        class: "btn",
        attrs: { type: "button" },
        on: { click: () => finish(null) },
      }, "取消");

      const body = el("div", { class: "dialog-body" },
        rootsRow, currentLine,
        el("div", { class: "toolbar" }, parentButton, el("span", { class: "grow" })),
        list,
        el("div", { class: "picker-hint dim" },
          mode === "dir"
            ? "点击目录进入，底部按钮选择当前目录。"
            : "点击 .gguf 直接选中；列表只展示目录与 .gguf，服务端可执行文件可在下方按文件名指定。"));
      const foot = el("div", { class: "dialog-foot" });
      if (mode === "dir") {
        chooseButton.addEventListener("click", () => {
          if (current) finish(current);
        });
        chooseButton.disabled = true;
        foot.appendChild(chooseButton);
      } else {
        const nameInput = el("input", {
          class: "input mono",
          attrs: { type: "text", spellcheck: "false", placeholder: "或输入文件名，如 llama-server.exe" },
        });
        const useName = el("button", {
          class: "btn",
          attrs: { type: "button" },
          on: {
            click: () => {
              const name = nameInput.value.trim();
              if (!name || !current) return;
              if (name.includes("\\") || name.includes("/")) finish(name);
              else finish(joinPath(current, name));
            },
          },
        }, "使用文件名");
        foot.appendChild(el("div", { class: "path-control picker-name" }, nameInput, useName));
      }
      foot.appendChild(cancelButton);

      dialog.appendChild(el("div", { class: "dialog-head" }, el("h2", {}, mode === "dir" ? "选择目录" : "选择文件")));
      dialog.appendChild(body);
      dialog.appendChild(foot);
      dialog.addEventListener("keydown", (event) => {
        if (trapFocus(dialog, event)) event.stopPropagation();
      });
      dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        finish(null);
      });
      document.body.appendChild(dialog);
      dialog.showModal();
      focusFirst(dialog);

      const rootsFallback = rootOf(local.data?.root || local.data?.common_root
        || local.data?.settings_path || local.data?.config_path);
      async function navigate(target) {
        const path = target || rootsFallback;
        clear(list);
        list.appendChild(el("div", { class: "empty" }, "读取中…"));
        let result;
        try {
          result = await api.get("/api/models/browse", { path });
        } catch (error) {
          if (error.code === "bad_path" && path !== rootsFallback) {
            current = "";
            chooseButton.disabled = true;
            currentLine.textContent = "该目录不存在，已回到磁盘根。";
            await navigate(rootsFallback);
            return;
          }
          clear(list);
          list.appendChild(errorPanel(error, () => void navigate(path)));
          return;
        }
        if (settled) return;
        current = result.path || path;
        currentLine.textContent = current;
        parentButton.disabled = !result.parent;
        clear(rootsRow);
        for (const rootPath of result.roots || []) {
          rootsRow.appendChild(el("button", {
            class: "btn btn--sm",
            attrs: { type: "button" },
            on: { click: () => void navigate(rootPath) },
          }, rootPath));
        }
        if (mode === "dir") chooseButton.disabled = false;
        clear(list);
        const entries = (result.entries || [])
          .filter((entry) => mode === "file" || entry.is_dir)
          .sort((left, right) => {
            if (left.is_dir !== right.is_dir) return left.is_dir ? -1 : 1;
            return String(left.name).localeCompare(String(right.name), "zh-CN");
          });
        if (!entries.length) {
          list.appendChild(el("div", { class: "empty" },
            mode === "dir" ? "这个目录下没有子目录。" : "没有目录或 .gguf 文件。"));
          return;
        }
        for (const entry of entries) {
          list.appendChild(el("button", {
            class: "row-item picker-item",
            attrs: { type: "button" },
            on: {
              click: () => {
                if (entry.is_dir) void navigate(entry.path);
                else finish(entry.path);
              },
            },
          },
          el("span", { class: "grow mono" }, entry.is_dir ? `${entry.name}\\` : entry.name),
          el("span", { class: "meta" }, entry.is_dir ? "目录" : fmtBytes(entry.size_bytes || 0))));
        }
      }

      // A file field starts in its own directory; a directory field starts at
      // the directory itself.
      const initial = mode === "file" && startPath ? upFrom(startPath) : startPath;
      void navigate(initial || ROOTS_FALLBACK);
    });
  }

  function upFrom(path) {
    if (!path) return "";
    const cleaned = path.replace(/[\\/]+$/, "");
    const index = Math.max(cleaned.lastIndexOf("\\"), cleaned.lastIndexOf("/"));
    if (index <= 0) {
      // "C:" has no parent above the drive root; on POSIX "/home" goes to "/".
      return index === 0 && cleaned.startsWith("/") ? "/" : "";
    }
    const parent = cleaned.slice(0, index);
    return /^[A-Za-z]:$/.test(parent) ? `${parent}\\` : parent;
  }

  function joinPath(dir, name) {
    const separator = dir.includes("\\") ? "\\" : "/";
    return dir.endsWith("\\") || dir.endsWith("/") ? `${dir}${name}` : `${dir}${separator}${name}`;
  }

  // -- lifecycle ------------------------------------------------------------

  function teardown() {
    local.alive = false;
    local.jobRunning = false;
  }

  return { load, teardown };
}

function delay(ms) {
  return new Promise((resolve) => { window.setTimeout(resolve, ms); });
}
