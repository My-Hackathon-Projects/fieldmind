import json
import shutil
import subprocess
from typing import Any

import pytest

from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
MODULE = (settings.web_dir / "js" / "speech.js").as_uri()


def _speech(expression: str, inputs: Any) -> Any:
    assert NODE is not None
    script = (f"const m = await import({json.dumps(MODULE)});"
              f"const inputs = {json.dumps(inputs)};"
              f"process.stdout.write(JSON.stringify({expression}));")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


@needs_node
@pytest.mark.parametrize(("case", "route"), [
    ({"reachable": True, "laptopFailed": False, "onDevice": True}, "laptop"),
    ({"reachable": True, "laptopFailed": False, "onDevice": False}, "laptop"),
    ({"reachable": False, "laptopFailed": False, "onDevice": True}, "device"),
    ({"reachable": True, "laptopFailed": True, "onDevice": True}, "device"),
    ({"reachable": False, "laptopFailed": False, "onDevice": False}, "silent"),
    ({"reachable": True, "laptopFailed": True, "onDevice": False}, "silent"),
])
def test_travis_speaks_with_the_laptop_voice_and_falls_back_to_the_device(
        case: dict[str, bool], route: str) -> None:
    assert _speech("m.speechRoute(inputs)", case) == route


def _voice(name: str, lang: str = "en-US", *, local: bool = True) -> dict[str, Any]:
    return {"name": name, "lang": lang, "localService": local, "default": False}


def _chosen(voices: list[dict[str, Any]], *, online: bool = True) -> Any:
    return _speech("m.chooseVoice(inputs.voices, { online: inputs.online })?.name ?? null",
                   {"voices": voices, "online": online})


@needs_node
def test_fred_and_the_other_novelty_voices_are_never_chosen() -> None:
    assert _chosen([_voice("Fred"), _voice("Zarvox"), _voice("Grandpa (English (US))")]) is None
    assert _chosen([_voice("Fred"), _voice("Samantha")]) == "Samantha"


@needs_node
def test_a_male_voice_beats_a_better_female_one_and_enhanced_beats_plain() -> None:
    assert _chosen([_voice("Samantha (Enhanced)"), _voice("Aaron")]) == "Aaron"
    assert _chosen([_voice("Aaron"), _voice("Aaron (Enhanced)")]) == "Aaron (Enhanced)"
    assert _chosen([_voice("Samantha"), _voice("Samantha (Enhanced)")]) == "Samantha (Enhanced)"


@needs_node
def test_a_natural_male_voice_comes_before_any_other_american_voice() -> None:
    assert _chosen([_voice("Samantha"), _voice("Evan"), _voice("Daniel", "en-GB")]) == "Evan"


@needs_node
def test_an_online_voice_is_chosen_only_while_the_network_is_there() -> None:
    voices = [_voice("Microsoft Guy Online (Natural)", local=False), _voice("Samantha")]
    assert _chosen(voices, online=True) == "Microsoft Guy Online (Natural)"
    assert _chosen(voices, online=False) == "Samantha"


@needs_node
def test_an_iphone_male_voice_beats_its_american_female_default() -> None:
    assert _chosen([_voice("Samantha"), _voice("Arthur", "en-GB")]) == "Arthur"
    assert _chosen([_voice("Samantha"), _voice("Rishi", "en-IN")]) == "Rishi"


@needs_node
def test_another_english_voice_is_used_when_there_is_no_american_one() -> None:
    assert _chosen([_voice("Thomas", "fr-FR"), _voice("Daniel", "en_GB")]) == "Daniel"


@needs_node
def test_without_an_english_voice_the_browser_default_is_left_to_choose() -> None:
    assert _chosen([_voice("Thomas", "fr-FR")]) is None
