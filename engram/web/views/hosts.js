// 接入：宿主矩阵与安装状态。Read-only by design - the installer runs in a
// terminal, so the browser never gains a "execute arbitrary command" surface.

import { api } from "../js/api.js";
import { clear, copyText, el, errorPanel, relTime, statusBadge, table, toast } from "../js/ui.js";

export async function render(root) {
  // The retry button re-enters this view with the previous DOM still attached.
  // Clearing here (the shell does the same before a full render) keeps one
  // header/table per page instead of appending a second copy on every retry.
  clear(root);
  const section = el("section", { class: "section" });
  section.appendChild(el("header", {},
    el("h1", {}, "接入"),
    el("span", { class: "dim" }, "宿主检测与安装状态 · 只读")));
  section.appendChild(el("p", { class: "dim text-meta" },
    "安装/撤回在本机终端执行：engram install --host <id> / engram uninstall --host <id>。",
    "这个页面不执行命令。"));

  const status = el("div", { class: "dim" }, "读取中…");
  section.appendChild(status);
  root.appendChild(section);

  async function load() {
    // Replacing the status content synchronously detaches the old retry button
    // before the request starts, so a double click cannot queue two loads.
    clear(status);
    status.appendChild(el("div", { class: "dim" }, "读取中…"));
    let data;
    try {
      data = await api.get("/api/hosts");
    } catch (error) {
      clear(status);
      status.appendChild(errorPanel(error, () => void load()));
      return;
    }
    clear(status);
    paint(data);
  }

  function paint(data) {
    const rows = data.hosts || [];
    status.appendChild(table({
      label: "宿主接入矩阵",
      columns: [
        {
          key: "host", label: "宿主",
          render: (row) => el("span", {},
            el("b", {}, row.label),
            el("span", { class: "mono faint ml-2" }, row.host)),
        },
        {
          key: "detected", label: "检测",
          render: (row) => el("span", { class: "dim" },
            row.detected ? "已安装" : "未安装",
            row.cli ? el("span", { class: "pill pill--ok ml-2" }, "CLI") : null),
        },
        {
          key: "maturity", label: "成熟度",
          render: (row) => statusBadge(row.maturity),
        },
        {
          key: "md", label: "指令文件",
          render: (row) => row.md
            ? el("span", { class: "mono faint", attrs: { title: row.md.path } }, shorten(row.md.path))
            : el("span", { class: "faint" }, "—"),
        },
        {
          key: "mcp", label: "MCP",
          render: (row) => row.mcp
            ? el("span", { class: "dim" },
              row.mcp.format === "guide" ? "引导" : (row.mcp.writable ? "可写" : "引导"),
              row.hook ? el("span", { class: "pill pill--accent ml-2" }, "hook") : null)
            : el("span", { class: "faint" }, "—"),
        },
        {
          key: "installed", label: "状态",
          render: (row) => row.installed
            ? el("span", {}, el("span", { class: "pill pill--ok" }, "已接入"),
              el("span", { class: "faint ml-2" }, relTime(row.installed_at)))
            : el("span", { class: "faint" }, "—"),
        },
        {
          key: "command", label: "命令",
          render: (row) => el("button", {
            class: "btn btn--sm",
            on: {
              // One toast per outcome: copyText resolves on success and only
              // rejects when the clipboard itself is unavailable.
              click: () => {
                void copyText(row.command)
                  .then(() => toast("已复制", "ok"))
                  .catch((error) => toast(error.message, "bad"));
              },
            },
          }, "复制命令"),
        },
      ],
      rows,
      rowKey: (row) => row.host,
    }));

    const installed = rows.filter((row) => row.installed);
    if (installed.length) {
      const detail = el("div", { class: "section" });
      detail.appendChild(el("header", {}, el("h2", {}, "已写入的文件")));
      for (const row of installed) {
        detail.appendChild(el("div", { class: "dim block-label" }, row.label));
        for (const item of row.managed || []) {
          detail.appendChild(el("div", { class: "mono file-row" },
            el("span", { class: "pill pill--muted" }, item.kind || "?"),
            " ",
            item.path || "",
            item.rows ? el("span", { class: "faint" }, " · " + item.rows.join(" + ")) : null));
        }
      }
      status.appendChild(detail);
    }

    const docs = el("p", { class: "dim text-meta mt-3" },
      "每个宿主的检测路径、验证方式与手工步骤见 docs/hosts/。");
    status.appendChild(docs);
  }

  await load();
  return undefined;
}

function shorten(path) {
  if (!path) return "—";
  return path.length > 42 ? "…" + path.slice(-41) : path;
}
