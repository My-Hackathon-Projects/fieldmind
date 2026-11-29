export const VOICE_AWAY = "Voice comes back when the laptop is reachable.";
export const SPEECH_AWAY = "The spoken answer comes back when the laptop is reachable.";

export const byId = (id) => document.getElementById(id);

const LAPTOP_HOSTS = ["localhost", "127.0.0.1", "[::1]"];

// Running the models in the browser only helps on a phone; the laptop runs them already.
export function markLaptopPage(root = document.documentElement, host = location.hostname) {
  if (LAPTOP_HOSTS.includes(host)) root.classList.add("on-laptop");
}

// Every message for work under way ends in an ellipsis, so the style can show it as busy.
const BUSY_SUFFIX = "...";

export function showStatus(element, text) {
  element.classList.remove("error");
  if (text.endsWith(BUSY_SUFFIX)) element.classList.add("busy");
  else element.classList.remove("busy");
  element.textContent = text;
}

export function showError(element, err) {
  element.classList.remove("busy");
  element.classList.add("error");
  element.textContent = err.message;
}

export function formatMs(ms) {
  return `${Math.round(ms)} ms`;
}

const CONFIDENCE_DIGITS = 2;

// The confidence is shown for OK entries too: it tells how close they came to the threshold.
export function problemReason({ problem_reasons: reasons, safety_terms: terms,
  problem_confidence: confidence }) {
  const why = reasons.join(" and ") + (terms.length ? ` (${terms.join(", ")})` : "");
  const sure = `model P(problem) ${confidence.toFixed(CONFIDENCE_DIGITS)}`;
  return why ? `${why}; ${sure}` : sure;
}

export function problemBadge(problem) {
  const badge = document.createElement("span");
  badge.className = `badge ${problem ? "bad" : "good"}`;
  badge.textContent = problem ? "Problem" : "OK";
  return badge;
}

export function entryItem(entry) {
  const meta = document.createElement("p");
  meta.className = "entry-meta";
  meta.textContent = `${entry.date} · ${entry.wellbore} · ${entry.hours} h · ${entry.activity}`;
  meta.append(" ", problemBadge(entry.problem));
  const text = document.createElement("p");
  text.className = "entry-text";
  text.textContent = entry.text;
  const item = document.createElement("li");
  item.className = "entry";
  item.append(meta, text);
  return item;
}
