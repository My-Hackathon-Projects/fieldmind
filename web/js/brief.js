import { UNREACHABLE, getJson } from "./api.js";
import { citationNode, silence, sourceItem, speak, unlockAudio } from "./ask.js";
import { REASON_LABELS } from "./hidden.js";
import { SPEECH_AWAY, byId, showError, showStatus } from "./ui.js";

export const BRIEF_AWAY = "The shift brief needs the laptop.";
export const CHOOSE_WELLBORE = "Choose a wellbore first.";
const PREPARING = "Preparing the shift brief...";
const QUOTE = "quote";
export const SECTION_TITLES = {
  window: "Report hours",
  flagged: "Flagged as a problem",
  hidden: "Hidden problems",
  activity: "Activity mix",
};
const HIDDEN = "hidden";
// The cited entries' ids, apart from the other cited lists on the same page.
const SOURCE_PREFIX = "brief-source";

export function briefQuery(wellbore) {
  return `/api/brief?${new URLSearchParams({ wellbore })}`;
}

function sentenceNode(sentence, numbers) {
  const cites = sentence.cites.map((n) => citationNode({ n }, numbers, SOURCE_PREFIX));
  const node = document.createElement(sentence.kind === QUOTE ? "blockquote" : "p");
  if (sentence.kind === QUOTE) node.className = "quote";
  node.append(sentence.text, ...(cites.length ? [" ", ...cites] : []));
  return node;
}

function sectionNode(title, nodes) {
  const heading = document.createElement("h3");
  heading.textContent = title;
  const section = document.createElement("section");
  section.className = "brief-section";
  section.append(heading, ...nodes);
  return section;
}

function note(text) {
  const p = document.createElement("p");
  p.className = "hint";
  p.textContent = text;
  return p;
}

function entryNode(entry) {
  const item = sourceItem(entry, SOURCE_PREFIX);
  if (entry.reason) {
    const badge = document.createElement("span");
    badge.className = "badge warn";
    badge.textContent = REASON_LABELS[entry.reason];
    item.firstChild.append(" ", badge);
  }
  return item;
}

// Sections in the order the brief says them; a hidden section the flags could not give says why.
export function renderBrief({ result, body, entries, entriesTitle }, brief) {
  const numbers = new Set(brief.entries.map((entry) => entry.n));
  const sections = new Map();
  for (const sentence of brief.sentences) {
    if (!sections.has(sentence.section)) sections.set(sentence.section, []);
    sections.get(sentence.section).push(sentenceNode(sentence, numbers));
  }
  if (!brief.flags_ready && brief.entries.length) sections.set(HIDDEN, [note(brief.message)]);
  body.replaceChildren(...[...sections].map(([name, nodes]) =>
    sectionNode(SECTION_TITLES[name], nodes)));
  entries.replaceChildren(...brief.entries.map(entryNode));
  entriesTitle.hidden = brief.entries.length === 0;
  result.hidden = false;
}

// elements: picker, message, result, body, audio, entries and entriesTitle. Only the brief asked
// for last is shown and spoken.
export function createBrief(elements, { get = getJson, say = speak } = {}) {
  const { picker, message, result, audio } = elements;
  let latest = 0;

  function failed(err, shown) {
    if (err.status === UNREACHABLE) {
      if (!shown) result.hidden = true;
      showStatus(message, shown ? SPEECH_AWAY : BRIEF_AWAY);
    } else {
      showError(message, new Error(shown ? `The spoken brief failed: ${err.message}`
        : `Could not prepare the shift brief: ${err.message}`));
    }
  }

  async function open() {
    const wellbore = picker.value;
    if (!wellbore) {
      showStatus(message, CHOOSE_WELLBORE);
      return;
    }
    latest += 1;
    const mine = latest;
    silence(audio);
    showStatus(message, PREPARING);
    let shown = false;
    try {
      const brief = await get(briefQuery(wellbore));
      if (mine !== latest) return;
      renderBrief(elements, brief);
      shown = true;
      showStatus(message, "");
      await say(audio, brief.spoken);
    } catch (err) {
      if (mine === latest) failed(err, shown);
      else console.warn("A shift brief no longer shown failed", err);
    }
  }

  async function loadWellbores() {
    if (picker.options.length > 1) return;
    try {
      const { wellbores } = await get("/api/wellbores");
      if (picker.options.length > 1) return;
      picker.append(...wellbores.map((name) => new Option(name, name)));
    } catch (err) {
      if (err.status === UNREACHABLE) showStatus(message, BRIEF_AWAY);
      else showError(message, new Error(`Could not load wellbores: ${err.message}`));
    }
  }

  return {
    // Called inside the tap, so the brief can be played when it arrives.
    prepare: () => unlockAudio(audio),
    open,
    loadWellbores,
  };
}

export function initBrief() {
  const brief = createBrief({
    picker: byId("brief-wellbore"), message: byId("brief-message"), result: byId("brief-result"),
    body: byId("brief-body"), audio: byId("brief-audio"), entries: byId("brief-entries"),
    entriesTitle: byId("brief-entries-title"),
  });
  byId("brief-open").addEventListener("click", () => {
    brief.prepare();
    brief.open();
  });
  return brief;
}
