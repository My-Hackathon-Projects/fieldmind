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


VOICES = [
    {"name": "Thomas", "lang": "fr-FR", "localService": True, "default": True},
    {"name": "Google UK English Female", "lang": "en-GB", "localService": False, "default": False},
    {"name": "Samantha", "lang": "en-US", "localService": True, "default": False},
    {"name": "Google UK English Male", "lang": "en-GB", "localService": False, "default": False},
    {"name": "Daniel (Enhanced)", "lang": "en_GB", "localService": True, "default": False},
]


@needs_node
def test_travis_speaks_with_a_male_english_voice_on_the_device_first() -> None:
    assert _speech("m.chooseVoice(inputs)?.name", VOICES) == "Daniel (Enhanced)"


@needs_node
def test_a_british_male_voice_comes_before_another_male_voice() -> None:
    voices = [{"name": "Alex", "lang": "en-US", "localService": True, "default": True},
              {"name": "Arthur", "lang": "en-GB", "localService": True, "default": False}]
    assert _speech("m.chooseVoice(inputs)?.name", voices) == "Arthur"


@needs_node
def test_a_male_network_voice_comes_before_an_english_voice_that_is_not_known_male() -> None:
    assert _speech("m.chooseVoice(inputs)?.name", VOICES[:4]) == "Google UK English Male"


@needs_node
def test_without_a_known_male_voice_an_english_voice_on_the_device_is_used() -> None:
    assert _speech("m.chooseVoice(inputs)?.name", VOICES[:3]) == "Samantha"


@needs_node
def test_a_network_english_voice_is_used_when_no_english_voice_is_on_the_device() -> None:
    assert _speech("m.chooseVoice(inputs)?.name", VOICES[:2]) == "Google UK English Female"


@needs_node
def test_without_an_english_voice_the_browser_default_is_left_to_choose() -> None:
    assert _speech("m.chooseVoice(inputs) ?? null", VOICES[:1]) is None
