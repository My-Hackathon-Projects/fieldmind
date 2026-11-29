"""The app in real browsers against the real stack, with outbound network denied.

Chromium at laptop size runs inside the same sandbox as the stack (tests/e2e/stack.py). WebKit at
phone size cannot run in it, because launchd starts its network process outside the sandbox, so
every request either browser makes to a host other than 127.0.0.1 is aborted, and the test fails
on it. The tests find elements by id and role, never by style. Ports: FM_E2E_PORT +
BROWSER_OFFSET and the next three. Screenshots of failed tests go to FM_E2E_SCREENSHOTS (default:
the pytest temporary folder).

The phone tests share one WebKit page, so the models download once; they run in file order: phone
mode on, classify, laptop away, laptop back.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import pytest

pytest.importorskip("playwright.sync_api", reason="needs Playwright: make install")

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Locator,
    Page,
    Playwright,
    Response,
    Route,
    ViewportSize,
    expect,
    sync_playwright,
)

from server.api import FIELD_DOC_PREFIX, FIELD_ROW
from server.incident_summary import NO_CLOSE_MATCH
from server.prompts import NOT_COVERED
from server.settings import load_settings
from server.store import ID_SEPARATOR, Store
from tests.e2e.stack import (
    HOST,
    STORE,
    Ports,
    Stack,
    base_port,
    running_stack,
    sandboxed,
)

E2E_MARKER = "e2e"
pytestmark = pytest.mark.e2e

BROWSER_OFFSET = 4
DATA_FILES = ("labels.json", "activities.parquet", "flags.parquet")
SCREENSHOTS_ENV = "FM_E2E_SCREENSHOTS"
LAPTOP_VIEWPORT = ViewportSize(width=1440, height=900)
# Nothing a test browser does is heard: Chromium runs with --mute-audio, and in every page the
# device voice only records what it was asked to say and every media element plays muted.
SILENT_PAGE = """
window.spoken = [];
if (window.speechSynthesis) {
  speechSynthesis.speak = (utterance) => {
    window.spoken.push(utterance.text);
    setTimeout(() => utterance.onend?.(new Event("end")), 0);
  };
  speechSynthesis.cancel = () => {};
}
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () {
  this.muted = true;
  return play.call(this);
};
"""
# Below this width the sections sit in a drawer behind the menu button (web/style.css).
NARROW_SCREEN = "matchMedia('(max-width: 899px)').matches"
PHONE_VIEWPORT = ViewportSize(width=393, height=852)
PHONE_SCALE = 3
WEB_SCHEMES = ("http", "https", "ws", "wss")
REQUEST_TIMEOUT_S = 120.0
MS_PER_S = 1000
EXPECT_TIMEOUT_MS = 15_000
CLASSIFY_TIMEOUT_MS = 120_000
ANSWER_TIMEOUT_MS = 240_000
TRANSCRIBE_TIMEOUT_MS = 120_000
PHONE_LOAD_TIMEOUT_MS = 900_000
PHONE_CLASSIFY_TIMEOUT_MS = 300_000
# The phone retries a waiting entry after at most 60 s and checks the laptop every 30 s.
SYNC_TIMEOUT_MS = 180_000
RECORDING_MARGIN_S = 1.5

MODELS_READY = "Models ready"
PHONE_READY = "Ready on this phone (loaded in"
PHONE_SETTLED = re.compile(r"^(Ready on this phone|The models did not load)")
MODEL_ENTRY = "Top drive failure. Troubleshot and repaired top drive."
SAFETY_ENTRY = ("Pulled out of hole, overpull 25 tonnes at 2,840 metres, worked pipe free, "
                "circulated bottoms up.")
ROUTINE_ENTRY = "Drilled 8 1/2 in hole from 2,850 m to 2,910 m."
STUCK_ENTRY = "Pipe stuck at 2,750 m. Worked pipe with 40 tonnes overpull, no success."
OFFLINE_ENTRY = "Stuck pipe at 3,105 m while pulling out of hole, worked pipe free with jars."
CITED_QUESTION = "When did the drawworks shut down on a cooling water alarm?"
UNCOVERED_QUESTION = "What is the weather forecast for the Volve field next week?"
SPOKEN = "Pulled out of hole and circulated bottoms up."
HEARD_WORD = "hole"
INCIDENTS = 3
WAV_MAGIC = b"RIFF"
WAV_TYPE = "audio/wav"
OUTBOX_KEY = "fieldmind.outbox"
TOKEN_KEY = "fieldmind.token"
PAGE_GROUPS = 10
# A training well whose last 12 report hours hold an entry the crew logged as a problem and one
# logged as OK that FieldMind flags (checked in the store before the test was written).
BRIEF_WELLBORE = "NO 15/9-19 S"
AUDIO_PLAYABLE = """(id) => {
  const audio = document.getElementById(id);
  return audio.src.startsWith("blob:") && !audio.error && audio.readyState >= 1
    && audio.duration > 0;
}"""


@dataclass(frozen=True)
class Verdict:
    entry: str
    badge: str
    reason: str


LAPTOP_VERDICTS = {
    "model-flag": Verdict(MODEL_ENTRY, "Problem", "crew-convention model"),
    "safety-term": Verdict(SAFETY_ENTRY, "Problem", "safety term"),
    "routine-ok": Verdict(ROUTINE_ENTRY, "OK", "model P(problem)"),
}


class OutsideRequests:
    """Aborts and records every request from the page to a host other than the stack's."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    @staticmethod
    def leaves_loopback(url: str) -> bool:
        parts = urlsplit(url)
        return parts.scheme in WEB_SCHEMES and parts.hostname != HOST

    def abort(self, route: Route) -> None:
        self.urls.append(route.request.url)
        route.abort("internetdisconnected")

    def guard(self, context: BrowserContext) -> None:
        context.route(self.leaves_loopback, self.abort)


def screenshot_dir(factory: pytest.TempPathFactory) -> Path:
    folder = Path(os.environ.get(SCREENSHOTS_ENV, str(factory.getbasetemp() / "screenshots")))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def keep_screenshot(page: Page, folder: Path, name: str) -> None:
    page.screenshot(path=str(folder / f"{name}.png"), full_page=True)


def api(stack: Stack) -> httpx.Client:
    return httpx.Client(base_url=stack.app.url,
                        headers={"Authorization": f"Bearer {stack.token}"},
                        timeout=REQUEST_TIMEOUT_S)


def api_json(stack: Stack, path: str) -> Any:
    with api(stack) as client:
        response = client.get(path)
    assert response.status_code == httpx.codes.OK, f"{path}: {response.status_code}"
    return response.json()


def spoken_wav(stack: Stack, path: Path) -> float:
    """Writes the app's own speech of SPOKEN to path; returns its length in seconds."""
    with api(stack) as client:
        response = client.post("/api/tts", json={"text": SPOKEN})
    assert response.status_code == httpx.codes.OK, response.text[:200]
    assert response.content.startswith(WAV_MAGIC), response.content[:4]
    path.write_bytes(response.content)
    with wave.open(io.BytesIO(response.content), "rb") as audio:
        return audio.getnframes() / audio.getframerate()


def sandboxed_browser(stack: Stack, executable: str, wrapper: Path) -> Path:
    command = shlex.join(sandboxed(stack.profile, [executable]))
    wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
    wrapper.chmod(0o700)
    return wrapper


def open_paired(page: Page, stack: Stack) -> None:
    page.goto(f"{stack.app.url}/#token={stack.token}")
    expect(page.locator("#health-badge")).to_have_text(MODELS_READY)


def tab(page: Page, name: str) -> Locator:
    """The section's tab; on a phone the menu drawer is opened first, as a person would."""
    toggle = page.locator("#nav-toggle")
    if page.evaluate(NARROW_SCREEN) and toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    section = page.get_by_role("tab", name=name, exact=True)
    expect(section).to_be_visible()
    return section


def classify(page: Page, entry: str) -> None:
    page.locator("#log-text").fill(entry)
    page.locator("#log-classify").click()


def expect_verdict(page: Page, verdict: Verdict, timeout: float) -> None:
    badge = page.locator("#log-problem")
    reason = page.locator("#log-reason")
    expect(page.locator("#log-entry")).to_have_text(verdict.entry, timeout=timeout)
    expect(badge).to_have_text(verdict.badge)
    expect(reason).to_contain_text(verdict.reason)
    badge.scroll_into_view_if_needed()
    expect(badge).to_be_in_viewport()
    expect(reason).to_be_in_viewport()


def expect_links_resolve(page: Page, area: Locator) -> None:
    """Every citation link in area points at an element on the page."""
    links = area.get_by_role("link")
    expect(links.first).to_be_visible()
    for href in links.evaluate_all("links => links.map((link) => link.getAttribute('href'))"):
        assert href.startswith("#"), href
        expect(page.locator(f"[id='{href[1:]}']")).to_have_count(1)


def ask(page: Page, question: str) -> None:
    tab(page, "Ask Travis").click()
    page.locator("#ask-text").fill(question)
    page.locator("#ask-send").click()


@pytest.fixture(scope="module")
def stack(request: pytest.FixtureRequest,
          tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    if request.config.getoption("markexpr") != E2E_MARKER:
        pytest.skip("starts the whole stack and two browsers; run it with make e2e")
    ports = Ports.from_base(base_port() + BROWSER_OFFSET)
    with running_stack(tmp_path_factory.mktemp("browser-stack"), ports, DATA_FILES) as running:
        yield running


@pytest.fixture(scope="module")
def playwright(stack: Stack) -> Iterator[Playwright]:
    expect.set_options(timeout=EXPECT_TIMEOUT_MS)
    with sync_playwright() as driver:
        yield driver


@pytest.fixture(scope="module")
def speech(stack: Stack, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, float]:
    path = tmp_path_factory.mktemp("speech") / "spoken.wav"
    return path, spoken_wav(stack, path)


@pytest.fixture(scope="module")
def chromium(playwright: Playwright, stack: Stack, speech: tuple[Path, float],
             tmp_path_factory: pytest.TempPathFactory) -> Iterator[Browser]:
    wav, _ = speech
    wrapper = sandboxed_browser(stack, playwright.chromium.executable_path,
                                tmp_path_factory.mktemp("chromium") / "chromium.sh")
    browser = playwright.chromium.launch(executable_path=str(wrapper), args=[
        "--mute-audio", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={wav}%noloop"])
    yield browser
    browser.close()


@pytest.fixture
def laptop(chromium: Browser, stack: Stack, test_failed: Callable[[], bool],
           request: pytest.FixtureRequest,
           tmp_path_factory: pytest.TempPathFactory) -> Iterator[Page]:
    context = chromium.new_context(viewport=LAPTOP_VIEWPORT, service_workers="block",
                                   permissions=["microphone"])
    context.add_init_script(SILENT_PAGE)
    outside = OutsideRequests()
    outside.guard(context)
    page = context.new_page()
    yield page
    if test_failed():
        keep_screenshot(page, screenshot_dir(tmp_path_factory), request.node.name)
    context.close()
    assert not outside.urls, f"the page tried to leave 127.0.0.1: {outside.urls}"


@pytest.fixture(scope="module")
def phone_page(playwright: Playwright, stack: Stack,
               tmp_path_factory: pytest.TempPathFactory) -> Iterator[Page]:
    # A private (non-persistent) WebKit context refuses to store a model file in its origin
    # private file system, so the phone gets a profile folder of its own.
    context = playwright.webkit.launch_persistent_context(
        tmp_path_factory.mktemp("phone-profile"), viewport=PHONE_VIEWPORT,
        device_scale_factor=PHONE_SCALE, has_touch=True, is_mobile=True,
        service_workers="block")
    context.add_init_script(SILENT_PAGE)
    outside = OutsideRequests()
    outside.guard(context)
    page = context.new_page()
    open_paired(page, stack)
    # The page hides the phone-only switch when it is opened on the laptop's own address, which
    # the sandboxed phone has to use; a real phone reaches the laptop's Wi-Fi address instead.
    page.evaluate("document.documentElement.classList.remove('on-laptop')")
    yield page
    context.close()
    assert not outside.urls, f"the phone tried to leave 127.0.0.1: {outside.urls}"


@pytest.fixture
def phone(phone_page: Page, test_failed: Callable[[], bool], request: pytest.FixtureRequest,
          tmp_path_factory: pytest.TempPathFactory) -> Iterator[Page]:
    yield phone_page
    if test_failed():
        keep_screenshot(phone_page, screenshot_dir(tmp_path_factory), request.node.name)


def test_unpaired_page_asks_to_pair(laptop: Page, stack: Stack) -> None:
    laptop.goto(stack.app.url)
    expect(laptop.locator("#pairing")).to_be_visible()
    expect(laptop.locator("#pairing")).to_contain_text("Not paired")
    expect(laptop.locator("#log-message")).to_contain_text("Not paired with this laptop")
    expect(laptop.locator("#log-wellbore option")).to_have_count(1)


def test_token_in_url_fragment_pairs_and_leaves_the_address(laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    expect(laptop.locator("#pairing")).to_be_hidden()
    assert stack.token not in laptop.url
    assert laptop.evaluate(f"localStorage.getItem('{TOKEN_KEY}')") == stack.token
    wellbores = api_json(stack, "/api/wellbores")["wellbores"]
    expect(laptop.locator("#log-wellbore option")).to_have_count(len(wellbores) + 1)


def test_pasted_pairing_address_pairs_the_page(laptop: Page, stack: Stack) -> None:
    laptop.goto(stack.app.url)
    laptop.locator("#pair-address").fill(f"{stack.app.url}/#token={stack.token}")
    laptop.get_by_role("button", name="Pair", exact=True).click()
    expect(laptop.locator("#health-badge")).to_have_text(MODELS_READY)
    expect(laptop.locator("#pairing")).to_be_hidden()


@pytest.mark.parametrize("verdict", LAPTOP_VERDICTS.values(), ids=LAPTOP_VERDICTS.keys())
def test_laptop_classifies_entry_with_reason_beside_badge(laptop: Page, stack: Stack,
                                                          verdict: Verdict) -> None:
    open_paired(laptop, stack)
    classify(laptop, verdict.entry)
    expect_verdict(laptop, verdict, CLASSIFY_TIMEOUT_MS)
    expect(laptop.locator("#log-ms")).not_to_contain_text("on this phone")


def speaks_no_close_match(response: Response) -> bool:
    return (urlsplit(response.url).path == "/api/tts"
            and response.request.post_data_json == {"text": NO_CLOSE_MATCH})


def test_what_fixed_it_last_time_claims_no_match_and_folds_the_nearest_reports(
        laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    with laptop.expect_response(speaks_no_close_match, timeout=CLASSIFY_TIMEOUT_MS) as spoken:
        classify(laptop, STUCK_ENTRY)
    assert spoken.value.status == httpx.codes.OK, spoken.value.status
    expect(laptop.locator("#log-problem")).to_have_text("Problem")
    panel = laptop.locator("#log-incidents")
    expect(panel).to_be_visible()
    expect(laptop.locator("#log-incidents-summary")).to_have_text(NO_CLOSE_MATCH)
    nearest = laptop.locator("#log-incidents-nearest")
    expect(nearest).to_be_visible()
    expect(nearest).not_to_have_attribute("open", "")
    folded = laptop.locator("#log-incidents-list > li")
    expect(folded).to_have_count(INCIDENTS)
    expect(folded.first).to_be_hidden()
    nearest.get_by_text("Nearest reports (partial match)").click()
    expect(folded.first).to_be_visible()
    meta = folded.first.locator(".entry-meta").first
    for shown in ("NO 15/9-", "report ", "Partial match"):
        expect(meta).to_contain_text(shown)
    expect(panel).not_to_contain_text("Strong match")


def test_ask_answers_with_citations(laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    ask(laptop, CITED_QUESTION)
    answer = laptop.locator("#ask-answer")
    expect(answer).to_contain_text("[1]", timeout=ANSWER_TIMEOUT_MS)
    expect_links_resolve(laptop, answer)
    expect(laptop.locator("#ask-sources > li").first).to_be_visible()


def test_ask_declines_what_the_entries_do_not_cover(laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    ask(laptop, UNCOVERED_QUESTION)
    expect(laptop.locator("#ask-answer")).to_have_text(NOT_COVERED, timeout=ANSWER_TIMEOUT_MS)


def test_answer_is_spoken_from_a_wav(laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    with laptop.expect_response(lambda response: response.url.endswith("/api/tts"),
                                timeout=ANSWER_TIMEOUT_MS) as spoken:
        ask(laptop, CITED_QUESTION)
    response: Response = spoken.value
    assert response.status == httpx.codes.OK, response.status
    assert response.headers["content-type"].startswith(WAV_TYPE), response.headers
    assert response.body().startswith(WAV_MAGIC)
    expect(laptop.locator("#ask-audio")).to_be_visible()
    laptop.wait_for_function(AUDIO_PLAYABLE, arg="ask-audio")
    expect(laptop.locator("#ask-message")).to_contain_text("Answered in")
    expect(laptop.locator("#ask-message")).not_to_contain_text("failed")


def spoken_by_laptop(response: Response) -> bool:
    return response.url.endswith("/api/tts")


def test_asking_travis_by_voice_shows_and_speaks_the_answer(
        laptop: Page, stack: Stack, speech: tuple[Path, float]) -> None:
    _, seconds = speech
    open_paired(laptop, stack)
    tab(laptop, "Ask Travis").click()
    travis = laptop.locator("#ask-speak")
    with laptop.expect_response(spoken_by_laptop, timeout=ANSWER_TIMEOUT_MS) as hello:
        travis.click()
    assert hello.value.status == httpx.codes.OK, "the hello was not said in the laptop voice"
    expect(travis).to_have_attribute("data-state", "listening", timeout=TRANSCRIBE_TIMEOUT_MS)
    laptop.wait_for_timeout((seconds + RECORDING_MARGIN_S) * MS_PER_S)
    with laptop.expect_response(spoken_by_laptop, timeout=ANSWER_TIMEOUT_MS) as answer:
        travis.click()
    assert answer.value.status == httpx.codes.OK, "the answer was not spoken in the laptop voice"
    question = laptop.locator("#ask-question")
    expect(question).to_contain_text("You asked")
    assert HEARD_WORD in question.inner_text().lower()
    expect(laptop.locator("#ask-answer")).not_to_be_empty()
    expect(laptop.locator("#ask-text")).to_have_value("")
    laptop.wait_for_function(AUDIO_PLAYABLE, arg="ask-audio")


def test_spoken_entry_is_transcribed(laptop: Page, stack: Stack,
                                     speech: tuple[Path, float]) -> None:
    _, seconds = speech
    open_paired(laptop, stack)
    speak = laptop.locator("#log-speak")
    message = laptop.locator("#log-message")
    speak.click()
    expect(message).to_contain_text("Listening")
    laptop.wait_for_timeout((seconds + RECORDING_MARGIN_S) * MS_PER_S)
    speak.click()
    expect(message).to_contain_text("Transcribed in", timeout=TRANSCRIBE_TIMEOUT_MS)
    assert HEARD_WORD in laptop.locator("#log-text").input_value().lower()


def test_dashboard_lists_problem_hours(laptop: Page, stack: Stack) -> None:
    rows = api_json(stack, "/api/stats")["rows"]
    assert rows, "the store has no problem entries"
    open_paired(laptop, stack)
    tab(laptop, "Dashboard").click()
    expect(laptop.locator("#dash-table")).to_be_visible()
    expect(laptop.locator("#dash-body > tr")).to_have_count(len(rows))
    top = max(rows, key=lambda row: row["hours"])
    expect(laptop.locator("#dash-body > tr").first).to_contain_text(top["wellbore"])


def hidden_summary(page: dict[str, Any]) -> str:
    return f"{page['total_entries']} entries on {page['total_groups']} report days."


def test_hidden_problems_lists_flagged_report_days(laptop: Page, stack: Stack) -> None:
    first = api_json(stack, "/api/hidden")
    assert first["ready"], first["message"]
    open_paired(laptop, stack)
    tab(laptop, "Hidden problems").click()
    expect(laptop.locator("#hidden-message")).to_have_text(hidden_summary(first))
    expect(laptop.locator("#hidden-groups > li")).to_have_count(len(first["groups"]))
    more = laptop.locator("#hidden-more")
    if first["next_offset"] is None:
        expect(more).to_be_hidden()
        return
    more.click()
    second = api_json(stack, f"/api/hidden?offset={first['next_offset']}")
    expect(laptop.locator("#hidden-groups > li")).to_have_count(
        len(first["groups"]) + len(second["groups"]))


def test_hidden_problems_filter_by_reason(laptop: Page, stack: Stack) -> None:
    page = api_json(stack, "/api/hidden?reason=term")
    shown = sum(len(group["entries"]) for group in page["groups"])
    assert shown, "no entry is flagged by a safety term only"
    open_paired(laptop, stack)
    tab(laptop, "Hidden problems").click()
    expect(laptop.locator("#hidden-message")).to_contain_text("report days")
    laptop.locator("#hidden-reason").select_option("term")
    groups = laptop.locator("#hidden-groups")
    expect(laptop.locator("#hidden-message")).to_have_text(hidden_summary(page))
    expect(groups.get_by_text("Flagged by a safety term", exact=True)).to_have_count(shown)
    expect(groups.get_by_text("Flagged by the model", exact=True)).to_have_count(0)


def test_hidden_problems_expand_the_next_entries(laptop: Page, stack: Stack) -> None:
    open_paired(laptop, stack)
    tab(laptop, "Hidden problems").click()
    following = laptop.locator("#hidden-groups details").first
    summary = following.get_by_text(re.compile(r"^Next \d+ in this report$"))
    expect(summary).to_be_visible()
    count = int(re.findall(r"\d+", summary.inner_text())[0])
    entries = following.locator("li")
    expect(entries.first).to_be_hidden()
    summary.click()
    expect(following).to_have_attribute("open", "")
    expect(entries).to_have_count(count)
    expect(entries.first).to_be_visible()


def cited(sentence: dict[str, Any]) -> str:
    marks = "".join(f"[{n}]" for n in sentence["cites"])
    return f"{sentence['text']} {marks}" if marks else sentence["text"]


def test_shift_brief_cites_its_entries_and_is_spoken(laptop: Page, stack: Stack) -> None:
    brief = api_json(stack, f"/api/brief?{urlencode({'wellbore': BRIEF_WELLBORE})}")
    assert brief["flags_ready"], brief["message"]
    assert brief["hidden"], "no hidden problem in the window"
    assert set(brief["flagged"]) > set(brief["hidden"]), "no logged problem in the window"
    open_paired(laptop, stack)
    tab(laptop, "Dashboard").click()
    laptop.locator("#brief-wellbore").select_option(BRIEF_WELLBORE)
    with laptop.expect_response(
            lambda response: urlsplit(response.url).path == "/api/tts"
            and response.request.post_data_json == {"text": brief["spoken"]},
            timeout=ANSWER_TIMEOUT_MS) as spoken:
        laptop.get_by_role("button", name="Shift brief", exact=True).click()
    assert spoken.value.status == httpx.codes.OK, spoken.value.status
    assert "[" not in brief["spoken"]
    body = laptop.locator("#brief-body")
    for kind, tag in (("quote", "blockquote"), ("count", "p")):
        said = [cited(s) for s in brief["sentences"] if s["kind"] == kind]
        expect(body.locator(tag)).to_have_text(said)
    expect_links_resolve(laptop, body)
    expect(laptop.locator("#brief-entries > li")).to_have_count(len(brief["entries"]))
    hidden = laptop.locator(f"#brief-source-{brief['hidden'][0]}")
    expect(hidden).to_contain_text("Flagged by")
    laptop.wait_for_function(AUDIO_PLAYABLE, arg="brief-audio")


def test_phone_mode_loads_both_models_on_the_phone(phone: Page) -> None:
    status = phone.locator("#log-ondevice-status")
    phone.get_by_role("switch", name="Run models on this phone").check()
    expect(status).to_have_text(PHONE_SETTLED, timeout=PHONE_LOAD_TIMEOUT_MS)
    expect(status).to_contain_text(PHONE_READY)


def test_phone_classifies_entry_on_the_phone(phone: Page) -> None:
    expect(phone.locator("#log-ondevice-status")).to_contain_text(PHONE_READY)
    classify(phone, SAFETY_ENTRY)
    expect_verdict(phone, LAPTOP_VERDICTS["safety-term"], PHONE_CLASSIFY_TIMEOUT_MS)
    expect(phone.locator("#log-ms")).to_contain_text("on this phone")
    expect(phone.locator("#log-activity")).not_to_have_text("Activity from the laptop")


def test_laptop_away_phone_still_labels_and_queues(phone: Page, stack: Stack) -> None:
    expect(phone.locator("#log-ondevice-status")).to_contain_text(PHONE_READY)
    phone.locator("#log-wellbore").select_option(index=1)
    stack.app.stop()
    classify(phone, OFFLINE_ENTRY)
    expect(phone.locator("#log-entry")).to_have_text(OFFLINE_ENTRY,
                                                     timeout=PHONE_CLASSIFY_TIMEOUT_MS)
    expect(phone.locator("#log-ms")).to_contain_text("on this phone")
    expect(phone.locator("#log-problem")).to_have_text("Problem")
    expect(phone.locator("#log-outbox")).to_have_text("1 entry waiting for the laptop.")
    expect(phone.locator("#log-incidents-message")).to_have_text("Past incidents need the laptop.")
    phone.locator("#log-speak").click()
    expect(phone.locator("#log-message")).to_have_text(
        "Voice comes back when the laptop is reachable.")
    ask(phone, CITED_QUESTION)
    expect(phone.locator("#ask-away")).to_be_visible()
    expect(phone.locator("#ask-away")).to_contain_text(
        "Travis comes back when the laptop is reachable.")
    expect(phone.locator("#ask-message")).to_have_text(
        "I need the laptop to look through the reports. Connect to its Wi-Fi and ask me again.")
    tab(phone, "Hidden problems").click()
    expect(phone.locator("#hidden-away")).to_be_visible()
    tab(phone, "Log").click()


def stored_copies(stack: Stack, text: str) -> list[tuple[str, str]]:
    store = Store(stack.data_dir / STORE, load_settings({}).max_field_entries)
    try:
        return [(entry.id, entry.wellbore) for entry in store.entries() if entry.text == text]
    finally:
        store.close()


def test_laptop_back_entry_syncs_once(phone: Page, stack: Stack) -> None:
    [waiting] = json.loads(phone.evaluate(f"localStorage.getItem('{OUTBOX_KEY}')"))
    sent: list[int] = []
    phone.on("response", lambda response: sent.append(response.status)
             if urlsplit(response.url).path == "/api/entries" else None)
    stack.app.start()
    expect(phone.locator("#log-outbox")).to_be_hidden(timeout=SYNC_TIMEOUT_MS)
    assert json.loads(phone.evaluate(f"localStorage.getItem('{OUTBOX_KEY}')")) == []
    expect(phone.locator("#log-incidents-list > li")).to_have_count(INCIDENTS,
                                                                     timeout=CLASSIFY_TIMEOUT_MS)
    assert sent == [httpx.codes.OK], sent
    stack.app.stop()
    expected_id = f"{FIELD_DOC_PREFIX}{waiting['id']}{ID_SEPARATOR}{FIELD_ROW}"
    assert stored_copies(stack, OFFLINE_ENTRY) == [(expected_id, waiting["wellbore"])]
