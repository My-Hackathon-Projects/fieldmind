import { UNREACHABLE, getJson } from "./api.js";
import {
  activityLabel, decideProblem, loadModel, modelInput, parseTerms, problemProbability,
} from "./ondevice.js";
import { showError, showStatus } from "./ui.js";

const SWITCH_KEY = "fieldmind.ondevice";
const MODELS_KEY = "fieldmind.ondevice.models";
const LEGACY_MODELS_KEY = "fieldmind.ondevice.problem.alert";
const ACTIVITY_KEY = "fieldmind.ondevice.activity";
const LOADING = "loading";
const SKIP = "skip";
const ON = "on";
const MS_PER_S = 1000;
const PERCENT = 100;
const BYTES_PER_MB = 1024 * 1024;
// The first entry pays for reading the long instructions once (about 6 s on an iPhone 17);
// later entries reuse them (under 1 s). A warm-up entry pays it before the user is told "Ready".
const WARM_UP_ENTRY = "Rigged up and held a toolbox talk.";
const NO_ACTIVITY_MODEL = "the activity model did not fit in this phone's memory last time";

// The prompts, labels, threshold and safety terms are kept from the last visit, so the models
// also start without the laptop.
async function onDeviceModels() {
  try {
    const { problem, activity, alert } = await getJson("/api/ondevice");
    const models = { problem, activity, alert };
    localStorage.setItem(MODELS_KEY, JSON.stringify(models));
    localStorage.removeItem(LEGACY_MODELS_KEY);
    return models;
  } catch (err) {
    const saved = localStorage.getItem(MODELS_KEY);
    if (err.status !== UNREACHABLE || !saved) {
      throw new Error(`Turn this on once while the laptop is reachable. ${err.message}`);
    }
    console.warn("Using the prompts and safety terms saved on this phone", err);
    return JSON.parse(saved);
  }
}

function showProgress(status, progress, { loaded, total }) {
  if (total && loaded < total) {
    progress.hidden = false;
    progress.value = loaded / total;
    const percent = Math.floor((loaded / total) * PERCENT);
    showStatus(status, `Downloading a model to this phone: ${percent}% of `
      + `${Math.round(total / BYTES_PER_MB)} MB`);
  } else {
    progress.hidden = true;
    showStatus(status, "Loading the models on this phone...");
  }
}

async function warmModel(model, onProgress, run) {
  const loaded = await loadModel(new URL(model.url, location.href).href, { onProgress });
  const begun = performance.now();
  try {
    await run(loaded.chat, model, modelInput(WARM_UP_ENTRY, []));
  } catch (err) {
    await loaded.unload();
    throw err;
  }
  return { ...loaded, readyMs: loaded.loadMs + performance.now() - begun };
}

// Both models together take about 2 GB in a WebKit tab. A phone that cannot hold that ends the
// tab while the second one loads, which no error handler sees; the mark left behind makes the
// next start skip the activity model instead of ending the tab again.
async function warmActivity(model, onProgress) {
  const mark = localStorage.getItem(ACTIVITY_KEY);
  if (mark === LOADING || mark === SKIP) {
    localStorage.setItem(ACTIVITY_KEY, SKIP);
    return { model: null, missing: NO_ACTIVITY_MODEL };
  }
  localStorage.setItem(ACTIVITY_KEY, LOADING);
  try {
    return { model: await warmModel(model, onProgress, activityLabel), missing: "" };
  } catch (err) {
    console.warn("The activity model did not load; problems only on this phone", err);
    return { model: null, missing: `the activity model did not load (${err.message})` };
  } finally {
    if (localStorage.getItem(ACTIVITY_KEY) === LOADING) localStorage.removeItem(ACTIVITY_KEY);
  }
}

function readyText(problem, activity, missing) {
  const ms = problem.readyMs + (activity?.readyMs ?? 0);
  const seconds = (ms / MS_PER_S).toFixed(1);
  if (activity) return `Ready on this phone (loaded in ${seconds} s)`;
  return `Ready on this phone for problems only: ${missing}. Activity labels come from the `
    + "laptop when it is reachable.";
}

// The models load one after the other, and loads and unloads run in order, so a quick off and
// on never keeps a third model alive.
export function initPhoneMode(toggle, status, progress) {
  let loaded = null;
  let queue = Promise.resolve();

  async function load() {
    showStatus(status, "Getting the models...");
    try {
      const settings = await onDeviceModels();
      const rules = { threshold: settings.alert.threshold,
        terms: parseTerms(settings.alert.safety_terms) };
      const onProgress = (step) => {
        if (toggle.checked) showProgress(status, progress, step);
      };
      const problem = await warmModel(settings.problem, onProgress, problemProbability);
      showStatus(status, "Preparing the activity model on this phone...");
      const { model: activity, missing } = await warmActivity(settings.activity, onProgress);
      loaded = { problem, activity, settings, rules };
      showStatus(status, readyText(problem, activity, missing));
    } catch (err) {
      toggle.checked = false;
      localStorage.setItem(SWITCH_KEY, "");
      showError(status, new Error(`The models did not load on this phone: ${err.message}`));
    } finally {
      progress.hidden = true;
    }
  }

  async function unload() {
    const models = loaded;
    loaded = null;
    showStatus(status, "");
    localStorage.removeItem(ACTIVITY_KEY);
    try {
      await Promise.all([models.problem, models.activity].filter(Boolean)
        .map((model) => model.unload()));
    } catch (err) {
      showError(status, new Error(`The models could not be unloaded: ${err.message}`));
    }
  }

  async function follow() {
    if (toggle.checked && !loaded) await load();
    else if (!toggle.checked && loaded) await unload();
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
    isReady: () => loaded !== null,
    // The activity is null when its model is not on this phone.
    async classify(text, earlier) {
      const { problem, activity, settings, rules } = loaded;
      const input = modelInput(text, earlier);
      const begun = performance.now();
      const probability = await problemProbability(problem.chat, settings.problem, input);
      const label = activity
        ? await activityLabel(activity.chat, settings.activity, input) : null;
      return { activity: label, decision: decideProblem(probability, text, rules),
        ms: performance.now() - begun };
    },
  };
}
