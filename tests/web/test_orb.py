import json
import shutil
import subprocess
from typing import Any

import pytest

from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "orb.js").as_uri()

# Runs the events through the machine from the start state and records what each one led to.
# inputs.greeted starts most runs after Travis has said hello, which the first tap does.
RUN = """
let state = { ...m.START, greeted: inputs.greeted };
const steps = [];
for (const event of inputs.events) {
  const step = m.transition(state, event);
  state = step.state;
  steps.push([m.viewOf(state), step.effect]);
}
"""


def _orb(expression: str, inputs: Any = None, setup: str = "") -> Any:
    assert NODE is not None
    script = (f"const m = await import({json.dumps(MODULE)});"
              f"const inputs = {json.dumps(inputs)};{setup}"
              f"process.stdout.write(JSON.stringify({expression}));")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


def _run(*events: dict[str, Any], greeted: bool = True) -> list[list[Any]]:
    steps: list[list[Any]] = _orb("steps", {"events": list(events), "greeted": greeted}, RUN)
    return steps


TAP = {"type": "tap"}


@needs_node
def test_a_spoken_question_goes_from_listening_to_thinking_to_speaking_and_back_to_idle() -> None:
    assert _run(TAP, TAP, {"type": "recorded"}, {"type": "heard", "text": " Losses? "},
                {"type": "answered"}, {"type": "ended"}) == [
        ["listening", "record"], ["thinking", "stop"], ["thinking", "transcribe"],
        ["thinking", "ask"], ["speaking", "speak"], ["idle", None]]


@needs_node
def test_a_recording_that_stops_on_its_own_is_transcribed() -> None:
    assert _run(TAP, {"type": "recorded"}) == [["listening", "record"], ["thinking", "transcribe"]]


@needs_node
def test_when_no_speech_is_heard_travis_says_so_and_then_waits() -> None:
    assert _run(TAP, TAP, {"type": "recorded"}, {"type": "heard", "text": "  "},
                {"type": "ended"}) == [
        ["listening", "record"], ["thinking", "stop"], ["thinking", "transcribe"],
        ["speaking", "unheard"], ["idle", None]]


@needs_node
def test_a_tap_while_thinking_is_ignored_and_a_tap_while_speaking_stops_the_answer() -> None:
    assert _run({"type": "typed"}, TAP, {"type": "answered"}, TAP, {"type": "ended"}) == [
        ["thinking", "ask"], ["thinking", None], ["speaking", "speak"], ["idle", "hush"],
        ["idle", None]]


@needs_node
def test_a_typed_question_while_speaking_asks_again() -> None:
    assert _run({"type": "typed"}, {"type": "answered"}, {"type": "typed"}) == [
        ["thinking", "ask"], ["speaking", "speak"], ["thinking", "ask"]]


@needs_node
@pytest.mark.parametrize("taps", [0, 1, 2, 4])
def test_travis_explains_every_failure_aloud_and_then_waits(taps: int) -> None:
    before = [TAP, TAP, {"type": "recorded"}, {"type": "heard", "text": "kick"}][:taps]
    steps = _run(*before, {"type": "explain"}, {"type": "ended"})
    assert steps[-2:] == [["speaking", "speak"], ["idle", None]]


@needs_node
def test_a_failure_while_travis_is_speaking_does_not_interrupt_him() -> None:
    assert _run({"type": "typed"}, {"type": "answered"}, {"type": "explain"}) == [
        ["thinking", "ask"], ["speaking", "speak"], ["speaking", None]]


@needs_node
def test_with_the_laptop_away_a_tap_has_travis_say_he_needs_it_instead_of_recording() -> None:
    assert _run({"type": "away"}, TAP, {"type": "ended"}, {"type": "back"}, TAP) == [
        ["away", None], ["speaking", "check"], ["away", None], ["idle", None],
        ["listening", "record"]]


@needs_node
def test_the_hello_shows_before_the_first_tap_which_says_it_and_then_listens() -> None:
    assert _orb("m.viewOf(m.START)") == "hello"
    assert _run(TAP, {"type": "ended"}, greeted=False) == [
        ["greeting", "greet"], ["listening", "record"]]


@needs_node
def test_a_tap_during_the_hello_starts_listening_at_once() -> None:
    assert _run(TAP, TAP, greeted=False) == [["greeting", "greet"], ["listening", "record"]]


@needs_node
def test_a_typed_question_during_the_hello_is_asked() -> None:
    assert _run(TAP, {"type": "typed"}, greeted=False) == [
        ["greeting", "greet"], ["thinking", "ask"]]


@needs_node
def test_with_the_laptop_gone_during_the_hello_a_tap_stops_it_and_nothing_records() -> None:
    assert _run(TAP, {"type": "away"}, TAP, greeted=False) == [
        ["greeting", "greet"], ["greeting", None], ["away", "hush"]]
    assert _run(TAP, {"type": "away"}, {"type": "ended"}, greeted=False)[-1] == ["away", None]


@needs_node
def test_the_laptop_going_away_while_listening_drops_the_recording() -> None:
    assert _run(TAP, {"type": "away"}, {"type": "recorded"}) == [
        ["listening", "record"], ["away", "cancel"], ["away", None]]


@needs_node
def test_a_spoken_answer_keeps_playing_when_the_laptop_goes_away_and_then_the_orb_dims() -> None:
    assert _run({"type": "typed"}, {"type": "answered"}, {"type": "away"}, {"type": "ended"}) == [
        ["thinking", "ask"], ["speaking", "speak"], ["speaking", None], ["away", None]]


@needs_node
def test_every_view_has_its_own_accessible_label_and_caption() -> None:
    texts = _orb("m.VIEWS.map((v) => m.orbText(v))", setup="")
    views = _orb("m.VIEWS")
    assert views == ["idle", "hello", "greeting", "listening", "thinking", "speaking", "away"]
    assert len({text["label"] for text in texts}) == len(views)
    # The hello stays on screen while Travis says it.
    assert texts[1]["caption"] == texts[2]["caption"]
    assert len({text["caption"] for text in texts}) == len(views) - 1
    assert texts[0]["caption"] == "Tap Travis and ask a question"
    assert texts[2]["caption"] == "Hi, I\u2019m Travis. How can I help you?"
    assert texts[-1]["caption"] == "Travis is waiting for the laptop"


@needs_node
def test_the_microphone_level_is_zero_for_silence_and_capped_at_one() -> None:
    levels = _orb("inputs.map((s) => m.levelOf(Uint8Array.from(s)))",
                  [[128] * 64, [0, 255] * 32, [120, 136] * 32])
    assert levels[0] == 0
    assert levels[1] == 1
    assert 0 < levels[2] < 1


@needs_node
def test_the_spoken_level_has_one_value_per_frame_with_the_loudest_frame_at_one() -> None:
    setup = """
const rate = 1000;
const samples = new Float32Array(250);
samples.fill(0.5, 0, 100);
samples.fill(0.25, 100, 200);
"""
    assert _orb("m.envelope(samples, rate, 100)", setup=setup) == [1, 0.5, 0]
