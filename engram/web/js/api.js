// Thin JSON client. Every write carries the per-process token injected into
// the page; reads rely on the browser's same-origin policy instead.

const meta = document.querySelector('meta[name="engram-token"]');
export const TOKEN = meta ? meta.getAttribute("content") || "" : "";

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

async function request(method, path, { body, params } = {}) {
  const headers = { Accept: "application/json", "X-Engram-Token": TOKEN };
  const init = { method, headers, credentials: "same-origin" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body ?? {});
  }
  // The token goes on every call, not only writes: a few reads (publish
  // preview) can touch arbitrary files, so they are token-gated server-side
  // and the page must be able to satisfy that check.
  let response;
  try {
    response = await fetch(withQuery(path, params), init);
  } catch (error) {
    throw new ApiError(`无法连接控制台服务：${error.message}`, 0, "network");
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
  get: (path, params) => request("GET", path, { params }),
  post: (path, body) => request("POST", path, { body }),
};
