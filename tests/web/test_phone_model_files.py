import json
import shutil
import subprocess
from typing import Any

import pytest

from server.modelfiles import UNAVAILABLE
from server.settings import settings

NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
WEB_JS = settings.web_dir / "js"
SERVICE_UNAVAILABLE = 503
NOT_LOADED = "The models did not load on this phone: "

# A page stand-in for node: storage with phone mode switched on, the window events the API client
# sends, a fetch that answers with inputs.answer (or fails as an unreachable laptop when it is
# null), and an empty wllama, since phone mode stops before any model loads.
PAGE = """
import { register } from "node:module";
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  if (specifier === "/vendor/wllama/index.js") {
    return { url: "data:text/javascript,export class Wllama {}", shortCircuit: true };
  }
  return next(specifier, context);
}`));
const store = new Map([["fieldmind.ondevice", "on"]]);
globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, v); }, removeItem: (k) => { store.delete(k); } };
globalThis.window = new EventTarget();
globalThis.location = new URL("http://phone/");
let serverDown = 0;
window.addEventListener("fieldmind:server-down", () => { serverDown += 1; });
console.warn = () => {};
globalThis.fetch = async () => {
  if (inputs.answer === null) throw new TypeError("Failed to fetch");
  return new Response(JSON.stringify({ detail: inputs.answer.detail }),
    { status: inputs.answer.status, headers: { "content-type": "application/json" } });
};
"""
PHONE_MODE_START = """
const phone = await import(inputs.phonemode);
const element = () => ({ textContent: "", hidden: false, checked: false,
  classList: { add: () => {}, remove: () => {} }, addEventListener: () => {} });
const status = element();
phone.initPhoneMode(element(), status, element());
for (let tick = 0; tick < 100 && !status.textContent.startsWith(inputs.notLoaded); tick += 1) {
  await new Promise((resolve) => { setTimeout(resolve, 10); });
}
process.stdout.write(JSON.stringify({ shown: status.textContent, serverDown }));
"""
API_GET = """
const api = await import(inputs.api);
const error = await api.getJson("/api/ondevice").catch((err) => err);
process.stdout.write(JSON.stringify({ shown: error.message, serverDown }));
"""


def _page(run: str, answer: dict[str, Any] | None) -> Any:
    assert NODE is not None
    inputs = {"answer": answer, "notLoaded": NOT_LOADED,
              "phonemode": (WEB_JS / "phonemode.js").as_uri(), "api": (WEB_JS / "api.js").as_uri()}
    script = f"const inputs = {json.dumps(inputs)};{PAGE}{run}"
    result = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True,
                            text=True, check=True, timeout=NODE_TIMEOUT_S)
    return json.loads(result.stdout)


@needs_node
def test_model_files_the_laptop_refuses_get_a_restart_message_and_no_server_down_alarm() -> None:
    run = _page(PHONE_MODE_START, {"status": SERVICE_UNAVAILABLE, "detail": UNAVAILABLE})

    assert run == {"shown": NOT_LOADED + "The laptop's model files changed. Restart FieldMind on "
                                         "the laptop. Then turn this on again.",
                   "serverDown": 0}


@needs_node
def test_a_model_server_that_is_down_keeps_the_start_it_message_and_the_alarm() -> None:
    run = _page(API_GET, {"status": SERVICE_UNAVAILABLE,
                          "detail": "activity server is not reachable"})

    assert run == {"shown": "activity server is not reachable. Start it on the laptop and retry.",
                   "serverDown": 1}


@needs_node
def test_an_unreachable_laptop_still_asks_to_turn_phone_mode_on_once_while_it_is_reachable(
        ) -> None:
    run = _page(PHONE_MODE_START, None)

    assert run == {"shown": NOT_LOADED + "Turn this on once while the laptop is reachable. Cannot "
                                         "reach the laptop (Failed to fetch). Check the Wi-Fi.",
                   "serverDown": 0}
