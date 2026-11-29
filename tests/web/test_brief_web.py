import json
import shutil
import subprocess
from typing import Any

import pytest

from server.flags import Reason
from server.settings import settings
from server.shift_brief import shift_brief
from server.shift_brief_routes import brief_response
from server.store import Entry

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "brief.js").as_uri()
WELLBORE = "NO 15/9-19 S"

# Just enough of the DOM for the modules: text goes in only through textContent or as a string
# child, and any use of markup throws.
FAKE_DOM = """
class FakeNode {
  constructor(tag) {
    this.tag = tag; this.children = []; this.hidden = false; this.className = "";
    this.id = null; this.href = null;
    this.classes = new Set();
    this.classList = { add: (c) => this.classes.add(c), remove: (c) => this.classes.delete(c) };
  }
  set textContent(text) { this.children = [String(text)]; }
  get textContent() {
    return this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join("");
  }
  set innerHTML(_) { throw new Error("innerHTML used"); }
  insertAdjacentHTML() { throw new Error("insertAdjacentHTML used"); }
  get firstChild() { return this.children[0]; }
  append(...nodes) { this.children.push(...nodes); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
}
globalThis.document = { createElement: (tag) => new FakeNode(tag) };
globalThis.Option = class { constructor(text, value) { this.text = text; this.value = value; } };
const tree = (node) => (typeof node === "string" ? node : {
  tag: node.tag, id: node.id, href: node.href, className: node.className,
  children: node.children.map(tree) });
const elements = Object.fromEntries(["message", "result", "body", "audio", "entries",
  "entriesTitle"].map((name) => [name, new FakeNode(name)]));
elements.result.hidden = true;
elements.picker = { value: "NO 15/9-19 S", options: [new Option("Choose a wellbore", "")],
  append(...options) { this.options.push(...options); } };
const away = () => Object.assign(new Error("Cannot reach the laptop"), { status: 0 });
"""

SHIFT = [
    Entry("R_1992_12_18#1", WELLBORE, "1992-12-18", 4.0, "Drilled <b>8 1/2in</b> hole",
          "drilling_drill", problem=False, problem_type=""),
    Entry("R_1992_12_18#2", WELLBORE, "1992-12-18", 2.0, "Took a kick, shut in the well",
          "drilling_drill", problem=True, problem_type="kick"),
    Entry("R_1992_12_18#3", WELLBORE, "1992-12-18", 6.0, "Losses 3 m3/hr while circulating",
          "drilling_trip", problem=False, problem_type=""),
]


def brief_json(hidden: dict[str, Reason] | None, message: str = "") -> dict[str, Any]:
    made = shift_brief(WELLBORE, SHIFT, hidden, settings.max_tts_chars)
    return brief_response(made, message).model_dump(mode="json")


BRIEF = brief_json({SHIFT[2].id: Reason.TERM})
NOT_READY = "Hidden problems are left out: they have not been built. Run make flags on the laptop."


def node(script: str) -> Any:
    assert NODE is not None
    out = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                         text=True, check=True, timeout=NODE_TIMEOUT_S).stdout
    return json.loads(out)


def run(setup: str, expression: str) -> Any:
    return node(f"{FAKE_DOM}const m = await import({json.dumps(MODULE)});{setup}"
                f"process.stdout.write(JSON.stringify({expression}));")


def texts(item: Any) -> str:
    if isinstance(item, str):
        return item
    return "".join(texts(child) for child in item["children"])


def opened(brief: dict[str, Any]) -> str:
    return f"""
const said = [];
const brief = m.createBrief(elements, {{ get: async () => ({json.dumps(brief)}),
  say: async (audio, text) => {{ said.push(text); }} }});
await brief.open();
"""


@needs_node
def test_the_brief_is_rendered_by_section_with_quotes_and_linked_citations() -> None:
    out = run(opened(BRIEF),
              "{ body: tree(elements.body), entries: tree(elements.entries), said, "
              "hidden: elements.result.hidden, message: elements.message.textContent, "
              "titled: !elements.entriesTitle.hidden }")

    sections = out["body"]["children"]
    assert [texts(section["children"][0]) for section in sections] == [
        "Report hours", "Flagged as a problem", "Hidden problems", "Activity mix"]
    window = sections[0]["children"][1]
    assert window["tag"] == "p"
    assert window["children"][0] == f"3 entries log 12 hours for {WELLBORE} on 1992-12-18."
    assert [c["href"] for c in window["children"][2:]] == [
        "#brief-source-1", "#brief-source-2", "#brief-source-3"]
    quote = sections[1]["children"][3]
    assert (quote["tag"], quote["className"]) == ("blockquote", "quote")
    assert quote["children"][0] == "Took a kick, shut in the well"
    assert quote["children"][2] == {"tag": "a", "id": None, "href": "#brief-source-2",
                                    "className": "", "children": ["[2]"]}
    assert texts(sections[2]) == ("Hidden problems"
                                  "FieldMind flags 1 entry logged as OK. [3]"
                                  "Losses 3 m3/hr while circulating [3]")
    first, _, third = out["entries"]["children"]
    assert first["id"] == "brief-source-1"
    assert "Drilled <b>8 1/2in</b> hole" in texts(first)
    assert texts(third["children"][0]).endswith("Flagged by a safety term")
    assert out["said"] == [BRIEF["spoken"]]
    assert "[" not in out["said"][0]
    assert (out["hidden"], out["message"], out["titled"]) == (False, "", True)


@needs_node
def test_without_fieldmind_flags_the_hidden_section_says_why() -> None:
    out = run(opened(brief_json(None, NOT_READY)), "tree(elements.body)")

    titles = [texts(section["children"][0]) for section in out["children"]]
    assert titles == ["Report hours", "Flagged as a problem", "Activity mix", "Hidden problems"]
    assert texts(out["children"][3]) == f"Hidden problems{NOT_READY}"


@needs_node
def test_an_empty_window_shows_only_its_sentence_and_no_entry_list() -> None:
    empty = brief_response(shift_brief(WELLBORE, [], {}, settings.max_tts_chars), "")
    out = run(opened(empty.model_dump(mode="json")),
              "{ body: tree(elements.body), titled: !elements.entriesTitle.hidden, said }")

    assert texts(out["body"]) == f"Report hoursNo entries are logged for {WELLBORE}."
    assert out["titled"] is False
    assert out["said"] == [f"No entries are logged for {WELLBORE}."]


@needs_node
def test_with_the_laptop_away_the_brief_says_it_needs_the_laptop() -> None:
    setup = """
const brief = m.createBrief(elements, { get: async () => { throw away(); },
  say: async () => {} });
await brief.open();
"""
    out = run(setup, "{ text: elements.message.textContent, hidden: elements.result.hidden, "
                     "classes: [...elements.message.classes] }")

    assert out == {"text": "The shift brief needs the laptop.", "hidden": True, "classes": []}


@needs_node
def test_a_refused_brief_shows_the_error() -> None:
    setup = """
const brief = m.createBrief(elements, { get: async () => {
  throw Object.assign(new Error("The server rejected the input: unknown wellbore."),
    { status: 422 }); }, say: async () => {} });
await brief.open();
"""
    out = run(setup, "{ text: elements.message.textContent, "
                     "classes: [...elements.message.classes] }")

    assert out == {"text": "Could not prepare the shift brief: The server rejected the input: "
                           "unknown wellbore.", "classes": ["error"]}


@needs_node
def test_speech_that_cannot_reach_the_laptop_keeps_the_brief_on_screen() -> None:
    setup = f"""
const brief = m.createBrief(elements, {{ get: async () => ({json.dumps(BRIEF)}),
  say: async () => {{ throw away(); }} }});
await brief.open();
"""
    out = run(setup, "{ text: elements.message.textContent, hidden: elements.result.hidden }")

    assert out == {"text": "The spoken answer comes back when the laptop is reachable.",
                   "hidden": False}


@needs_node
def test_without_a_wellbore_nothing_is_asked() -> None:
    setup = """
const asked = [];
elements.picker.value = "";
const brief = m.createBrief(elements, { get: async (path) => { asked.push(path); },
  say: async () => {} });
await brief.open();
"""
    out = run(setup, "{ asked, text: elements.message.textContent }")

    assert out == {"asked": [], "text": "Choose a wellbore first."}


@needs_node
def test_only_the_brief_asked_for_last_is_shown_and_spoken() -> None:
    later = brief_json(None, NOT_READY)
    setup = f"""
const said = [];
let release;
const first = new Promise((resolve) => {{ release = resolve; }});
const answers = [first, Promise.resolve({json.dumps(later)})];
const brief = m.createBrief(elements, {{ get: () => answers.shift(),
  say: async (audio, text) => {{ said.push(text); }} }});
const slow = brief.open();
await brief.open();
release({json.dumps(BRIEF)});
await slow;
"""
    out = run(setup, "{ said, sections: elements.body.children.length }")

    assert out == {"said": [later["spoken"]], "sections": 4}


@needs_node
def test_the_query_names_the_wellbore_and_wellbores_are_listed_once() -> None:
    setup = """
const asked = [];
const brief = m.createBrief(elements, { get: async (path) => {
  asked.push(path); return { wellbores: ["NO 15/9-19 S", "NO 15/9-F-1"] }; },
  say: async () => {} });
await brief.loadWellbores();
await brief.loadWellbores();
"""
    out = run(setup, "{ asked, options: elements.picker.options.map((o) => o.value), "
                     "query: m.briefQuery('NO 15/9-19 S') }")

    assert out == {"asked": ["/api/wellbores"], "options": ["", "NO 15/9-19 S", "NO 15/9-F-1"],
                   "query": "/api/brief?wellbore=NO+15%2F9-19+S"}
