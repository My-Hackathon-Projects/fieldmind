import { UNREACHABLE, postJson } from "./api.js";
import { citationNode, citationParts, silence, sourceItem, speak, unlockAudio } from "./ask.js";
import { SPEECH_AWAY, showError, showStatus } from "./ui.js";

export const INCIDENTS_AWAY = "Past incidents need the laptop.";
const SEARCHING = "Looking for what fixed it last time...";
const NONE_FOUND = "No similar past incident in the training-well reports.";
const NOTHING_LOGGED_NEXT = "Nothing more was logged in that report.";
const NO_DEPTH = "depth not logged";
// No incident found is claimed as a match (results/incidents-eval.json); each is for reference.
const PARTIAL_MATCH = "Partial match";
// The cited entries' ids, apart from the Ask tab's sources on the same page.
const SOURCE_PREFIX = "incident-source";

function heading(text) {
  const title = document.createElement("h3");
  title.textContent = text;
  return title;
}

function entryList(entries) {
  const list = document.createElement("ul");
  list.className = "entries";
  list.append(...entries.map((entry) => sourceItem(entry, SOURCE_PREFIX)));
  return list;
}

function incidentItem(incident) {
  const meta = document.createElement("p");
  meta.className = "entry-meta";
  const depth = incident.md_m === null ? NO_DEPTH : `${incident.md_m} m`;
  meta.textContent =
    `${incident.date} · ${incident.wellbore} · ${depth} · report ${incident.report}`;
  const label = document.createElement("span");
  label.className = "badge";
  label.textContent = PARTIAL_MATCH;
  meta.append(" ", label);
  const after = document.createElement("p");
  after.className = "muted";
  after.textContent = NOTHING_LOGGED_NEXT;
  const item = document.createElement("li");
  item.className = "incident";
  item.append(meta, heading("What happened"), entryList(incident.happened),
    heading("What the report logged next"),
    incident.resolved.length ? entryList(incident.resolved) : after);
  return item;
}

function fold(nearest, shown) {
  nearest.hidden = !shown;
  nearest.open = false;
}

// The incidents found sit folded among the nearest reports.
export function renderIncidents({ summary, list, nearest }, result) {
  const numbers = new Set(result.incidents
    .flatMap((incident) => [...incident.happened, ...incident.resolved]).map((entry) => entry.n));
  summary.replaceChildren(...citationParts(result.summary)
    .map((part) => citationNode(part, numbers, SOURCE_PREFIX)));
  list.replaceChildren(...result.incidents.map(incidentItem));
  fold(nearest, result.incidents.length > 0);
}

// elements: panel, message, summary, audio, list and nearest (the collapsed details around list).
// An entry is asked about once until clear(), so a sync result for an entry already shown asks
// nothing; one the laptop missed is asked again, and retry() asks again for the entry whose panel
// says the laptop is away.
export function createIncidents(elements, { post = postJson, say = speak } = {}) {
  const { panel, message, summary, audio, list, nearest } = elements;
  let asked = null;
  let away = null;

  function failed(err, text, shown) {
    if (!shown) asked = null;
    if (err.status === UNREACHABLE) {
      if (!shown) away = text;
      showStatus(message, shown ? SPEECH_AWAY : INCIDENTS_AWAY);
    } else {
      showError(message, shown ? new Error(`The spoken summary failed: ${err.message}`) : err);
    }
  }

  async function show(text) {
    if (asked?.text === text) return;
    const mine = { text };
    asked = mine;
    away = null;
    panel.hidden = false;
    showStatus(message, SEARCHING);
    let shown = false;
    try {
      const result = await post("/api/incidents", { text });
      if (asked !== mine) return;
      renderIncidents(elements, result);
      shown = true;
      showStatus(message, result.incidents.length ? "" : NONE_FOUND);
      await say(audio, result.summary);
    } catch (err) {
      if (asked === mine) failed(err, text, shown);
      else console.warn("Past incidents for an entry no longer shown failed", err);
    }
  }

  return {
    // Called inside the tap, so the summary can be played when it arrives.
    prepare: () => unlockAudio(audio),
    clear() {
      asked = null;
      away = null;
      panel.hidden = true;
      summary.replaceChildren();
      list.replaceChildren();
      fold(nearest, false);
      silence(audio);
      showStatus(message, "");
    },
    show,
    retry: async () => {
      if (away !== null) await show(away);
    },
  };
}
