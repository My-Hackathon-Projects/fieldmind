import { LAPTOP_EVENT, UNREACHABLE, getJson, postJson } from "./api.js";
import { bindDictation } from "./dictation.js";
import { createIncidents } from "./incidents.js";
import { createOutbox, localTimestamp, newEntryId } from "./outbox.js";
import { initPhoneMode } from "./phonemode.js";
import {
  byId, entryItem, formatMs, problemBadge, problemReason, showError, showStatus,
} from "./ui.js";

const EARLIER_ENTRIES = 2;
const WELLBORES_KEY = "fieldmind.wellbores";
const ACTIVITY_FROM_LAPTOP = "Activity from the laptop";
const ON_PHONE = "on this phone";
const WELLBORES_AWAY = "Wellbores load when the laptop is reachable.";
const LAPTOP_AWAY = "The laptop is not reachable. Turn on \"Run models on this phone\" once while "
  + "it is, and entries are labelled here and sent to the laptop later.";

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

// Without a wellbore nothing is stored, so only the laptop's labels and similar entries are asked
// for. In phone mode they are extras: whatever the laptop answers, the phone's result is shown.
export async function fromLaptop(request, post = postJson) {
  try {
    const { activity, similar } = await post("/api/classify", request);
    return { activity, similar };
  } catch (err) {
    console.warn("Showing the phone's result without the laptop's similar entries", err);
    return {};
  }
}

// What the laptop stored for a phone entry, in the shape fromLaptop gives.
export function fromSync(answer) {
  return { activity: answer.entry.activity, similar: answer.similar };
}

// outcome is the phone's classification; laptop is fromLaptop or fromSync, or nothing yet. The
// laptop's activity is shown only when the activity model is not on this phone.
export function phoneResult(outcome, laptop = {}) {
  const { activity, decision, ms } = outcome;
  return {
    activity: activity ?? laptop.activity ?? ACTIVITY_FROM_LAPTOP,
    problem: decision.problem,
    problem_confidence: decision.confidence,
    problem_reasons: decision.reasons,
    safety_terms: decision.terms,
    ms,
    similar: laptop.similar ?? [],
    where: ON_PHONE,
  };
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
  const incidents = createIncidents({ panel: byId("log-incidents"),
    message: byId("log-incidents-message"), summary: byId("log-incidents-summary"),
    audio: byId("log-incidents-audio"), list: byId("log-incidents-list"),
    nearest: byId("log-incidents-nearest") });
  let earlier = [];
  let shown = null;

  const outbox = createOutbox({
    storage: localStorage,
    send: (body) => postJson("/api/entries", body),
    onChange: (summary) => showOutbox(byId("log-outbox"), summary),
    onSent: (item, answer) => {
      if (item.id !== shown?.id) return;
      const result = phoneResult(shown.outcome, fromSync(answer));
      byId("log-activity").textContent = result.activity;
      showSimilar(result.similar);
      // The alert on screen is the phone's decision, whatever the laptop labelled.
      if (result.problem) incidents.show(item.text);
    },
  });
  const sendFailed = (err) => {
    showError(message, new Error(`Entries could not be sent: ${err.message}`));
  };
  const flush = () => outbox.flush().catch(sendFailed);

  // The phone labels the entry; one with a wellbore stays on the phone until the laptop has
  // stored it.
  async function classifyOnPhone(request) {
    const outcome = await phone.classify(request.text, request.earlier);
    if (!request.wellbore) return phoneResult(outcome, await fromLaptop(request));
    const item = { ...request, id: newEntryId(), logged_at: localTimestamp(new Date()),
      phone: { activity: outcome.activity, problem: outcome.decision.problem } };
    shown = { id: item.id, outcome };
    outbox.add(item).catch(sendFailed);
    return phoneResult(outcome);
  }

  bindDictation(byId("log-speak"), textbox, message);
  loadWellbores(picker, message);
  showOutbox(byId("log-outbox"), outbox.summary());
  flush();
  window.addEventListener("online", flush);
  window.addEventListener(LAPTOP_EVENT, (event) => {
    if (!event.detail.reachable) return;
    flush();
    incidents.retry();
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
    incidents.clear();
    incidents.prepare();
    shown = null;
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
      if (result.problem) incidents.show(entry);
      showStatus(message, "");
    } catch (err) {
      if (err.status === UNREACHABLE && !phone.isOn()) showStatus(message, LAPTOP_AWAY);
      else showError(message, err);
    } finally {
      classify.disabled = false;
    }
  });
}
