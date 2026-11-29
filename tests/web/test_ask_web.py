import json
import shutil
import subprocess
from typing import Any

import pytest

from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "ask.js").as_uri()

# Just enough of the DOM for the Ask tab: elements are found by id, text goes in only through
# textContent or as a string child, and any use of markup throws.
FAKE_DOM = """
class FakeNode {
  constructor(tag) {
    this.tag = tag; this.children = []; this.hidden = false; this.className = "";
    this.id = ""; this.href = null; this.title = "";
    this.classList = { add() {}, remove() {} };
  }
  set textContent(text) { this.children = [String(text)]; }
  get textContent() {
    return this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join("");
  }
  set innerHTML(_) { throw new Error("innerHTML used"); }
  get firstChild() { return this.children[0]; }
  append(...nodes) { this.children.push(...nodes); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  *walk() {
    yield this;
    for (const child of this.children) if (typeof child !== "string") yield* child.walk();
  }
}
const page = new Map(["ask-answer", "ask-sources", "ask-result"]
  .map((id) => [id, Object.assign(new FakeNode("div"), { id })]));
globalThis.document = {
  createElement: (tag) => new FakeNode(tag),
  getElementById: (id) => page.get(id),
};
"""
SOURCES = [{"n": n, "id": f"A_2001_01_0{n}#1", "wellbore": "NO 1/1-A", "date": f"2001-01-0{n}",
            "hours": 1.0, "text": f"Lost returns {n}", "activity": "drilling_drill",
            "problem": True, "problem_type": ""} for n in (1, 2)]


def _ask(expression: str, inputs: Any) -> Any:
    assert NODE is not None
    script = (f"{FAKE_DOM}const m = await import({json.dumps(MODULE)});"
              f"const inputs = {json.dumps(inputs)};"
              f"process.stdout.write(JSON.stringify({expression}));")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


@needs_node
def test_every_citation_in_the_answer_links_to_a_source_shown_under_it() -> None:
    shown = _ask("""(() => {
  m.renderAnswer(inputs);
  const all = (id) => [...page.get(id).walk()];
  return {
    links: all("ask-answer").filter((n) => n.href).map((n) => n.href),
    ids: all("ask-sources").map((n) => n.id).filter(Boolean),
    shown: !page.get("ask-result").hidden,
  };
})()""", {"answer": "Losses [1], then cured [2].", "sources": SOURCES})

    assert shown["links"] == ["#source-1", "#source-2"]
    assert {link.removeprefix("#") for link in shown["links"]} <= set(shown["ids"])
    assert shown["shown"] is True


@needs_node
def test_audio_that_started_counts_as_the_laptop_speaking() -> None:
    playing = "m.laptopAudioStarted({ paused: false, currentTime: 0 })"
    played_then_paused = "m.laptopAudioStarted({ paused: true, currentTime: 1.2 })"
    never_started = "m.laptopAudioStarted({ paused: true, currentTime: 0 })"
    assert _ask(f"[{playing}, {played_then_paused}, {never_started}]", None) == [True, True, False]
