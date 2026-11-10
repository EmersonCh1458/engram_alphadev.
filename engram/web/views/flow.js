// Flow: the litegraph editor stays a separate page (it owns canvas state and
// 1 MB of litegraph); this view embeds it and reports what the CLI validator
// thinks of the same file.

import { api } from "../js/api.js";
import { clear, el, errorPanel, toast } from "../js/ui.js";

export async function render(root, ctx) {
  clear(root);
  root.appendChild(el("div", { class: "page-head" },
    el("div", { class: "grow" },
      el("h1", {}, "睡眠流程"),
      el("div", { class: "sub" }, "画布只编辑 p3b/flow.json，不执行流程；执行永远走 engram flow / engram sleep。"))));

  const info = el("span", { class: "dim" });
  const problems = el("div");
  const iframeWrap = el("div", { class: "iframe-wrap" });

  // The canvas is a separate document; theme it through the URL on load and
  // through a same-origin message when the console switches while embedded.
  const canvasTheme = () => (document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark");
  const iframe = el("iframe", {
    attrs: { src: `/flow/?theme=${encodeURIComponent(canvasTheme())}`, title: "睡眠流程画布" },
  });
  const syncCanvasTheme = () => {
    iframe.contentWindow?.postMessage({ type: "engram:theme", theme: canvasTheme() }, location.origin);
  };
  iframe.addEventListener("load", syncCanvasTheme);
  document.addEventListener("engram:theme", syncCanvasTheme);
  iframeWrap.appendChild(iframe);

  const reload = async () => {
    try {
      const data = await api.get("/api/flow");
      info.textContent = `${data.path} · ${data.nodes} 个阶段`;
      clear(problems);
      if (data.problems?.length) {
        problems.appendChild(el("div", { class: "banner" },
          el("span", { class: "grow" }, `校验未通过：${data.problems.join("；")}`)));
      }
    } catch (error) {
      clear(problems);
      problems.appendChild(errorPanel(error, () => reload()));
    }
  };

  root.appendChild(el("div", { class: "toolbar" },
    el("button", { class: "btn", on: { click: () => reload() } }, "重新校验"),
    el("button", {
      class: "btn",
      on: {
        click: () => {
          iframe.contentWindow?.location.reload();
          toast("画布已重新载入");
        },
      },
    }, "重载画布"),
    el("button", { class: "btn", on: { click: () => window.open(`/flow/?theme=${encodeURIComponent(canvasTheme())}`, "_blank", "noopener") } }, "新窗口打开"),
    el("span", { class: "grow" }),
    info));
  root.appendChild(problems);
  root.appendChild(iframeWrap);
  await reload();
  return () => document.removeEventListener("engram:theme", syncCanvasTheme);
}
