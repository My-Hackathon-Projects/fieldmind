import { LAPTOP_EVENT, UNREACHABLE, getJson, isLaptopReachable } from "./api.js";
import { byId, entryItem, showError, showStatus } from "./ui.js";

const CONFIDENCE_DIGITS = 2;
export const REASON_LABELS = {
  model: "Flagged by the model",
  term: "Flagged by a safety term",
  both: "Flagged by the model and a safety term",
};

let nextOffset = null;
// A filter changed while a page was loading makes that page stale.
let latest = 0;

export function hiddenQuery(wellbore, reason, offset) {
  const params = new URLSearchParams();
  if (wellbore) params.set("wellbore", wellbore);
  if (reason) params.set("reason", reason);
  params.set("offset", String(offset));
  return `/api/hidden?${params}`;
}

function paragraph(className, text) {
  const p = document.createElement("p");
  p.className = className;
  p.textContent = text;
  return p;
}

function badge(className, text) {
  const span = document.createElement("span");
  span.className = `badge ${className}`;
  span.textContent = text;
  return span;
}

function followingList(entries) {
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = `Next ${entries.length} in this report`;
  const list = document.createElement("ul");
  list.className = "entries";
  list.append(...entries.map(entryItem));
  details.append(summary, list);
  return details;
}

export function hiddenItem(entry) {
  const meta = paragraph("entry-meta",
    `${entry.hours} h · ${entry.activity} · model P(problem) ${
      entry.confidence.toFixed(CONFIDENCE_DIGITS)}`);
  meta.prepend(badge("good", "OK by the crew"), " ", badge("warn", REASON_LABELS[entry.reason]),
    " ");
  const item = document.createElement("li");
  item.className = "entry";
  item.append(meta, paragraph("entry-text", entry.text));
  if (entry.terms.length) item.append(paragraph("hint", `Safety terms: ${entry.terms.join(", ")}`));
  if (entry.following.length) item.append(followingList(entry.following));
  return item;
}

export function hiddenGroup(group) {
  const title = document.createElement("h3");
  title.textContent = `${group.wellbore} · ${group.date}`;
  const list = document.createElement("ul");
  list.className = "entries";
  list.append(...group.entries.map(hiddenItem));
  const item = document.createElement("li");
  item.className = "hidden-day";
  item.append(title, list);
  return item;
}

function fillWellbores(select, wellbores) {
  if (select.options.length > 1) return;
  for (const wellbore of wellbores) {
    const option = document.createElement("option");
    option.value = wellbore;
    option.textContent = wellbore;
    select.append(option);
  }
}

const counted = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function summaryText(page) {
  if (!page.total_entries) return "No entries match these filters.";
  return `${counted(page.total_entries, "entry", "entries")} on ${
    counted(page.total_groups, "report day", "report days")}.`;
}

function showFailure(message, away, err) {
  if (err.status === UNREACHABLE) {
    away.hidden = false;
    showStatus(message, "");
  } else {
    showError(message, new Error(`Could not load hidden problems: ${err.message}`));
  }
}

export async function loadHidden({ more = false, fetchPage = getJson } = {}) {
  const message = byId("hidden-message");
  const list = byId("hidden-groups");
  const moreButton = byId("hidden-more");
  const away = byId("hidden-away");
  const wellbore = byId("hidden-wellbore");
  const offset = more ? nextOffset ?? 0 : 0;
  latest += 1;
  const request = latest;
  if (!more) list.replaceChildren();
  moreButton.hidden = true;
  showStatus(message, "Loading...");
  try {
    const page = await fetchPage(hiddenQuery(wellbore.value, byId("hidden-reason").value, offset));
    if (request !== latest) return;
    away.hidden = true;
    if (!page.ready) {
      showStatus(message, page.message);
      return;
    }
    fillWellbores(wellbore, page.wellbores);
    list.append(...page.groups.map(hiddenGroup));
    nextOffset = page.next_offset;
    moreButton.hidden = nextOffset === null;
    showStatus(message, summaryText(page));
  } catch (err) {
    if (request === latest) showFailure(message, away, err);
  }
}

export function initHidden() {
  const away = byId("hidden-away");
  away.hidden = isLaptopReachable();
  window.addEventListener(LAPTOP_EVENT, (event) => {
    away.hidden = event.detail.reachable;
  });
  byId("hidden-wellbore").addEventListener("change", () => loadHidden());
  byId("hidden-reason").addEventListener("change", () => loadHidden());
  byId("hidden-more").addEventListener("click", () => loadHidden({ more: true }));
}
