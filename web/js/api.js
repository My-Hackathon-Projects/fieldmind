const TOKEN_KEY = "fieldmind.token";
export const UNREACHABLE = 0;
export const SERVER_DOWN_EVENT = "fieldmind:server-down";
export const UNPAIRED_EVENT = "fieldmind:unpaired";
export const LAPTOP_EVENT = "fieldmind:laptop";
export const MODEL_FILES_CHANGED = "model files changed";
const UNAUTHORIZED = 401;
const NOT_FOUND = 404;
const CONTENT_TOO_LARGE = 413;
const UNPROCESSABLE = 422;
const SERVICE_UNAVAILABLE = 503;
const MS_PER_S = 1000;
// The laptop's fixed 503 detail (server/modelfiles.py) when a classifier file is no longer the
// one it started with: the laptop answered, and no model server is down.
const MODEL_FILES_UNAVAILABLE = "the model file is unavailable; restart the server";
// Longer than the server's own model timeouts, so its 503 arrives before the phone gives up.
const REQUEST_TIMEOUT_MS = 90000;

let laptopReachable = true;

function setReachable(reachable) {
  if (reachable === laptopReachable) return;
  laptopReachable = reachable;
  window.dispatchEvent(new CustomEvent(LAPTOP_EVENT, { detail: { reachable } }));
}

// As of the last request: true until a request finds the laptop away.
export function isLaptopReachable() {
  return laptopReachable;
}

class ApiError extends Error {
  constructor(message, status, reason = "") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.reason = reason;
  }
}

// A home-screen app keeps its own storage and the camera opens QR codes in Safari, so the app
// also accepts the pairing address pasted by hand, or the token alone.
export function tokenFrom(text) {
  const value = text.trim();
  const fragment = value.includes("#") ? value.slice(value.indexOf("#") + 1) : "";
  if (fragment) return new URLSearchParams(fragment).get("token") || null;
  if (!value || value.includes("://")) return null;
  return value;
}

export function pairWith(text) {
  const token = tokenFrom(text);
  if (token) localStorage.setItem(TOKEN_KEY, token);
  return Boolean(token);
}

export function takeTokenFromUrl() {
  if (!pairWith(location.hash)) return;
  history.replaceState(null, "", location.pathname + location.search);
}

export function isPaired() {
  return Boolean(localStorage.getItem(TOKEN_KEY));
}

function describe(detail) {
  if (Array.isArray(detail)) return detail.map((item) => item.msg ?? String(item)).join("; ");
  return detail ? String(detail) : "";
}

const sentence = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function errorMessage(path, status, detail) {
  switch (status) {
    case UNAUTHORIZED:
      return "Not paired with this laptop, or the pairing changed. Scan the pairing QR code again, "
        + "or paste the pairing address at the top.";
    case NOT_FOUND:
      return `${path} is not available on this server yet.`;
    case CONTENT_TOO_LARGE:
      return "The recording is too large. Record a shorter message.";
    case UNPROCESSABLE:
      return `The server rejected the input: ${detail || "invalid request"}.`;
    case SERVICE_UNAVAILABLE:
      return `${sentence(detail || "a model server is not reachable")}. Start it on the laptop and `
        + "retry.";
    default:
      return `${path} failed with HTTP ${status}${detail ? `: ${detail}` : ""}.`;
  }
}

async function readDetail(response) {
  const type = response.headers.get("content-type") ?? "";
  if (!type.includes("json")) return response.statusText;
  const body = await response.json();
  return describe(body.detail);
}

export async function request(path, { method = "GET", json, body, as = "json" } = {}) {
  const headers = {};
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  if (json !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: json === undefined ? body : JSON.stringify(json),
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch (err) {
    setReachable(false);
    if (err.name === "TimeoutError") {
      throw new ApiError(`${path} did not answer in ${REQUEST_TIMEOUT_MS / MS_PER_S} s.`,
        UNREACHABLE);
    }
    throw new ApiError(`Cannot reach the laptop (${err.message}). Check the Wi-Fi.`, UNREACHABLE);
  }
  setReachable(true);
  if (!response.ok) {
    if (response.status === UNAUTHORIZED) {
      window.dispatchEvent(new Event(UNPAIRED_EVENT));
    }
    const detail = await readDetail(response);
    if (response.status === SERVICE_UNAVAILABLE && detail === MODEL_FILES_UNAVAILABLE) {
      throw new ApiError("The laptop's model files changed. Restart FieldMind on the laptop.",
        response.status, MODEL_FILES_CHANGED);
    }
    if (response.status === SERVICE_UNAVAILABLE) {
      window.dispatchEvent(new Event(SERVER_DOWN_EVENT));
    }
    throw new ApiError(errorMessage(path, response.status, detail), response.status);
  }
  if (as === "blob") return response.blob();
  try {
    return await response.json();
  } catch (err) {
    throw new ApiError(`${path} sent a response that is not JSON: ${err.message}`, response.status);
  }
}

export function getJson(path) {
  return request(path);
}

export function postJson(path, json) {
  return request(path, { method: "POST", json });
}

export function transcribe(blob) {
  const form = new FormData();
  const extension = blob.type.includes("mp4") ? "mp4" : "webm";
  form.append("audio", blob, `speech.${extension}`);
  return request("/api/stt", { method: "POST", body: form });
}
