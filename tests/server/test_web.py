import json
import re
import shutil
import subprocess
from dataclasses import asdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pipeline.inference.chat import label_probability
from server.app import app
from server.safety import MODEL_REASON, SAFETY_REASON, decide, load_rules, matched_terms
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


def _node(script: str) -> str:
    assert NODE is not None
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True, text=True, check=True, timeout=NODE_TIMEOUT_S)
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
    forbidden = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\.style\b"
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
    (Path(__file__).parent / "safety_cases.json").read_text())


def _phone(module: str, expression: str, inputs: Any) -> Any:
    url = (WEB / "js" / f"{module}.js").as_uri()
    script = (f"{WLLAMA_STUB}const m = await import({json.dumps(url)});"
              f"const inputs = {json.dumps(inputs)};"
              f"process.stdout.write(JSON.stringify({expression}));")
    return json.loads(_node(script))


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
