import { pairWith, takeTokenFromUrl } from "./api.js";
import { initAsk } from "./ask.js";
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
const ask = initAsk();
initTabs(document.querySelector('[role="tablist"]'), (panelId) => {
  if (panelId === "panel-dashboard") loadDashboard();
  if (panelId === "panel-hidden") loadHidden();
  if (panelId === "panel-ask") ask.open();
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
