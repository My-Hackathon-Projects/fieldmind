import { LAPTOP_EVENT, SERVER_DOWN_EVENT, UNPAIRED_EVENT, getJson, isPaired } from "./api.js";
import { byId } from "./ui.js";

const HEALTH_POLL_MS = 30000;

function setBadge(badge, text, tone, detail = "") {
  badge.textContent = text;
  badge.className = `badge ${tone}`;
  badge.title = detail || text;
}

export async function checkHealth() {
  const badge = byId("health-badge");
  try {
    const health = await getJson("/api/health");
    const down = Object.entries(health.servers ?? {}).filter(([, up]) => !up).map(([name]) => name);
    if (health.ok && down.length === 0) setBadge(badge, "Models ready", "good");
    else if (down.length) setBadge(badge, "Models down", "bad", `Down: ${down.join(", ")}`);
    else setBadge(badge, "Models not ready", "bad");
    byId("cloud-badge").hidden = health.voice !== "gradium";
  } catch (err) {
    setBadge(badge, "Laptop unreachable", "bad", err.message);
  }
}

function showNetwork() {
  byId("net-badge").hidden = navigator.onLine;
}

export function startStatusLine() {
  byId("pairing").hidden = isPaired();
  showNetwork();
  window.addEventListener("offline", showNetwork);
  window.addEventListener("online", () => {
    showNetwork();
    checkHealth();
  });
  window.addEventListener(SERVER_DOWN_EVENT, checkHealth);
  window.addEventListener(LAPTOP_EVENT, checkHealth);
  // A copied or old token is rejected by the laptop; show the way to pair again.
  window.addEventListener(UNPAIRED_EVENT, () => {
    byId("pairing").hidden = false;
  });
  checkHealth();
  setInterval(checkHealth, HEALTH_POLL_MS);
}
