import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pipeline.data.context import model_input
from pipeline.data.labels import PROBLEM, PROBLEM_LABELS
from pipeline.inference.chat import label_probability, request_body, scored_request_body
from server.app import app
from server.prompts import ACTIVITY, task_description
from server.safety import MODEL_REASON, SAFETY_REASON, decide, load_rules, matched_terms
from server.schemas import CLIENT_ID_PATTERN
from server.settings import settings

client = TestClient(app)
WEB = settings.web_dir
NODE = shutil.which("node")
NODE_TIMEOUT_S = 30
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

CONTENT_TYPES = {
    "/": "text/html",
    "/style.css": "text/css",
    "/js/main.js": "text/javascript",
    "/sw.js": "text/javascript",
    "/manifest.webmanifest": "application/manifest+json",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
}


class _ShellAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.problems: list[str] = []
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = {name: value or "" for name, value in attrs}
        if tag == "style":
            self.problems.append("<style> element")
        if tag == "script" and not names.get("src"):
            self.problems.append("inline <script>")
        if "style" in names:
            self.problems.append(f"style attribute on <{tag}>")
        self.problems += [f"{name} handler on <{tag}>" for name in names if name.startswith("on")]
        self.urls += [names[name] for name in ("src", "href") if name in names]


def _audit_index() -> _ShellAudit:
    audit = _ShellAudit()
    audit.feed((WEB / "index.html").read_text(encoding="utf-8"))
    return audit


def _shell_paths() -> list[str]:
    match = re.search(r"const SHELL = \[(.*?)\];", (WEB / "sw.js").read_text(), re.DOTALL)
    assert match, "sw.js must list its SHELL files"
    return re.findall(r'"([^"]+)"', match.group(1))


def _node(script: str, timezone_name: str | None = None) -> str:
    assert NODE is not None
    env = {**os.environ, "TZ": timezone_name} if timezone_name else None
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True, text=True, check=True, timeout=NODE_TIMEOUT_S, env=env)
    return result.stdout


@pytest.mark.parametrize(("path", "content_type"), CONTENT_TYPES.items())
def test_shell_files_are_served_with_type_and_security_headers(
        path: str, content_type: str) -> None:
    resp = client.get(path)
    assert resp.status_code == 200, path
    assert resp.headers["content-type"].startswith(content_type), path
    assert "default-src 'self'" in resp.headers["content-security-policy"]
    assert resp.headers["x-content-type-options"] == "nosniff"


def test_every_module_is_served_as_javascript() -> None:
    modules = sorted(WEB.glob("js/*.js"))
    assert modules
    for module in modules:
        resp = client.get(f"/js/{module.name}")
        assert resp.headers["content-type"].startswith("text/javascript"), module.name


def test_index_has_no_inline_script_style_or_handlers() -> None:
    assert _audit_index().problems == []


def test_modules_add_no_markup_inline_style_or_code_strings() -> None:
    # A CSS custom property set through the CSSOM is not inline style to the policy; it carries a
    # number, such as the voice level, that the style sheet uses.
    forbidden = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write"
                           r"|\.style\b(?!\.setProperty\(\"--)"
                           r"|cssText|setAttribute\(\s*[\"']style|\beval\(|new Function")
    found = [f"{module.name}: {match.group(0)}" for module in sorted(WEB.glob("js/*.js"))
             for match in forbidden.finditer(module.read_text(encoding="utf-8"))]
    assert found == []


def test_index_loads_only_local_resources_that_exist() -> None:
    urls = _audit_index().urls
    assert urls
    for url in urls:
        assert url.startswith(("/", "#")), url
        if url.startswith("/"):
            assert client.get(url).status_code == 200, url


def test_service_worker_caches_the_whole_shell_and_nothing_under_api_or_models() -> None:
    shell = _shell_paths()
    assert not [path for path in shell if path.startswith(("/api/", "/models/"))]
    for path in shell:
        assert client.get(path).status_code == 200, path
    served = {f"/{p.relative_to(WEB).as_posix()}" for p in WEB.rglob("*") if p.is_file()}
    assert served - {"/sw.js", "/index.html"} <= set(shell)


def test_manifest_is_standalone_with_icons() -> None:
    manifest = client.get("/manifest.webmanifest").json()
    assert manifest["display"] == "standalone"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}


@needs_node
def test_answer_citations_split_from_plain_text() -> None:
    module = (WEB / "js" / "ask.js").as_uri()
    answer = "Losses <b>here</b> [1], cured [12]."
    out = _node(f"import {{ citationParts }} from {json.dumps(module)};"
                f"process.stdout.write(JSON.stringify(citationParts({json.dumps(answer)})));")
    assert json.loads(out) == [
        {"text": "Losses <b>here</b> "}, {"n": 1}, {"text": ", cured "}, {"n": 12}, {"text": "."}]


@needs_node
def test_service_worker_never_answers_api_requests() -> None:
    script = f"""
import {{ readFileSync }} from "node:fs";
import vm from "node:vm";
const listeners = {{}};
const self = {{
  location: {{ origin: "http://phone" }},
  addEventListener: (type, fn) => {{ listeners[type] = fn; }},
}};
const caches = {{ open: () => new Promise(() => {{}}) }};
vm.runInNewContext(readFileSync({json.dumps(str(WEB / "sw.js"))}, "utf8"), {{ self, caches, URL }});
const handled = (method, path) => {{
  let used = false;
  listeners.fetch({{
    request: {{ method, url: "http://phone" + path }},
    respondWith: () => {{ used = true; }},
    waitUntil: () => {{}},
  }});
  return used;
}};
process.stdout.write(JSON.stringify({{
  api: handled("GET", "/api/stats"),
  apiPost: handled("POST", "/api/classify"),
  model: handled("GET", "/models/problem.gguf"),
  shell: handled("GET", "/"),
}}));
"""
    assert json.loads(_node(script)) == {
        "api": False, "apiPost": False, "model": False, "shell": True}


@needs_node
def test_service_worker_serves_cached_vendor_files_without_downloading_them_again() -> None:
    script = f"""
import {{ readFileSync }} from "node:fs";
import vm from "node:vm";
const listeners = {{}};
const fetched = [];
const self = {{
  location: {{ origin: "http://phone" }},
  addEventListener: (type, fn) => {{ listeners[type] = fn; }},
}};
const cache = {{ match: async () => "cached", put: async () => {{}} }};
const caches = {{ open: async () => cache }};
const fetch = async (target) => {{
  fetched.push(new URL(target.url ?? target, "http://phone").pathname);
  return "fresh";
}};
vm.runInNewContext(readFileSync({json.dumps(str(WEB / "sw.js"))}, "utf8"),
  {{ self, caches, fetch, URL, console, AbortSignal }});
const serve = async (path) => {{
  let answer;
  const pending = [];
  listeners.fetch({{
    request: {{ method: "GET", url: "http://phone" + path }},
    respondWith: (promise) => {{ answer = promise; }},
    waitUntil: (promise) => {{ pending.push(promise); }},
  }});
  const body = await answer;
  await Promise.all(pending);
  return body;
}};
const served = {{
  wasm: await serve("/vendor/wllama/wllama.wasm"),
  compat: await serve("/vendor/wllama/compat/wllama.wasm"),
}};
const vendorFetches = fetched.length;
served.shell = await serve("/js/main.js");
process.stdout.write(JSON.stringify({{ served, vendorFetches, fetched }}));
"""
    # Online, app files come fresh from the laptop so a page never mixes two versions of its code.
    assert json.loads(_node(script)) == {
        "served": {"wasm": "cached", "compat": "cached", "shell": "fresh"},
        "vendorFetches": 0, "fetched": ["/js/main.js"]}


@needs_node
def test_service_worker_serves_the_cached_app_when_the_laptop_is_unreachable() -> None:
    script = f"""
import {{ readFileSync }} from "node:fs";
import vm from "node:vm";
const listeners = {{}};
const self = {{
  location: {{ origin: "http://phone" }},
  addEventListener: (type, fn) => {{ listeners[type] = fn; }},
}};
const cache = {{ match: async () => "cached", put: async () => {{}} }};
const caches = {{ open: async () => cache }};
const fetch = async () => {{ throw new TypeError("Load failed"); }};
vm.runInNewContext(readFileSync({json.dumps(str(WEB / "sw.js"))}, "utf8"),
  {{ self, caches, fetch, URL, console, AbortSignal }});
let answer;
listeners.fetch({{
  request: {{ method: "GET", url: "http://phone/js/main.js" }},
  respondWith: (promise) => {{ answer = promise; }},
  waitUntil: () => {{}},
}});
process.stdout.write(JSON.stringify(await answer));
"""
    assert json.loads(_node(script)) == "cached"


@needs_node
def test_the_token_is_read_from_a_pasted_pairing_address_or_given_alone() -> None:
    module = (WEB / "js" / "api.js").as_uri()
    pasted = ["https://10.6.66.129:8443/#token=abc_DEF-123%2B4", "  abc_DEF-123+4  ",
              "https://10.6.66.129:8443/", ""]
    out = _node(f"import {{ tokenFrom }} from {json.dumps(module)};"
                f"process.stdout.write(JSON.stringify({json.dumps(pasted)}.map(tokenFrom)));")
    assert json.loads(out) == ["abc_DEF-123+4", "abc_DEF-123+4", None, None]


# ondevice.js imports wllama by its served path; node gets an empty stand-in, since these tests
# only run the pure functions.
WLLAMA_STUB = """
import { register } from "node:module";
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  if (specifier === "/vendor/wllama/index.js") {
    return { url: "data:text/javascript,export class Wllama {}", shortCircuit: true };
  }
  return next(specifier, context);
}`));
"""
SAFETY_CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).resolve().parents[1] / "server" / "safety_cases.json").read_text())


def _phone(module: str, expression: str, inputs: Any, setup: str = "",
           timezone_name: str | None = None) -> Any:
    url = (WEB / "js" / f"{module}.js").as_uri()
    script = (f"{WLLAMA_STUB}const m = await import({json.dumps(url)});"
              f"const inputs = {json.dumps(inputs)};{setup}"
              f"process.stdout.write(JSON.stringify({expression}));")
    return json.loads(_node(script, timezone_name))


@needs_node
def test_the_phone_matches_safety_terms_exactly_as_the_laptop() -> None:
    texts = [case["text"] for case in SAFETY_CASES]
    phone = _phone("ondevice", "inputs.texts.map((t) => m.matchedTerms(t, "
                   "m.parseTerms(inputs.source)))",
                   {"texts": texts, "source": load_rules().terms_source})
    laptop = [matched_terms(text, load_rules().terms) for text in texts]
    assert phone == laptop == [case["terms"] for case in SAFETY_CASES]


@needs_node
def test_the_phone_decides_and_explains_like_the_laptop() -> None:
    rules = load_rules()
    cases = [(p, case["text"]) for case in SAFETY_CASES[:12]
             for p in (0.0, rules.threshold / 2, rules.threshold, 0.95)]
    phone = _phone("ondevice", "inputs.cases.map(([p, t]) => m.decideProblem(p, t, "
                   "{ threshold: inputs.threshold, terms: m.parseTerms(inputs.source) }))",
                   {"cases": cases, "threshold": rules.threshold, "source": rules.terms_source})
    assert phone == [asdict(decide(p, text, rules)) for p, text in cases]


@needs_node
def test_the_phone_reads_the_problem_probability_from_the_two_labels_like_the_laptop() -> None:
    logprobs = {"problem": -1.2, "ok": -0.4}
    top = [{"token": label, "logprob": lp} for label, lp in logprobs.items()]
    reply = {"choices": [{"message": {"content": "ok"},
                          "logprobs": {"content": [{"top_logprobs": top}]}}]}
    phone = _phone("ondevice", "m.labelProbability(inputs, 'problem')", logprobs)
    assert phone == pytest.approx(label_probability(reply, "problem", list(logprobs)), abs=1e-12)


@needs_node
def test_the_log_tab_names_the_reasons_terms_and_confidence() -> None:
    results = [
        {"problem_reasons": [MODEL_REASON, SAFETY_REASON], "safety_terms": ["kick", "shut in"],
         "problem_confidence": 0.456},
        {"problem_reasons": [], "safety_terms": [], "problem_confidence": 0.031},
    ]
    assert _phone("ui", "inputs.map(m.problemReason)", results) == [
        "crew-convention model and safety term (kick, shut in); model P(problem) 0.46",
        "model P(problem) 0.03"]


@needs_node
def test_service_worker_refuses_requests_to_other_origins() -> None:
    script = f"""
import {{ readFileSync }} from "node:fs";
import vm from "node:vm";
const listeners = {{}};
const self = {{
  location: {{ origin: "https://laptop" }},
  addEventListener: (type, fn) => {{ listeners[type] = fn; }},
}};
const fetched = [];
const fetch = async (target) => {{ fetched.push(String(target)); return "fresh"; }};
const Response = {{ error: () => "network error" }};
vm.runInNewContext(readFileSync({json.dumps(str(WEB / "sw.js"))}, "utf8"),
  {{ self, caches: {{}}, fetch, URL, console, AbortSignal, Response }});
const answers = {{}};
for (const url of ["https://evil.example/js/main.js", "http://169.254.169.254/latest",
                   "https://laptop/api/health", "https://laptop/models/problem.gguf"]) {{
  let answer = null;
  listeners.fetch({{
    request: {{ method: "GET", url }},
    respondWith: (promise) => {{ answer = promise; }},
    waitUntil: () => {{}},
  }});
  answers[url] = answer === null ? "not handled" : await answer;
}}
process.stdout.write(JSON.stringify({{ answers, fetched }}));
"""
    assert json.loads(_node(script)) == {
        "answers": {"https://evil.example/js/main.js": "network error",
                    "http://169.254.169.254/latest": "network error",
                    "https://laptop/api/health": "not handled",
                    "https://laptop/models/problem.gguf": "not handled"},
        "fetched": []}


# The labels file is built from the data, so the tests use a short list with the same shape.
ACTIVITY_LABELS = ["drilling_drill", "drilling_trip", "interruption_waiting_on_weather", "other"]
CLASSIFIER_INPUTS: list[dict[str, Any]] = [
    {"text": "Drilled 12 1/4in hole from 1000 m to 1200 m.", "earlier": []},
    {"text": "Lost circulation, pumped 20 m3 LCM pill.", "earlier": ["Drilled to 2400 m."]},
    {"text": "POOH to shoe.\nFlow check: well static.", "earlier": ["Circulated.", "Pumped slug."]},
    {"text": "Waited on weather, \u00e5 \"heave\" 4 m.", "earlier": ["", "Rigged up."]},
]
# Answers the phone's requests the way llama-server does, and keeps every request it was sent.
RECORDING_CHAT = """
const sent = [];
const chat = async (body) => {
  sent.push(body);
  const label = body.grammar.split('"')[1];
  return { choices: [{ message: { content: ` ${label}\\n` },
    logprobs: { content: [{ token: label, logprob: -0.5 }] } }] };
};
"""


def _phone_requests(task: str, labels: list[str]) -> Any:
    model = {"system": task_description(task), "labels": labels}
    run = "activityLabel" if task == ACTIVITY else "problemProbability"
    url = (WEB / "js" / "ondevice.js").as_uri()
    script = (f"{WLLAMA_STUB}{RECORDING_CHAT}const m = await import({json.dumps(url)});"
              f"const model = {json.dumps(model)};"
              f"const results = [];"
              f"for (const {{ text, earlier }} of {json.dumps(CLASSIFIER_INPUTS)}) {{"
              f"  results.push(await m.{run}(chat, model, m.modelInput(text, earlier)));"
              f"}}"
              f"process.stdout.write(JSON.stringify({{ sent, results }}));")
    return json.loads(_node(script))


@needs_node
def test_the_phone_asks_the_activity_model_exactly_what_the_laptop_asks() -> None:
    system = task_description(ACTIVITY)

    phone = _phone_requests(ACTIVITY, ACTIVITY_LABELS)

    assert phone["sent"] == [
        request_body(system, model_input(case["text"], case["earlier"]), ACTIVITY_LABELS)
        for case in CLASSIFIER_INPUTS]
    assert phone["results"] == [ACTIVITY_LABELS[0]] * len(CLASSIFIER_INPUTS)


@needs_node
def test_the_phone_asks_the_problem_model_what_the_laptop_asks_one_label_at_a_time() -> None:
    system = task_description(PROBLEM)
    labels = list(PROBLEM_LABELS)
    shared = ("messages", "temperature", "chat_template_kwargs", "logprobs")

    phone = _phone_requests(PROBLEM, labels)

    users = [model_input(case["text"], case["earlier"]) for case in CLASSIFIER_INPUTS]
    assert phone["sent"] == [{**request_body(system, user, [label]), "logprobs": True,
                              "top_logprobs": 1} for user in users for label in labels]
    laptop = [scored_request_body(system, user, labels) for user in users]
    assert [{key: body[key] for key in shared} for body in phone["sent"][::len(labels)]] == [
        {key: body[key] for key in shared} for body in laptop]
    assert phone["results"] == [0.5] * len(CLASSIFIER_INPUTS)


@needs_node
def test_the_phone_takes_the_reply_text_as_the_label_or_refuses_it_like_the_laptop() -> None:
    replies = [{"choices": [{"message": {"content": " drilling_trip\n"}}]},
               {"choices": [{"message": {"content": "drilling"}}]},
               {"choices": []}]

    out = _phone("ondevice", "inputs.replies.map((reply) => { try { return "
                 "m.replyLabel(reply, inputs.labels); } catch (err) { return err.message; } })",
                 {"replies": replies, "labels": ACTIVITY_LABELS})

    assert out[0] == "drilling_trip"
    assert out[1] == ('The on-device model returned "drilling", which is not one of its labels')
    assert out[2].startswith("The on-device model sent no reply")


# Each phase is one page load over the same storage: it adds entries, flushes, then lets the
# scheduled retry run `retries` times. A send answers with the next outcome: "ok", or the HTTP
# status of the error (0 for unreachable).
OUTBOX_RUN = """
const store = new Map();
const storage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, v); } };
const sent = [];
const delays = [];
const summaries = [];
for (const phase of inputs.phases) {
  const outcomes = [...phase.outcomes];
  const send = async (body) => {
    sent.push(body);
    const outcome = outcomes.shift() ?? "ok";
    if (outcome === "ok") return { recorded: true };
    throw Object.assign(new Error(`refused with ${outcome}`), { status: outcome });
  };
  const timers = [];
  const outbox = m.createOutbox({ storage, send, cancel: () => {},
    schedule: (fn, ms) => { delays.push(ms); timers.push(fn); return timers.length; } });
  for (const item of phase.add ?? []) await outbox.add(item);
  if (phase.flush) await outbox.flush();
  for (let i = 0; i < (phase.retries ?? 0); i += 1) await timers.at(-1)();
  summaries.push(outbox.summary());
}
const result = { sent, delays, summaries, saved: JSON.parse(store.get("fieldmind.outbox")) };
"""


def _item(n: int) -> dict[str, Any]:
    return {"id": f"{n:032x}", "wellbore": "NO 1/1-A", "text": f"entry {n}",
            "earlier": [f"entry {n - 1}"] if n > 1 else [],
            "logged_at": "2026-11-28T09:15:00+01:00",
            "phone": {"activity": "drilling_drill", "problem": False}}


def _outbox(phases: list[dict[str, Any]]) -> Any:
    return _phone("outbox", "result", {"phases": phases}, OUTBOX_RUN)


@needs_node
def test_entries_logged_without_the_laptop_survive_a_reload_and_go_in_order_once() -> None:
    items = [_item(n) for n in (1, 2, 3)]

    run = _outbox([{"add": items, "outcomes": [0, 0, 0]},
                   {"flush": True, "outcomes": []}])

    sent = [body["id"] for body in run["sent"]]
    assert sent == [items[0]["id"]] * 3 + [item["id"] for item in items]
    assert run["summaries"] == [{"waiting": 3, "refused": []}, {"waiting": 0, "refused": []}]
    assert run["saved"] == []


@needs_node
def test_a_sent_entry_carries_only_what_the_laptop_stores() -> None:
    run = _outbox([{"add": [_item(2)], "outcomes": []}])

    assert run["sent"] == [{key: _item(2)[key]
                            for key in ("id", "wellbore", "text", "earlier", "logged_at")}]


@needs_node
def test_an_entry_whose_answer_was_lost_is_sent_again_under_the_same_id() -> None:
    run = _outbox([{"add": [_item(1)], "outcomes": [0]}, {"flush": True, "outcomes": []}])

    assert [body["id"] for body in run["sent"]] == [_item(1)["id"]] * 2


@needs_node
@pytest.mark.parametrize("status", [0, 401, 404, 429, 500, 502, 503])
def test_an_entry_stays_on_the_phone_and_is_retried_later_when_the_laptop_cannot_take_it(
        status: int) -> None:
    run = _outbox([{"add": [_item(1), _item(2)], "outcomes": [status, status]}])

    assert [body["id"] for body in run["sent"]] == [_item(1)["id"], _item(1)["id"]]
    assert run["saved"] == [_item(1), _item(2)]
    assert run["delays"] == [2000, 4000]


@needs_node
def test_retries_wait_twice_as_long_each_time_up_to_a_minute() -> None:
    run = _outbox([{"add": [_item(1)], "outcomes": [0] * 8 + ["ok"], "retries": 8}])

    assert run["delays"] == [2000, 4000, 8000, 16000, 32000, 60000, 60000, 60000]
    assert len(run["sent"]) == 9
    assert run["saved"] == []


@needs_node
@pytest.mark.parametrize("status", [413, 422])
def test_an_entry_the_laptop_refuses_is_kept_aside_with_the_reason_and_the_rest_still_go(
        status: int) -> None:
    run = _outbox([{"add": [_item(1), _item(2)], "outcomes": [status, "ok"]}])

    assert [body["id"] for body in run["sent"]] == [_item(1)["id"], _item(2)["id"]]
    refused = {**_item(1), "refused": f"refused with {status}"}
    assert run["saved"] == [refused]
    assert run["summaries"] == [{"waiting": 0, "refused": [refused]}]
    assert run["delays"] == []


@needs_node
def test_entry_ids_have_the_shape_the_laptop_accepts_and_differ() -> None:
    ids = _phone("outbox", "Array.from({ length: 50 }, () => m.newEntryId())", None)

    assert all(re.fullmatch(CLIENT_ID_PATTERN, entry_id) for entry_id in ids)
    assert len(set(ids)) == len(ids)


@needs_node
@pytest.mark.parametrize(("zone", "expected"), [
    ("America/New_York", "2026-02-28T21:30:00-05:00"),
    ("Asia/Kolkata", "2026-03-01T08:00:00+05:30"),
    ("UTC", "2026-03-01T02:30:00+00:00"),
])
def test_the_logged_time_carries_the_phones_offset_and_the_same_instant(
        zone: str, expected: str) -> None:
    instant = "2026-03-01T02:30:00Z"

    stamp = _phone("outbox", "m.localTimestamp(new Date(inputs))", instant, timezone_name=zone)

    assert stamp == expected
    assert datetime.fromisoformat(stamp) == datetime(2026, 3, 1, 2, 30, tzinfo=UTC)


@needs_node
def test_an_entry_added_while_another_is_being_sent_goes_next() -> None:
    setup = """
const store = new Map();
const storage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, v); } };
let release;
const gate = new Promise((resolve) => { release = resolve; });
const sent = [];
const send = async (body) => {
  sent.push(body.id);
  if (sent.length === 1) await gate;
  return { recorded: true };
};
const outbox = m.createOutbox({ storage, send, schedule: () => 0, cancel: () => {} });
const first = outbox.add(inputs[0]);
await Promise.resolve();
const second = outbox.add(inputs[1]);
release();
await Promise.all([first, second]);
"""
    run = _phone("outbox", "{ sent, left: outbox.summary() }", [_item(1), _item(2)], setup)

    assert run == {"sent": [_item(1)["id"], _item(2)["id"]], "left": {"waiting": 0, "refused": []}}


# The laptop's /api/classify answer for an entry without a wellbore: only extras in phone mode.
LAPTOP_RUN = """
const warned = [];
console.warn = (...args) => { warned.push(String(args[0])); };
const post = async () => {
  if (inputs.status === null) return inputs.answer;
  throw Object.assign(new Error(`refused with ${inputs.status}`), { status: inputs.status });
};
const laptop = await m.fromLaptop({ text: "Drilled ahead.", earlier: [], wellbore: null }, post);
"""


@needs_node
@pytest.mark.parametrize("status", [0, 429, 500, 502, 503])
def test_a_laptop_error_in_phone_mode_leaves_the_phone_result_without_similar_entries(
        status: int) -> None:
    run = _phone("log", "{ similar: laptop.similar ?? [], warned }",
                 {"status": status, "answer": None}, LAPTOP_RUN)

    assert run == {"similar": [], "warned": [run["warned"][0]]}


PHONE_OUTCOME = {"decision": {"problem": False, "confidence": 0.02, "reasons": [], "terms": []},
                 "ms": 410.0}
LAPTOP_SIMILAR = [{"id": "A_2001_01_02#1", "text": "Drilled ahead."}]


@needs_node
def test_the_laptops_activity_is_shown_when_the_activity_model_is_not_on_the_phone() -> None:
    setup = """
const outcome = { ...inputs.outcome, activity: null };
const post = async () => ({ activity: "drilling_trip", similar: inputs.similar });
const classified = m.phoneResult(outcome, await m.fromLaptop({ wellbore: null }, post));
const synced = m.phoneResult(outcome, m.fromSync({
  entry: { activity: "drilling_drill", problem: true }, recorded: true,
  similar: inputs.similar }));
const alone = m.phoneResult(outcome);
const own = m.phoneResult({ ...inputs.outcome, activity: "other" },
  { activity: "drilling_trip", similar: [] });
"""
    run = _phone("log", "{ classified, synced, alone, own }",
                 {"outcome": PHONE_OUTCOME, "similar": LAPTOP_SIMILAR}, setup)

    assert (run["classified"]["activity"], run["classified"]["similar"]) == (
        "drilling_trip", LAPTOP_SIMILAR)
    assert (run["synced"]["activity"], run["synced"]["similar"]) == (
        "drilling_drill", LAPTOP_SIMILAR)
    assert (run["alone"]["activity"], run["alone"]["similar"]) == ("Activity from the laptop", [])
    assert run["own"]["activity"] == "other"
    assert run["synced"]["problem"] is False
    assert run["own"]["problem_confidence"] == 0.02
    assert run["own"]["where"] == "on this phone"


# Each phase is one page start over the same storage. A warm-up "dies" by never finishing: in the
# download (before onLoading), or with the model in memory (after onLoading).
ACTIVITY_MARK_RUN = """
const store = new Map();
const storage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, v); }, removeItem: (k) => { store.delete(k); } };
console.warn = () => {};
const never = new Promise(() => {});
const warms = {
  diesDownloading: async () => never,
  diesInMemory: async (model, onProgress, run, onLoading) => { onLoading(); return never; },
  loads: async (model, onProgress, run, onLoading) => { onLoading(); return { name: "activity" }; },
  fails: async (model, onProgress, run, onLoading) => { onLoading(); throw new Error("no wasm"); },
};
const starts = [];
for (const phase of inputs) {
  const mark = m.activityMark(storage);
  if (phase.toggledOff) mark.clear();
  let warmed = false;
  const warm = async (...args) => { warmed = true; return warms[phase.warm](...args); };
  const pending = m.warmActivity({ url: "/models/activity.gguf" }, () => {}, { mark, warm });
  const done = phase.warm.startsWith("dies") ? null : await pending;
  starts.push({ warmed, model: done?.model ?? null, missing: done?.missing ?? null,
    mark: store.get("fieldmind.ondevice.activity") ?? null });
}
"""


def _activity_starts(phases: list[dict[str, Any]]) -> Any:
    return _phone("phonemode", "starts", phases, ACTIVITY_MARK_RUN)


@needs_node
def test_a_start_cut_off_while_the_activity_model_downloads_does_not_skip_it_later() -> None:
    starts = _activity_starts([{"warm": "diesDownloading"}, {"warm": "loads"}])

    assert starts[0]["mark"] is None
    assert starts[1] == {"warmed": True, "model": {"name": "activity"}, "missing": "",
                         "mark": None}


@needs_node
def test_a_start_cut_off_with_the_activity_model_in_memory_skips_it_until_turned_off_and_on(
        ) -> None:
    starts = _activity_starts([{"warm": "diesInMemory"}, {"warm": "loads"}, {"warm": "loads"},
                               {"warm": "loads", "toggledOff": True}])

    assert starts[0]["mark"] == "loading"
    assert [start["warmed"] for start in starts] == [True, False, False, True]
    assert starts[1]["model"] is None
    assert starts[2]["model"] is None
    assert starts[1]["missing"] == starts[2]["missing"]
    assert "memory" in starts[1]["missing"]
    assert starts[3] == {"warmed": True, "model": {"name": "activity"}, "missing": "",
                         "mark": None}


@needs_node
def test_an_activity_model_that_fails_to_load_is_tried_again_next_start() -> None:
    starts = _activity_starts([{"warm": "fails"}, {"warm": "loads"}])

    assert starts[0]["model"] is None
    assert "no wasm" in starts[0]["missing"]
    assert starts[0]["mark"] is None
    assert starts[1]["model"] == {"name": "activity"}


@needs_node
def test_a_skip_written_by_a_second_tab_is_cleared_when_the_first_tab_finishes_loading() -> None:
    setup = """
const store = new Map();
const storage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, v); }, removeItem: (k) => { store.delete(k); } };
let release;
const gate = new Promise((resolve) => { release = resolve; });
const first = m.warmActivity({}, () => {}, { mark: m.activityMark(storage),
  warm: async (model, onProgress, run, onLoading) => { onLoading(); await gate; return {}; } });
await Promise.resolve();
const second = await m.warmActivity({}, () => {}, { mark: m.activityMark(storage),
  warm: async () => ({}) });
const during = store.get("fieldmind.ondevice.activity");
release();
await first;
"""
    run = _phone("phonemode", "{ secondModel: second.model, during, "
                 "after: store.get('fieldmind.ondevice.activity') ?? null }", None, setup)

    assert run == {"secondModel": None, "during": "skip", "after": None}


@needs_node
def test_the_problems_only_message_says_how_to_try_the_activity_model_again() -> None:
    text = _phone("phonemode", "m.readyText({ readyMs: 1200 }, null, 'it did not load')", None)

    assert 'Turn "Run models on this phone" off and on to try the activity model again.' in text


# A wllama stand-in that records the order of its calls, to see where the download ends.
RECORDING_WLLAMA = """
import { register } from "node:module";
globalThis.calls = [];
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  if (specifier === "/vendor/wllama/index.js") {
    return { url: "data:text/javascript," + encodeURIComponent(
      "export class Wllama { constructor() { this.modelManager = { getModelOrDownload: "
      + "async (source) => { globalThis.calls.push('download ' + source.url); "
      + "return 'model'; } }; }"
      + " setCompat() {} async loadModel(model) { globalThis.calls.push('load ' + model); }"
      + " async exit() {} }"), shortCircuit: true };
  }
  return next(specifier, context);
}`));
"""


@needs_node
def test_the_model_is_marked_as_loading_only_after_its_download_has_finished() -> None:
    url = (WEB / "js" / "ondevice.js").as_uri()
    script = (f"{RECORDING_WLLAMA}const m = await import({json.dumps(url)});"
              "await m.loadModel('http://phone/models/activity.gguf', "
              "{ onDownloaded: () => globalThis.calls.push('downloaded') });"
              "process.stdout.write(JSON.stringify(globalThis.calls));")

    assert json.loads(_node(script)) == [
        "download http://phone/models/activity.gguf", "downloaded", "load model"]
