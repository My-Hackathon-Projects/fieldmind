import json
import shutil
import subprocess
from typing import Any

import pytest

from server.incident_summary import NO_CLOSE_MATCH, NOTHING_FOUND
from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "incidents.js").as_uri()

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
const tree = (node) => (typeof node === "string" ? node : {
  tag: node.tag, id: node.id, href: node.href, className: node.className,
  children: node.children.map(tree) });
const elements = Object.fromEntries(["panel", "message", "summary", "audio", "list", "nearest"]
  .map((name) => [name, new FakeNode(name)]));
elements.panel.hidden = true;
elements.nearest.hidden = true;
elements.nearest.open = false;
"""


def entry(n: int, text: str) -> dict[str, Any]:
    return {"n": n, "id": f"R_{n}#1", "wellbore": "NO 15/9-19 A", "date": "1997-07-26",
            "hours": 2.5, "text": text, "activity": "drilling_trip", "problem": n % 2 == 1,
            "problem_type": ""}


RESULT: dict[str, Any] = {
    "summary": "Pipe stuck <b>here</b> [1]. Not in the reports [9].",
    "incidents": [
        {"report": "R_1", "date": "1997-07-26", "wellbore": "NO 15/9-19 A", "md_m": 3558.0,
         "happened": [entry(1, "Pipe <img src=x onerror=alert(1)> stuck")],
         "resolved": [entry(2, "Worked string free")]},
        {"report": "R_3", "date": "1997-07-27", "wellbore": "NO 15/9-19 A", "md_m": None,
         "happened": [entry(3, "Top drive failed")], "resolved": []},
    ],
    "ms": 900.0,
}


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


@needs_node
def test_with_the_laptop_away_the_phone_says_calmly_that_past_incidents_need_it() -> None:
    setup = """
const post = async () => { throw Object.assign(new Error("Cannot reach the laptop"),
  { status: 0 }); };
const incidents = m.createIncidents(elements, { post, say: async () => {} });
await incidents.show("Overpull 25 t at 2840 m");
"""
    out = run(setup, "{ text: elements.message.textContent, classes: [...elements.message.classes],"
                     " hidden: elements.panel.hidden, away: m.INCIDENTS_AWAY }")

    assert out == {"text": "Past incidents need the laptop.", "classes": [], "hidden": False,
                   "away": "Past incidents need the laptop."}


@needs_node
def test_incidents_are_rendered_as_text_with_linked_citations() -> None:
    setup = f"""
const said = [];
const incidents = m.createIncidents(elements, {{ post: async () => ({json.dumps(RESULT)}),
  say: async (audio, text) => {{ said.push(text); }} }});
await incidents.show("Pipe stuck");
"""
    out = run(setup, "{ summary: tree(elements.summary), list: tree(elements.list), said, "
                     "message: elements.message.textContent }")

    summary = out["summary"]["children"]
    assert summary[0] == "Pipe stuck <b>here</b> "
    assert summary[1] == {"tag": "a", "id": None, "href": "#incident-source-1", "className": "",
                          "children": ["[1]"]}
    assert summary[3]["tag"] == "span"
    assert summary[3]["className"] == "cite-missing"
    first, second = out["list"]["children"]
    assert texts(first["children"][0]) == (
        "1997-07-26 · NO 15/9-19 A · 3558 m · report R_1 Partial match")
    happened = first["children"][2]["children"][0]
    assert happened["id"] == "incident-source-1"
    assert "Pipe <img src=x onerror=alert(1)> stuck" in texts(happened)
    assert texts(first["children"][4]["children"][0]).startswith("[2] ")
    assert texts(second["children"][0]).endswith("depth not logged · report R_3 Partial match")
    assert texts(second["children"][4]) == "Nothing more was logged in that report."
    assert out["said"] == [RESULT["summary"]]
    assert out["message"] == ""


@needs_node
def test_an_entry_already_shown_is_not_asked_again_until_cleared() -> None:
    setup = f"""
const asked = [];
const post = async (path, body) => {{ asked.push(body); return {json.dumps(RESULT)}; }};
const incidents = m.createIncidents(elements, {{ post, say: async () => {{}} }});
await incidents.show("Pipe stuck");
await incidents.show("Pipe stuck");
incidents.clear();
await incidents.show("Pipe stuck");
"""
    assert run(setup, "asked") == [{"text": "Pipe stuck"}, {"text": "Pipe stuck"}]


@needs_node
def test_an_entry_the_laptop_missed_is_asked_again_when_it_syncs() -> None:
    setup = f"""
let away = true;
const post = async () => {{
  if (away) throw Object.assign(new Error("away"), {{ status: 0 }});
  return {json.dumps(RESULT)};
}};
const incidents = m.createIncidents(elements, {{ post, say: async () => {{}} }});
await incidents.show("Pipe stuck");
away = false;
await incidents.show("Pipe stuck");
"""
    out = run(setup, "{ items: elements.list.children.length, "
                     "message: elements.message.textContent }")

    assert out == {"items": 2, "message": ""}


@needs_node
def test_a_panel_showing_the_laptop_away_is_asked_again_when_the_laptop_is_back() -> None:
    setup = f"""
let away = true;
const asked = [];
const post = async (path, body) => {{
  asked.push(body.text);
  if (away) throw Object.assign(new Error("away"), {{ status: 0 }});
  return {json.dumps(RESULT)};
}};
const incidents = m.createIncidents(elements, {{ post, say: async () => {{}} }});
await incidents.retry();
await incidents.show("Pipe stuck");
away = false;
await incidents.retry();
await incidents.retry();
"""
    out = run(setup, "{ asked, items: elements.list.children.length, "
                     "message: elements.message.textContent }")

    assert out == {"asked": ["Pipe stuck", "Pipe stuck"], "items": 2, "message": ""}


@needs_node
def test_a_cleared_panel_is_not_asked_again_when_the_laptop_is_back() -> None:
    setup = """
const asked = [];
const post = async (path, body) => {
  asked.push(body.text);
  throw Object.assign(new Error("away"), { status: 0 });
};
const incidents = m.createIncidents(elements, { post, say: async () => {} });
await incidents.show("Pipe stuck");
incidents.clear();
await incidents.retry();
"""
    assert run(setup, "asked") == ["Pipe stuck"]


@needs_node
def test_the_fixed_sentence_is_shown_and_spoken_and_the_nearest_reports_stay_folded() -> None:
    found = {**RESULT, "summary": NO_CLOSE_MATCH}
    setup = f"""
const said = [];
const incidents = m.createIncidents(elements, {{ post: async () => ({json.dumps(found)}),
  say: async (audio, text) => {{ said.push(text); }} }});
elements.nearest.open = true;
await incidents.show("Pipe stuck");
const shown = {{ summary: elements.summary.textContent, said, items: elements.list.children.length,
  hidden: elements.nearest.hidden, open: elements.nearest.open }};
incidents.clear();
"""
    out = run(setup, "{ shown, cleared: { items: elements.list.children.length, "
                     "hidden: elements.nearest.hidden } }")

    assert out == {"shown": {"summary": NO_CLOSE_MATCH, "said": [NO_CLOSE_MATCH], "items": 2,
                             "hidden": False, "open": False},
                   "cleared": {"items": 0, "hidden": True}}


@needs_node
def test_with_no_incident_found_the_sentence_sent_is_shown_and_spoken_once() -> None:
    setup = f"""
const said = [];
const incidents = m.createIncidents(elements, {{
  post: async () => ({{ summary: {json.dumps(NOTHING_FOUND)}, incidents: [], ms: 1 }}),
  say: async (audio, text) => {{ said.push(text); }} }});
await incidents.show("Rigged up cement unit");
"""
    out = run(setup, "{ hidden: elements.nearest.hidden, message: elements.message.textContent, "
                     "summary: elements.summary.textContent, said }")

    assert out == {"hidden": True, "message": "", "summary": NOTHING_FOUND,
                   "said": [NOTHING_FOUND]}
