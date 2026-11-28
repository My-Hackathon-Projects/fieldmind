import { UNREACHABLE, getJson } from "./api.js";
import { loadClassifier, modelInput, parseTerms } from "./ondevice.js";
import { showError, showStatus } from "./ui.js";

const SWITCH_KEY = "fieldmind.ondevice";
const MODEL_KEY = "fieldmind.ondevice.problem.alert";
const ON = "on";
const MS_PER_S = 1000;
const PERCENT = 100;
const BYTES_PER_MB = 1024 * 1024;
// The first entry pays for reading the long instructions once (about 6 s on an iPhone 17);
// later entries reuse them (under 1 s). A warm-up entry pays it before the user is told "Ready".
const WARM_UP_ENTRY = "Rigged up and held a toolbox talk.";

// The prompt, labels, threshold and safety terms are kept from the last visit, so the model also
// starts without the laptop.
async function problemModel() {
  try {
    const { problem, alert } = await getJson("/api/ondevice");
    const model = { problem, alert };
    localStorage.setItem(MODEL_KEY, JSON.stringify(model));
    return model;
  } catch (err) {
    const saved = localStorage.getItem(MODEL_KEY);
    if (err.status !== UNREACHABLE || !saved) {
      throw new Error(`Turn this on once while the laptop is reachable. ${err.message}`);
    }
    console.warn("Using the prompt and safety terms saved on this phone", err);
    return JSON.parse(saved);
  }
}

function showProgress(status, progress, { loaded, total }) {
  if (total && loaded < total) {
    progress.hidden = false;
    progress.value = loaded / total;
    const percent = Math.floor((loaded / total) * PERCENT);
    showStatus(status, `Downloading the model to this phone: ${percent}% of `
      + `${Math.round(total / BYTES_PER_MB)} MB`);
  } else {
    progress.hidden = true;
    showStatus(status, "Loading the model on this phone...");
  }
}

// One model per tab: a phone browser holds about one of these in memory. Loads and unloads run
// one after another, so a quick off and on never keeps two models alive.
export function initPhoneMode(toggle, status, progress) {
  let classifier = null;
  let rules = null;
  let queue = Promise.resolve();

  async function load() {
    showStatus(status, "Getting the model...");
    try {
      const { problem: model, alert } = await problemModel();
      const parsed = { threshold: alert.threshold, terms: parseTerms(alert.safety_terms) };
      const loaded = await loadClassifier(new URL(model.url, location.href).href, {
        system: model.system,
        labels: model.labels,
        onProgress: (step) => {
          if (toggle.checked) showProgress(status, progress, step);
        },
      });
      showStatus(status, "Preparing the model on this phone...");
      const warm = await loaded.classify(modelInput(WARM_UP_ENTRY, []));
      classifier = loaded;
      rules = parsed;
      const seconds = ((loaded.loadMs + warm.ms) / MS_PER_S).toFixed(1);
      showStatus(status, `Ready on this phone (loaded in ${seconds} s)`);
    } catch (err) {
      toggle.checked = false;
      localStorage.setItem(SWITCH_KEY, "");
      showError(status, new Error(`The model did not load on this phone: ${err.message}`));
    } finally {
      progress.hidden = true;
    }
  }

  async function unload() {
    const loaded = classifier;
    classifier = null;
    showStatus(status, "");
    try {
      await loaded.unload();
    } catch (err) {
      showError(status, new Error(`The model could not be unloaded: ${err.message}`));
    }
  }

  async function follow() {
    if (toggle.checked && !classifier) await load();
    else if (!toggle.checked && classifier) await unload();
  }

  toggle.addEventListener("change", () => {
    localStorage.setItem(SWITCH_KEY, toggle.checked ? ON : "");
    queue = queue.then(follow);
  });
  if (localStorage.getItem(SWITCH_KEY) === ON) {
    toggle.checked = true;
    queue = queue.then(follow);
  }

  return {
    isOn: () => toggle.checked,
    classifier: () => classifier,
    rules: () => rules,
  };
}
