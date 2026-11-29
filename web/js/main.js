import { pairWith, takeTokenFromUrl } from "./api.js";
import { initAsk } from "./ask.js";
import { initBrief } from "./brief.js";
import { loadDashboard } from "./dashboard.js";
import { initHidden, loadHidden } from "./hidden.js";
import { initLog } from "./log.js";
import { initNav } from "./nav.js";
import { startStatusLine } from "./status.js";
import { initTabs } from "./tabs.js";
import { markLaptopPage } from "./ui.js";

takeTokenFromUrl();
markLaptopPage();
startStatusLine();
initNav({ toggle: document.getElementById("nav-toggle"),
  tabs: document.getElementById("sections"), scrim: document.getElementById("nav-scrim"),
  content: document.querySelector(".workspace") });
initLog();
initAsk();
const brief = initBrief();
initTabs(document.querySelector('[role="tablist"]'), (panelId) => {
  if (panelId === "panel-dashboard") {
    loadDashboard();
    brief.loadWellbores();
  }
  if (panelId === "panel-hidden") loadHidden();
});
initHidden();
// Wired last and optional, so a stale page without the form still starts everything above.
document.getElementById("pair-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  const address = document.getElementById("pair-address");
  if (pairWith(address.value)) location.reload();
  else address.setCustomValidity("Paste the whole address shown on the laptop.");
  address.reportValidity();
});
document.getElementById("pair-address")?.addEventListener("input", (event) => {
  event.target.setCustomValidity("");
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js")
    .catch((err) => console.warn("Offline start is unavailable: service worker failed", err));
}
