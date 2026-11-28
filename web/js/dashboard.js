import { UNREACHABLE, getJson } from "./api.js";
import { showError, showStatus } from "./ui.js";

const HOURS_DECIMALS = 1;
const byId = (id) => document.getElementById(id);

function cell(text, className = "") {
  const td = document.createElement("td");
  td.className = className;
  td.textContent = text;
  return td;
}

function tableRow(row) {
  const tr = document.createElement("tr");
  tr.append(
    cell(row.wellbore),
    // Spaces let a long label wrap between words on a phone screen.
    cell(row.label.replaceAll("_", " ")),
    cell(row.hours.toFixed(HOURS_DECIMALS), "num"),
    cell(String(row.entries), "num"),
  );
  return tr;
}

export async function loadDashboard() {
  const message = byId("dash-message");
  const table = byId("dash-table");
  showStatus(message, "Loading...");
  try {
    const { rows } = await getJson("/api/stats");
    const sorted = [...rows].sort((a, b) => b.hours - a.hours);
    byId("dash-body").replaceChildren(...sorted.map(tableRow));
    table.hidden = sorted.length === 0;
    showStatus(message, sorted.length ? "" : "No problem entries recorded yet.");
  } catch (err) {
    table.hidden = true;
    showError(message, err.status === UNREACHABLE
      ? new Error("The dashboard needs the laptop. Connect to its Wi-Fi and open this tab again.")
      : new Error(`Could not load the dashboard: ${err.message}`));
  }
}
