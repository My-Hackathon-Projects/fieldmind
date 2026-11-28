import { LAPTOP_EVENT, UNREACHABLE, getJson, postJson } from "./api.js";
import { bindDictation } from "./dictation.js";
import { createOutbox, localTimestamp, newEntryId } from "./outbox.js";
import { initPhoneMode } from "./phonemode.js";
import { entryItem, formatMs, problemBadge, problemReason, showError, showStatus } from "./ui.js";

const EARLIER_ENTRIES = 2;
const WELLBORES_KEY = "fieldmind.wellbores";
const ACTIVITY_FROM_LAPTOP = "Activity from the laptop";
const ON_PHONE = "on this phone";
const WELLBORES_AWAY = "Wellbores load when the laptop is reachable.";
const LAPTOP_AWAY = "The laptop is not reachable. Turn on \"On this phone\" once while it is, "
  + "and entries are labelled here and sent to the laptop later.";
const byId = (id) => document.getElementById(id);

// The list is kept from the last visit, so entries can be logged for a wellbore offline.
async function loadWellbores(picker, message) {
  let wellbores;
  try {
    ({ wellbores } = await getJson("/api/wellbores"));
    localStorage.setItem(WELLBORES_KEY, JSON.stringify(wellbores));
  } catch (err) {
    const saved = localStorage.getItem(WELLBORES_KEY);
    if (err.status === UNREACHABLE && saved) wellbores = JSON.parse(saved);
    else if (err.status === UNREACHABLE) showStatus(message, WELLBORES_AWAY);
    else showError(message, new Error(`Could not load wellbores: ${err.message}`));
  }
  picker.append(...(wellbores ?? []).map((name) => new Option(name, name)));
}

// Without a wellbore nothing is stored, so only the laptop's similar entries are asked for. In
// phone mode they are extras: whatever the laptop answers, the phone's result is shown.
export async function fromLaptop(request, post = postJson) {
  try {
    const { similar } = await post("/api/classify", request);
    return { similar };
  } catch (err) {
    console.warn("Showing the phone's result without the laptop's similar entries", err);
    return {};
  }
}

function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

function showOutbox(line, { waiting, refused }) {
  const parts = [];
  if (waiting) parts.push(`${plural(waiting, "entry", "entries")} waiting for the laptop.`);
  if (refused.length) {
    parts.push(`${plural(refused.length, "entry was", "entries were")} not accepted by the `
      + `laptop: ${refused[0].refused}`);
  }
  line.textContent = parts.join(" ");
  line.hidden = parts.length === 0;
}

function render(entry, result) {
  byId("log-entry").textContent = entry;
  byId("log-activity").textContent = result.activity;
  byId("log-problem").replaceChildren(problemBadge(result.problem));
  byId("log-reason").textContent = problemReason(result);
  byId("log-ms").textContent = [result.where, formatMs(result.ms)].filter(Boolean).join(", ");
  showSimilar(result.similar);
  byId("log-result").hidden = false;
}

function showSimilar(similar) {
  byId("log-similar-title").hidden = similar.length === 0;
  byId("log-similar").replaceChildren(...similar.map(entryItem));
}

function clearResult() {
  byId("log-result").hidden = true;
  byId("log-similar").replaceChildren();
}

export function initLog() {
  const picker = byId("log-wellbore");
  const textbox = byId("log-text");
  const classify = byId("log-classify");
  const message = byId("log-message");
  const phone = initPhoneMode(byId("log-ondevice"), byId("log-ondevice-status"),
    byId("log-ondevice-progress"));
  let earlier = [];
  let shownId = null;

  const outbox = createOutbox({
    storage: localStorage,
    send: (body) => postJson("/api/entries", body),
    onChange: (summary) => showOutbox(byId("log-outbox"), summary),
    onSent: (item, answer) => {
      if (item.id === shownId) showSimilar(answer.similar);
    },
  });
  const sendFailed = (err) => {
    showError(message, new Error(`Entries could not be sent: ${err.message}`));
  };
  const flush = () => outbox.flush().catch(sendFailed);

  // The phone labels the entry and keeps it until the laptop has stored it.
  async function classifyOnPhone(request) {
    const { activity, decision, ms } = await phone.classify(request.text, request.earlier);
    const result = {
      activity: activity ?? ACTIVITY_FROM_LAPTOP,
      problem: decision.problem,
      problem_confidence: decision.confidence,
      problem_reasons: decision.reasons,
      safety_terms: decision.terms,
      ms,
      similar: [],
      where: ON_PHONE,
    };
    if (!request.wellbore) return { ...result, similar: (await fromLaptop(request)).similar ?? [] };
    const item = { ...request, id: newEntryId(), logged_at: localTimestamp(new Date()),
      phone: { activity, problem: decision.problem } };
    shownId = item.id;
    outbox.add(item).catch(sendFailed);
    return result;
  }

  bindDictation(byId("log-speak"), textbox, message);
  loadWellbores(picker, message);
  showOutbox(byId("log-outbox"), outbox.summary());
  flush();
  window.addEventListener("online", flush);
  window.addEventListener(LAPTOP_EVENT, (event) => {
    if (event.detail.reachable) flush();
  });
  picker.addEventListener("change", () => {
    earlier = [];
  });

  classify.addEventListener("click", async () => {
    const entry = textbox.value.trim();
    if (!entry) {
      showError(message, new Error("Type or speak an entry first."));
      return;
    }
    if (phone.isOn() && !phone.isReady()) {
      showError(message, new Error(
        "The models are not ready on this phone yet. Wait for \"Ready on this phone\"."));
      return;
    }
    clearResult();
    shownId = null;
    classify.disabled = true;
    showStatus(message, "Classifying...");
    const request = { text: entry, earlier, wellbore: picker.value || null };
    try {
      const result = phone.isOn()
        ? await classifyOnPhone(request)
        : await postJson("/api/classify", request);
      earlier = [...earlier, entry].slice(-EARLIER_ENTRIES);
      textbox.value = "";
      render(entry, result);
      showStatus(message, "");
    } catch (err) {
      if (err.status === UNREACHABLE && !phone.isOn()) showStatus(message, LAPTOP_AWAY);
      else showError(message, err);
    } finally {
      classify.disabled = false;
    }
  });
}
