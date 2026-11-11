// Screenshot a page and read its console errors over the DevTools protocol.
//
// The web app renders client-side. `chrome --screenshot` fires whenever it feels
// like it, so it sometimes captures the empty skeleton; `--virtual-time-budget`
// makes that worse by racing virtual time ahead of real network latency. Driving
// Chrome over CDP lets this script wait for the view to actually have children
// and then capture, which is both deterministic and self-explaining on failure.
//
// usage: node tools/shoot-web.mjs <url> <out.png> [width] [height]

import { spawn } from "node:child_process";
import { writeFileSync, existsSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";

const [url, out, w = "1360", h = "860"] = process.argv.slice(2);
if (!url || !out) {
  console.error("usage: node cdp-shot.mjs <url> <out.png> [width] [height]");
  process.exit(2);
}

const CHROME = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
].find((p) => existsSync(p));
if (!CHROME) {
  console.error("chrome not found");
  process.exit(2);
}

const PORT = 9333 + Math.floor(Math.random() * 200);
const chrome = spawn(
  CHROME,
  [
    "--headless=new",
    "--disable-gpu",
    "--hide-scrollbars",
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${process.env.TEMP || "/tmp"}/engram-cdp-${PORT}`,
    `--window-size=${w},${h}`,
    "about:blank",
  ],
  { stdio: "ignore" }
);

const events = [];
let ws;
let nextId = 1;
const pending = new Map();

function send(method, params = {}) {
  const id = nextId++;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

async function connect() {
  for (let i = 0; i < 100; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      const info = await res.json();
      return info.webSocketDebuggerUrl;
    } catch {
      await delay(100);
    }
  }
  throw new Error("chrome devtools never came up");
}

const browserWs = await connect();
// Attach to a fresh tab rather than the browser endpoint.
const tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json();
ws = new WebSocket(tab.webSocketDebuggerUrl);

await new Promise((resolve, reject) => {
  ws.onopen = resolve;
  ws.onerror = () => reject(new Error("ws error"));
});

ws.onmessage = (raw) => {
  const msg = JSON.parse(raw.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
    return;
  }
  if (msg.method === "Runtime.exceptionThrown") {
    const d = msg.params.exceptionDetails;
    events.push(`EXCEPTION ${d.text} ${d.exception?.description || ""}`.trim());
  }
  if (msg.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(msg.params.type)) {
    events.push(`CONSOLE.${msg.params.type} ${msg.params.args.map((a) => a.value ?? a.description ?? "").join(" ")}`);
  }
  if (msg.method === "Log.entryAdded") {
    const e = msg.params.entry;
    if (e.level === "error") events.push(`LOG ${e.text} ${e.url || ""}`.trim());
  }
};

await send("Page.enable");
await send("Runtime.enable");
await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: Number(w),
  height: Number(h),
  deviceScaleFactor: 1,
  mobile: false,
});
await send("Page.navigate", { url });

// Wait for the router to have painted real content into #view.
let ready = false;
for (let i = 0; i < 80; i++) {
  await delay(250);
  const { result } = await send("Runtime.evaluate", {
    expression: "document.querySelector('#view')?.childElementCount || 0",
    returnByValue: true,
  });
  if ((result?.value || 0) > 0) {
    ready = true;
    break;
  }
}

if (!ready) {
  console.error("view never rendered; console said:");
  for (const e of events.slice(0, 20)) console.error("  " + e);
  chrome.kill();
  process.exit(1);
}

// Let fonts settle and any 140ms entry animation finish before capturing.
await delay(600);

const { data } = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
writeFileSync(out, Buffer.from(data, "base64"));
console.log(`wrote ${out}`);
if (events.length) {
  console.log("console during load:");
  for (const e of events.slice(0, 20)) console.log("  " + e);
}

chrome.kill();
process.exit(0);
