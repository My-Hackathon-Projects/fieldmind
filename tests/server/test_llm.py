import asyncio
import json
import math
import socket
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from pipeline.data.context import model_input
from pipeline.inference.chat import grammar
from server.llm import (
    ANSWER_TEMPERATURE,
    LlmClient,
    ModelError,
    ModelUnavailableError,
    tidy_answer,
)
from server.prompts import ANSWER_PROMPT, NOT_COVERED, GlossaryTerm, Prompts, Source
from server.settings import Settings, load_settings
from server.store import Entry

PROMPTS = Prompts(activity_system="activity prompt", problem_system="problem prompt",
                  activity_labels=("drilling_trip", "other"), problem_labels=("problem", "ok"),
                  glossary=(GlossaryTerm("POOH", ("POH",), "pull out of hole"),))
LLM_KEY = "test-model-server-key-0123456789abcdef"
SETTINGS = load_settings({"FM_LLM_KEY": LLM_KEY, "FM_ACTIVITY_PORT": "9101",
                          "FM_PROBLEM_PORT": "9102", "FM_ANSWER_PORT": "9103"})
Handler = Callable[[httpx.Request], httpx.Response]


def reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def scored(content: str, p_problem: float) -> httpx.Response:
    top = [{"token": "problem", "logprob": math.log(p_problem)},
           {"token": "ok", "logprob": math.log(1 - p_problem)}]
    return httpx.Response(200, json={"choices": [{
        "message": {"content": content}, "logprobs": {"content": [{"top_logprobs": top}]}}]})


def recording(content: str, seen: list[httpx.Request]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply(content)
    return handler


def call(handler: Handler, method: str, *args: Any, settings: Settings = SETTINGS) -> Any:
    async def go() -> Any:
        async with LlmClient(settings, PROMPTS, httpx.MockTransport(handler)) as client:
            return await getattr(client, method)(*args)
    return asyncio.run(go())


def body(request: httpx.Request) -> dict[str, Any]:
    parsed: dict[str, Any] = json.loads(request.content)
    return parsed


def test_problem_request_uses_the_grammar_prompt_and_model_input() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return scored("ok", 0.3)

    result = call(handler, "problem_probability", "Stuck at 2010 m", ["RIH"])
    assert result == pytest.approx(0.3)
    request = seen[0]
    assert str(request.url) == "http://127.0.0.1:9102/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {LLM_KEY}"
    sent = body(request)
    assert sent["grammar"] == grammar(["problem", "ok"])
    assert sent["logprobs"] is True
    assert sent["chat_template_kwargs"] == {"enable_thinking": False}
    assert sent["temperature"] == 0
    assert sent["messages"] == [
        {"role": "system", "content": "problem prompt"},
        {"role": "user", "content": model_input("Stuck at 2010 m", ["RIH"])}]


def test_activity_request_goes_to_the_activity_server_with_its_labels() -> None:
    seen: list[httpx.Request] = []
    result = call(recording("drilling_trip", seen), "classify_activity", "POOH to shoe", [])
    assert result == "drilling_trip"
    assert seen[0].url.port == 9101
    sent = body(seen[0])
    assert sent["grammar"] == grammar(["drilling_trip", "other"])
    assert sent["messages"][0]["content"] == "activity prompt"
    assert sent["messages"][1]["content"] == model_input("POOH to shoe", [])


def test_answer_request_has_no_grammar_and_numbered_entries() -> None:
    seen: list[httpx.Request] = []
    entries = [Source(Entry("d#1", "NO 15/9-F-11", "2013-04-03", 2.0, "POOH to shoe", "other",
                            problem=False, problem_type=""))]
    result = call(recording(" Pulled out [1]. ", seen), "answer", "Why POOH?", entries)
    assert result == "Pulled out [1]."
    assert seen[0].url.port == 9103
    sent = body(seen[0])
    assert "grammar" not in sent
    assert sent["temperature"] == ANSWER_TEMPERATURE
    assert sent["messages"][0] == {"role": "system", "content": ANSWER_PROMPT}
    user = sent["messages"][1]["content"]
    assert "[1] 3 April 2013, NO 15/9-F-11" in user
    assert "- POOH (also POH): pull out of hole" in user


def test_grouped_citations_are_split_into_one_bracket_each() -> None:
    sources = [Source(Entry(f"d#{n}", "NO 15/9-F-11", "2013-04-03", 1.0, "Leak", "other",
                            problem=True, problem_type="equipment failure"))
               for n in range(1, 4)]
    result = call(lambda request: reply("Leaks [1, 2,3] and wear [2]."), "answer", "q", sources)
    assert result == "Leaks [1][2][3] and wear [2]."


NOT_STOPPED_TEXT = "No entry shows that the problem stopped."
QUESTION = "When did we lose returns?"
STILL_STUCK = True
FREED = False


def stuck_source(n: int, *later_problem: bool) -> Source:
    entry = Entry(f"d#{n}", "NO 15/9-F-4", "2008-02-19", 1.0, "Pipe stuck", "other",
                  problem=True, problem_type="stuck equipment")
    later = tuple(Entry(f"d#{n}{i}", "NO 15/9-F-4", "2008-02-19", 1.0, "Worked pipe", "other",
                        problem=problem, problem_type="stuck equipment" if problem else "")
                  for i, problem in enumerate(later_problem))
    return Source(entry, later)


@pytest.mark.parametrize(("question", "sources", "raw", "answer"), [
    ("Why did the pipe get stuck?", [stuck_source(1, STILL_STUCK)],
     "Pipe stuck [1]. No entry shows that the problem stopped [1].", "Pipe stuck [1]."),
    ("How was the pipe freed?", [stuck_source(1, STILL_STUCK, FREED)],
     "Pipe stuck [1]. No entry shows that the problem stopped [1].", "Pipe stuck [1]."),
    ("What fixed it?", [stuck_source(1, STILL_STUCK), stuck_source(2, FREED)],
     "Pipe stuck [1]. Pipe stuck [2]. No entry shows that the problem stopped.",
     "Pipe stuck [1]. Pipe stuck [2]."),
    ("What fixed it?", [stuck_source(1, FREED)],
     "Pipe stuck [1]. No entry shows that the problem stopped in the last case. [1]",
     "Pipe stuck [1]."),
    ("Why did the pipe get stuck?", [stuck_source(1)],
     "No entry shows that the problem stopped. [1]", NOT_COVERED),
])
def test_the_not_stopped_sentence_is_dropped_unless_asked_and_shown(
        question: str, sources: list[Source], raw: str, answer: str) -> None:
    assert call(lambda request: reply(raw), "answer", question, sources) == answer


@pytest.mark.parametrize("question", ["How was the pipe freed?", "What fixed it?",
                                      "What was the fault and was it fixed?"])
def test_the_not_stopped_sentence_stays_when_asked_and_the_problem_went_on(question: str) -> None:
    raw = f"Pipe stuck [1]. Pipe stuck [2]. {NOT_STOPPED_TEXT[:-1]} [2]."
    sources = [stuck_source(1, FREED), stuck_source(2, STILL_STUCK, STILL_STUCK)]
    assert call(lambda request: reply(raw), "answer", question, sources) == raw


def test_a_label_outside_the_list_raises() -> None:
    with pytest.raises(ModelError, match="activity model server returned 'maybe'"):
        call(lambda request: reply("maybe"), "classify_activity", "RIH", [])


def test_a_problem_reply_without_probabilities_raises() -> None:
    with pytest.raises(ModelError, match="problem model server sent no label probabilities"):
        call(lambda request: reply("ok"), "problem_probability", "RIH", [])


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
def test_connection_errors_and_timeouts_are_unavailable(error: httpx.TransportError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(ModelUnavailableError,
                       match="activity model server is not reachable") as info:
        call(handler, "classify_activity", "RIH", [])
    assert info.value.server == "activity"


def test_a_loading_server_is_unavailable() -> None:
    with pytest.raises(ModelUnavailableError, match="answer model server"):
        call(lambda request: httpx.Response(503), "answer", "q", [])


def test_a_server_error_raises_with_its_status_and_body() -> None:
    with pytest.raises(ModelError, match="problem model server returned HTTP 500: boom") as info:
        call(lambda request: httpx.Response(500, text="boom"), "problem_probability", "RIH", [])
    assert not isinstance(info.value, ModelUnavailableError)


def test_an_unreadable_reply_raises() -> None:
    with pytest.raises(ModelError, match="activity model server sent an unreadable reply"):
        call(lambda request: httpx.Response(200, text="not json"), "classify_activity", "RIH", [])


def test_a_reply_without_a_message_raises() -> None:
    with pytest.raises(ModelError, match="answer model server sent an unreadable reply"):
        call(lambda request: httpx.Response(200, json={"choices": []}), "answer", "q", [])


def test_requests_use_the_timeouts_from_settings() -> None:
    timeouts: list[float | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return scored("ok", 0.1) if request.url.port == 9102 else reply("answer")

    call(handler, "problem_probability", "RIH", [])
    call(handler, "answer", "q", [])
    assert timeouts == [SETTINGS.model_timeout_s, SETTINGS.answer_timeout_s]



def test_health_reports_each_server() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/health"
        if request.url.port == 9101:
            return httpx.Response(200, json={"status": "ok"})
        if request.url.port == 9102:
            return httpx.Response(503)
        raise httpx.ConnectError("refused")

    assert call(handler, "health") == {"activity": True, "problem": False, "answer": False}


def test_a_closed_port_fails_fast_with_unavailable() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = load_settings({"FM_LLM_KEY": LLM_KEY, "FM_PROBLEM_PORT": str(port)})

    async def go() -> None:
        async with LlmClient(settings, PROMPTS) as client:
            await client.problem_probability("RIH", [])

    with pytest.raises(ModelUnavailableError, match="problem model server is not reachable"):
        asyncio.run(go())


@pytest.mark.parametrize(("raw", "sources", "clean"), [
    ("Lost returns [1][2]. Pumped LCM [n].", 2, "Lost returns [1][2]. Pumped LCM."),
    ("Lost returns [3].", 2, "Lost returns."),
    ("Lost returns [1, 2].", 2, "Lost returns [1][2]."),
])
def test_only_citations_of_returned_sources_are_kept(raw: str, sources: int, clean: str) -> None:
    assert tidy_answer(raw, [stuck_source(n) for n in range(sources)], QUESTION) == clean


@pytest.mark.parametrize(("raw", "clean"), [
    ("Lost returns [1]. Next, made", "Lost returns [1]."),
    ("Lost returns [1]. Next, pumped LCM [1].", "Lost returns [1]. Next, pumped LCM [1]."),
    ("The entries do not cover this.", "The entries do not cover this."),
])
def test_an_answer_cut_off_mid_sentence_ends_at_its_last_full_sentence(raw: str,
                                                                        clean: str) -> None:
    assert tidy_answer(raw, [stuck_source(1)], QUESTION) == clean


def test_the_decline_sentence_is_dropped_when_the_answer_says_something() -> None:
    raw = f"On 25 December 1992, returns were partial [1]. {NOT_COVERED}"
    assert tidy_answer(raw, [stuck_source(1)], QUESTION) == (
        "On 25 December 1992, returns were partial [1].")


def test_a_decline_on_its_own_is_kept() -> None:
    assert tidy_answer(NOT_COVERED, [], QUESTION) == NOT_COVERED
