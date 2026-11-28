import { UNREACHABLE, getJson, postJson } from "./api.js";
import { bindDictation } from "./dictation.js";
import { decideProblem, modelInput } from "./ondevice.js";
import { initPhoneMode } from "./phonemode.js";
import { entryItem, formatMs, problemBadge, problemReason, showError, showStatus } from "./ui.js";

const EARLIER_ENTRIES = 2;
const NEEDS_LAPTOP = "Activity needs the laptop";
const ON_PHONE = "on this phone";
const byId = (id) => document.getElementById(id);

async function loadWellbores(picker, message) {
  try {
    const { wellbores } = await getJson("/api/wellbores");
    picker.append(...wellbores.map((name) => new Option(name, name)));
  } catch (err) {
    showError(message, new Error(`Could not load wellbores: ${err.message}`));
  }
}

// The activity label and similar entries need the laptop's models and store. Without the laptop
// the phone still shows its own problem flag, so an unreachable laptop is not an error here.
async function fromLaptop(request) {
  if (!navigator.onLine) return null;
  try {
    return await postJson("/api/classify", request);
  } catch (err) {
    if (err.status === UNREACHABLE) return null;
    throw err;
  }
}

// The laptop call saves the entry, so it runs only after the phone has classified it: a failed
// phone run that is retried must not save the entry twice.
async function classifyOnPhone(classifier, rules, request) {
  const phone = await classifier.classify(modelInput(request.text, request.earlier));
  const decision = decideProblem(phone.probability, request.text, rules);
  const [laptop] = await Promise.allSettled([fromLaptop(request)]);
  const labels = laptop.status === "fulfilled" ? laptop.value : null;
  return {
    result: {
      activity: labels?.activity ?? NEEDS_LAPTOP,
      problem: decision.problem,
      problem_confidence: decision.confidence,
      problem_reasons: decision.reasons,
      safety_terms: decision.terms,
      ms: phone.ms,
      similar: labels?.similar ?? [],
      where: ON_PHONE,
    },
    laptopError: laptop.status === "rejected" ? laptop.reason : null,
  };
}

function render(entry, result) {
  byId("log-entry").textContent = entry;
  byId("log-activity").textContent = result.activity;
  byId("log-problem").replaceChildren(problemBadge(result.problem));
  byId("log-reason").textContent = problemReason(result);
  byId("log-ms").textContent = [result.where, formatMs(result.ms)].filter(Boolean).join(", ");
  byId("log-similar-title").hidden = result.similar.length === 0;
  byId("log-similar").replaceChildren(...result.similar.map(entryItem));
  byId("log-result").hidden = false;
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

  bindDictation(byId("log-speak"), textbox, message);
  loadWellbores(picker, message);
  picker.addEventListener("change", () => {
    earlier = [];
  });

  classify.addEventListener("click", async () => {
    const entry = textbox.value.trim();
    if (!entry) {
      showError(message, new Error("Type or speak an entry first."));
      return;
    }
    const classifier = phone.isOn() ? phone.classifier() : null;
    if (phone.isOn() && !classifier) {
      showError(message, new Error(
        "The model is not ready on this phone yet. Wait for \"Ready on this phone\"."));
      return;
    }
    clearResult();
    classify.disabled = true;
    showStatus(message, "Classifying...");
    const request = { text: entry, earlier, wellbore: picker.value || null };
    try {
      const { result, laptopError } = classifier
        ? await classifyOnPhone(classifier, phone.rules(), request)
        : { result: await postJson("/api/classify", request), laptopError: null };
      earlier = [...earlier, entry].slice(-EARLIER_ENTRIES);
      textbox.value = "";
      render(entry, result);
      if (laptopError) showError(message, laptopError);
      else showStatus(message, "");
    } catch (err) {
      showError(message, err);
    } finally {
      classify.disabled = false;
    }
  });
}
