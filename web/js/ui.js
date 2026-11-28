export function showStatus(element, text) {
  element.classList.remove("error");
  element.textContent = text;
}

export function showError(element, err) {
  element.classList.add("error");
  element.textContent = err.message;
}

export function formatMs(ms) {
  return `${Math.round(ms)} ms`;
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
