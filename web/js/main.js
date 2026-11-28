import { takeTokenFromUrl } from "./api.js";
import { initAsk } from "./ask.js";
import { loadDashboard } from "./dashboard.js";
import { initLog } from "./log.js";
import { startStatusLine } from "./status.js";
import { initTabs } from "./tabs.js";

takeTokenFromUrl();
startStatusLine();
initTabs(document.querySelector('[role="tablist"]'), (panelId) => {
  if (panelId === "panel-dashboard") loadDashboard();
});
initLog();
initAsk();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js")
    .catch((err) => console.warn("Offline start is unavailable: service worker failed", err));
}
