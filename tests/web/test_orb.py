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
RUN = """
let state = m.START;
const steps = [];
for (const event of inputs) {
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


def _run(*events: dict[str, Any]) -> list[list[Any]]:
    steps: list[list[Any]] = _orb("steps", list(events), RUN)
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
def test_no_speech_heard_returns_to_idle_and_says_so() -> None:
    assert _run(TAP, TAP, {"type": "recorded"}, {"type": "heard", "text": "  "}) == [
        ["listening", "record"], ["thinking", "stop"], ["thinking", "transcribe"],
        ["idle", "unheard"]]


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
@pytest.mark.parametrize("taps", [1, 2, 4])
def test_a_failure_in_any_phase_returns_to_idle(taps: int) -> None:
    before = [TAP, TAP, {"type": "recorded"}, {"type": "heard", "text": "kick"},
              {"type": "answered"}][:taps]
    assert _run(*before, {"type": "failed"})[-1] == ["idle", None]


@needs_node
def test_with_the_laptop_away_the_orb_dims_and_a_tap_checks_for_it_instead_of_recording() -> None:
    assert _run({"type": "away"}, TAP, {"type": "back"}, TAP) == [
        ["away", None], ["away", "check"], ["idle", None], ["listening", "record"]]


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
    assert views == ["idle", "listening", "thinking", "speaking", "away"]
    assert len({text["label"] for text in texts}) == len(views)
    assert len({text["caption"] for text in texts}) == len(views)
    assert texts[0]["caption"] == "Tap Travis and ask a question"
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
