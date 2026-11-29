import { MODEL_FILES_CHANGED, UNREACHABLE, getJson } from "./api.js";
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
const NO_ACTIVITY_MODEL = "the app closed while the activity model was loading into memory "
  + "last time, which usually means this phone does not have the memory for it";
const RETRY_ACTIVITY = "Turn \"Run models on this phone\" off and on to try the activity model "
  + "again.";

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
    if (err.reason === MODEL_FILES_CHANGED) {
      throw new Error(`${err.message} Then turn this on again.`, { cause: err });
    }
    const saved = localStorage.getItem(MODELS_KEY);
    if (err.status !== UNREACHABLE || !saved) {
      throw new Error(`Turn this on once while the laptop is reachable. ${err.message}`,
        { cause: err });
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

async function warmModel(model, onProgress, run, onLoading) {
  const loaded = await loadModel(new URL(model.url, location.href).href,
    { onProgress, onDownloaded: onLoading });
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
// tab while the second one loads into memory, which no error handler sees; the mark left behind
// makes the next start skip the activity model instead of ending the tab again. The mark covers
// only the time in memory, not the download, and turning phone mode off clears it.
export function activityMark(storage) {
  return {
    skipped() {
      const mark = storage.getItem(ACTIVITY_KEY);
      if (mark === LOADING) storage.setItem(ACTIVITY_KEY, SKIP);
      return mark === LOADING || mark === SKIP;
    },
    loading: () => storage.setItem(ACTIVITY_KEY, LOADING),
    clear: () => storage.removeItem(ACTIVITY_KEY),
  };
}

// This tab got through the load either way, so the mark goes, even one a second tab wrote while
// this tab was loading.
export async function warmActivity(model, onProgress, { mark, warm = warmModel }) {
  if (mark.skipped()) return { model: null, missing: NO_ACTIVITY_MODEL };
  try {
    return { model: await warm(model, onProgress, activityLabel, mark.loading), missing: "" };
  } catch (err) {
    console.warn("The activity model did not load; problems only on this phone", err);
    return { model: null, missing: `the activity model did not load (${err.message})` };
  } finally {
    mark.clear();
  }
}

export function readyText(problem, activity, missing) {
  const ms = problem.readyMs + (activity?.readyMs ?? 0);
  const seconds = (ms / MS_PER_S).toFixed(1);
  if (activity) return `Ready on this phone (loaded in ${seconds} s)`;
  return `Ready on this phone for problems only: ${missing}. Activity labels come from the `
    + `laptop when it is reachable. ${RETRY_ACTIVITY}`;
}

// The models load one after the other, and loads and unloads run in order, so a quick off and
// on never keeps a third model alive.
export function initPhoneMode(toggle, status, progress) {
  let loaded = null;
  let queue = Promise.resolve();
  const mark = activityMark(localStorage);

  async function load() {
    showStatus(status, "Getting the models...");
    try {
      const spec = await onDeviceModels();
      const rules = { threshold: spec.alert.threshold,
        terms: parseTerms(spec.alert.safety_terms) };
      const onProgress = (step) => {
        if (toggle.checked) showProgress(status, progress, step);
      };
      const problem = await warmModel(spec.problem, onProgress, problemProbability);
      showStatus(status, "Preparing the activity model on this phone...");
      const { model: activity, missing } = await warmActivity(spec.activity, onProgress,
        { mark });
      loaded = { problem, activity, spec, rules };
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
    if (!toggle.checked) mark.clear();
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
      const { problem, activity, spec, rules } = loaded;
      const input = modelInput(text, earlier);
      const begun = performance.now();
      const probability = await problemProbability(problem.chat, spec.problem, input);
      const label = activity
        ? await activityLabel(activity.chat, spec.activity, input) : null;
      return { activity: label, decision: decideProblem(probability, text, rules),
        ms: performance.now() - begun };
    },
  };
}
