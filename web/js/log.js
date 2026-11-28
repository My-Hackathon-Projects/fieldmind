import { getJson, postJson } from "./api.js";
import { bindDictation } from "./dictation.js";
import { entryItem, formatMs, problemBadge, showError, showStatus } from "./ui.js";

const EARLIER_ENTRIES = 2;
const byId = (id) => document.getElementById(id);

async function loadWellbores(picker, message) {
  try {
    const { wellbores } = await getJson("/api/wellbores");
    picker.append(...wellbores.map((name) => new Option(name, name)));
  } catch (err) {
    showError(message, new Error(`Could not load wellbores: ${err.message}`));
  }
}

function render(entry, result) {
  byId("log-entry").textContent = entry;
  byId("log-activity").textContent = result.activity;
  byId("log-problem").replaceChildren(problemBadge(result.problem));
  byId("log-ms").textContent = formatMs(result.ms);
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
    clearResult();
    classify.disabled = true;
    showStatus(message, "Classifying...");
    try {
      const result = await postJson("/api/classify", {
        text: entry, earlier, wellbore: picker.value || null,
      });
      earlier = [...earlier, entry].slice(-EARLIER_ENTRIES);
      textbox.value = "";
      render(entry, result);
      showStatus(message, "");
    } catch (err) {
      showError(message, err);
    } finally {
      classify.disabled = false;
    }
  });
}
