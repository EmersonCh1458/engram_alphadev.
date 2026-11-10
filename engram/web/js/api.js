// Thin JSON client. Every write carries the per-process token injected into
// the page; reads rely on the browser's same-origin policy instead.

const meta = document.querySelector('meta[name="engram-token"]');
export const TOKEN = meta ? meta.getAttribute("content") || "" : "";

// A console request that hangs must not leave a button spinning forever. The
// bound lives here so every caller gets the same one; a view may still pass its
// own signal (teardown) or a shorter timeout.
const DEFAULT_TIMEOUT = 20000;

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code || "";
  }
}

function withQuery(path, params) {
  if (!params) return path;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `${path}?${text}` : path;
}

async function request(method, path, { body, params, signal, timeout = DEFAULT_TIMEOUT } = {}) {
  const headers = { Accept: "application/json", "X-Engram-Token": TOKEN };
  const init = { method, headers, credentials: "same-origin" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body ?? {});
  }
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeout);
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", () => controller.abort(), { once: true });
  }
  init.signal = controller.signal;
  // The token goes on every call, not only writes: a few reads (publish
  // preview) can touch arbitrary files, so they are token-gated server-side
  // and the page must be able to satisfy that check.
  let response;
  try {
    response = await fetch(withQuery(path, params), init);
  } catch (error) {
    if (error?.name === "AbortError") {
      const cancelled = Boolean(signal?.aborted);
      throw new ApiError(cancelled ? "请求已取消" : "控制台请求超时", 0, cancelled ? "aborted" : "timeout");
    }
    throw new ApiError(`无法连接控制台服务：${error.message}`, 0, "network");
  } finally {
    window.clearTimeout(timer);
  }
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: text.slice(0, 400) };
    }
  }
  if (!response.ok) {
    throw new ApiError(data?.error || `HTTP ${response.status}`, response.status, data?.code);
  }
  return data;
}

export const api = {
  get: (path, params, options) => request("GET", path, { params, ...options }),
  post: (path, body, options) => request("POST", path, { body, ...options }),
  put: (path, body, options) => request("PUT", path, { body, ...options }),
  delete: (path, body, options) => request("DELETE", path, { body, ...options }),
};
