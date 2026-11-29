import json
import re
import shutil
import subprocess
from collections import Counter
from html.parser import HTMLParser
from typing import Any

import pytest

from pipeline.config import HIDDEN_PROBLEMS_FILE
from server.settings import settings

WEB = settings.web_dir
NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

# A document that only builds elements and sets text: innerHTML throws, so a module that parses
# markup fails the test. Text is kept as string children, as text nodes in a browser.
FAKE_DOM = """
class FakeElement {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.hidden = false; this.value = "";
    this.className = ""; this.options = [];
    const names = new Set();
    this.classList = { add: (n) => names.add(n), remove: (n) => names.delete(n),
      contains: (n) => names.has(n) };
  }
  set textContent(text) { this.children = [String(text)]; }
  get textContent() {
    return this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join("");
  }
  set innerHTML(_) { throw new Error("innerHTML used"); }
  append(...nodes) {
    this.children.push(...nodes);
    if (this.tagName === "select") this.options.push(...nodes);
  }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  addEventListener() {}
  find(className) {
    if (this.className === className) return this;
    for (const child of this.children) {
      const found = typeof child === "string" ? null : child.find(className);
      if (found) return found;
    }
    return null;
  }
}
const elements = new Map();
globalThis.document = {
  createElement: (tag) => new FakeElement(tag),
  getElementById: (id) => elements.get(id),
};
globalThis.window = { addEventListener() {}, dispatchEvent() {} };
for (const [id, tag] of [["hidden-message", "p"], ["hidden-groups", "ul"],
  ["hidden-more", "button"], ["hidden-away", "p"], ["hidden-wellbore", "select"],
  ["hidden-reason", "select"]]) {
  elements.set(id, new FakeElement(tag));
}
elements.get("hidden-wellbore").options.push(new FakeElement("option"));
elements.get("hidden-away").hidden = true;
const el = (id) => elements.get(id);
"""
FOLLOWING = [{"id": f"A_2001_01_02#{n}", "wellbore": "NO 1/1-A", "date": "2001-01-02",
              "hours": 1.0, "text": f"Pumped LCM pill {n}", "activity": "drilling_drill",
              "problem": n == 4, "problem_type": ""} for n in (2, 3, 4)]
ENTRY = {"id": "A_2001_01_02#1", "wellbore": "NO 1/1-A", "date": "2001-01-02", "hours": 2.5,
         "text": "Losses <b>3 m3/hr</b> & static", "activity": "drilling_drill",
         "problem": False, "problem_type": "", "reason": "both", "confidence": 0.8123,
         "terms": ["losses"], "following": FOLLOWING}
PAGE: dict[str, Any] = {"ready": True, "message": "", "wellbores": ["NO 1/1-A", "NO 2/2-B"],
        "total_entries": 1, "total_groups": 1, "offset": 0, "next_offset": 1,
        "groups": [{"wellbore": "NO 1/1-A", "date": "2001-01-02", "entries": [ENTRY]}]}


def _hidden(expression: str, inputs: Any, setup: str = "") -> Any:
    assert NODE is not None
    url = (WEB / "js" / "hidden.js").as_uri()
    script = (f"{FAKE_DOM}const m = await import({json.dumps(url)});"
              f"const inputs = {json.dumps(inputs)};{setup}"
              f"process.stdout.write(JSON.stringify({expression}));")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


@needs_node
def test_an_item_shows_the_entry_as_text_with_its_reason_confidence_and_what_followed() -> None:
    setup = "const item = m.hiddenItem(inputs);"
    shown = _hidden("""{
  text: item.find("entry-text").children,
  meta: item.find("entry-meta").textContent,
  terms: item.find("hint").textContent,
  following: item.children.at(-1).textContent,
  collapsed: item.children.at(-1).tagName,
}""", ENTRY, setup)

    assert shown["text"] == ["Losses <b>3 m3/hr</b> & static"]
    assert shown["meta"] == ("OK by the crew Flagged by the model and a safety term "
                             "2.5 h · drilling_drill · model P(problem) 0.81")
    assert shown["terms"] == "Safety terms: losses"
    assert shown["collapsed"] == "details"
    assert shown["following"].startswith("Next 3 in this report")
    assert all(after["text"] in shown["following"] for after in FOLLOWING)


@needs_node
def test_a_day_is_titled_by_wellbore_and_date() -> None:
    title = _hidden("m.hiddenGroup(inputs).children[0].textContent", PAGE["groups"][0])
    assert title == "NO 1/1-A · 2001-01-02"


@needs_node
def test_a_page_fills_the_filters_the_list_and_the_more_button() -> None:
    setup = """
const asked = [];
const fetchPage = async (path) => { asked.push(path); return inputs; };
el("hidden-reason").value = "both";
await m.loadHidden({ fetchPage });
await m.loadHidden({ more: true, fetchPage });
"""
    shown = _hidden("""{ asked, days: el("hidden-groups").children.length,
  wellbores: el("hidden-wellbore").options.slice(1).map((o) => o.value),
  more: !el("hidden-more").hidden, message: el("hidden-message").textContent }""", PAGE, setup)

    assert shown["asked"] == [f"/api/hidden?reason=both&offset={n}" for n in (0, 1)]
    assert shown["days"] == 2
    assert shown["wellbores"] == PAGE["wellbores"]
    assert shown["more"] is True
    assert shown["message"] == "1 entry on 1 report day."


@needs_node
def test_flags_that_are_not_ready_show_the_laptops_message() -> None:
    message = "Hidden problems are not ready: they have not been built. Run make flags."
    setup = "await m.loadHidden({ fetchPage: async () => inputs });"
    shown = _hidden("""{ message: el("hidden-message").textContent,
  days: el("hidden-groups").children.length, more: !el("hidden-more").hidden }""",
                    {**PAGE, "ready": False, "message": message, "groups": []}, setup)
    assert shown == {"message": message, "days": 0, "more": False}


@needs_node
@pytest.mark.parametrize("stale", ["page", "error"])
def test_a_page_asked_for_before_the_filters_changed_is_dropped(stale: str) -> None:
    setup = """
let release;
const slow = new Promise((resolve, reject) => { release = inputs.stale === "page"
  ? () => resolve({ ...inputs.page, ready: false, message: "old" })
  : () => reject(Object.assign(new Error("old"), { status: 0 })); });
const first = m.loadHidden({ fetchPage: () => slow });
await m.loadHidden({ fetchPage: async () => inputs.page });
release();
await first;
"""
    shown = _hidden("""{ message: el("hidden-message").textContent,
  days: el("hidden-groups").children.length, away: !el("hidden-away").hidden }""",
                    {"page": PAGE, "stale": stale}, setup)
    assert shown == {"message": "1 entry on 1 report day.", "days": 1, "away": False}


class _Text(HTMLParser):
    def __init__(self, element_id: str) -> None:
        super().__init__()
        self.element_id = element_id
        self.inside = False
        self.text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.inside = self.inside or ("id", self.element_id) in attrs

    def handle_endtag(self, tag: str) -> None:
        if tag == "p":
            self.inside = False

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.text += data


def _index_text(element_id: str) -> str:
    parser = _Text(element_id)
    parser.feed((WEB / "index.html").read_text(encoding="utf-8"))
    return " ".join(parser.text.split())


@needs_node
def test_with_the_laptop_away_the_tab_says_it_needs_the_laptop_calmly() -> None:
    setup = """
const away = Object.assign(new Error("Cannot reach the laptop"), { status: 0 });
await m.loadHidden({ fetchPage: async () => { throw away; } });
"""
    shown = _hidden("""{ away: !el("hidden-away").hidden,
  message: el("hidden-message").textContent,
  error: el("hidden-message").classList.contains("error") }""", None, setup)

    assert shown == {"away": True, "message": "", "error": False}
    assert _index_text("hidden-away") == "Hidden problems need the laptop."


def test_the_measured_precision_line_gives_the_judged_sample_as_recorded() -> None:
    recorded = json.loads(HIDDEN_PROBLEMS_FILE.read_text())
    counts = Counter(entry["verdict"] for entry in recorded["entries"])
    line = _index_text("hidden-measured")
    numbers = [int(n) for n in re.findall(r"\d+", line)]

    assert numbers == [len(recorded["entries"]), counts["real problem"],
                       counts["not a problem"], counts["unclear"]]
    assert "not a drilling engineer" in line
