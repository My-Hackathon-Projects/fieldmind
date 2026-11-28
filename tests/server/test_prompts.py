import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from server.prompts import (
    ANSWER_PROMPT,
    DISTIL_DIR,
    GlossaryTerm,
    Source,
    answer_input,
    load_prompts,
    mentioned,
)

GLOSSARY = (
    GlossaryTerm("POOH", ("POH",), "pull out of hole"),
    GlossaryTerm("ROP", (), "rate of penetration"),
    GlossaryTerm("stuck pipe", ("stuck",), "the string cannot be moved"),
)


@dataclass(frozen=True)
class Entry:
    id: str
    wellbore: str
    date: str
    hours: float
    text: str
    activity: str
    problem: bool
    problem_type: str


def entry(text: str, problem: bool = False, problem_type: str = "") -> Entry:
    return Entry("doc#1", "NO 15/9-F-11", "2013-04-03", 2.5, text, "drilling_trip", problem,
                 problem_type)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    labels = {"labels": ["drilling_drill", "drilling_trip", "other"], "code_to_label": {}}
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    return tmp_path


def task_description(task: str) -> str:
    job = json.loads((DISTIL_DIR / task / "job_description.json").read_text())
    return str(job["task_description"])


def test_classifier_prompts_are_the_trained_task_descriptions(data_dir: Path) -> None:
    prompts = load_prompts(data_dir)
    assert prompts.activity_system == task_description("activity")
    assert prompts.problem_system == task_description("problem")
    assert prompts.activity_system.endswith("Answer with the label only.")


def test_label_lists(data_dir: Path) -> None:
    prompts = load_prompts(data_dir)
    assert prompts.activity_labels == ("drilling_drill", "drilling_trip", "other")
    assert prompts.problem_labels == ("problem", "ok")


def test_the_glossary_is_read_with_aliases(data_dir: Path) -> None:
    terms = {term.term: term for term in load_prompts(data_dir).glossary}
    assert terms["POOH"].aliases == ("POH",)
    assert terms["POOH"].definition.startswith("pull out of hole")


def test_terms_match_whole_words_and_aliases_in_any_case() -> None:
    assert mentioned(GLOSSARY, "why did we poh at 2000 m") == [GLOSSARY[0]]
    assert mentioned(GLOSSARY, "ROPE and ROPs") == []
    assert mentioned(GLOSSARY, "Got STUCK, low ROP") == [GLOSSARY[1], GLOSSARY[2]]


def test_answer_prompt_asks_for_short_answers_cited_only_where_the_entries_say_so() -> None:
    assert "2 to 4 sentences" in ANSWER_PROMPT
    assert "[1]" in ANSWER_PROMPT
    assert "only the numbered entries" in ANSWER_PROMPT
    assert "State only what the entries say" in ANSWER_PROMPT
    assert "only the entries that support that sentence" in ANSWER_PROMPT
    assert "If no entry describes the event the question asks about" in ANSWER_PROMPT
    assert '"then:"' in ANSWER_PROMPT
    assert "glossary" in ANSWER_PROMPT


def test_answer_input_numbers_entries_and_defines_the_terms_used() -> None:
    text = answer_input("Why so slow?", [Source(entry("POOH to shoe")),
                                         Source(entry("Stuck at 2010 m", True))], GLOSSARY)
    assert text == (
        "Entries:\n"
        "[1] NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, no problem: POOH to shoe\n"
        "[2] NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, problem: Stuck at 2010 m\n"
        "\n"
        "Glossary:\n"
        "- POOH (also POH): pull out of hole\n"
        "- stuck pipe (also stuck): the string cannot be moved\n"
        "\n"
        "Question: Why so slow?")


def test_answer_input_shows_the_problem_type_and_what_followed_under_the_source() -> None:
    lost = Source(entry("No returns at 3035 m", True, "circulation loss"),
                  (entry("Pumped LCM pill, regained circulation"), entry("POH to 2927 m")))
    text = answer_input("What fixed it?", [lost, Source(entry("Drilled ahead"))], GLOSSARY)
    assert text == (
        "Entries:\n"
        "[1] NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, problem (circulation loss): "
        "No returns at 3035 m\n"
        "    then: NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, no problem: "
        "Pumped LCM pill, regained circulation\n"
        "    then: NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, no problem: POH to 2927 m\n"
        "[2] NO 15/9-F-11, 2013-04-03, 2.5 h, drilling_trip, no problem: Drilled ahead\n"
        "\n"
        "Glossary:\n"
        "- POOH (also POH): pull out of hole\n"
        "\n"
        "Question: What fixed it?")


def test_answer_input_without_entries_or_terms() -> None:
    assert answer_input("Any losses?", [], GLOSSARY) == "Entries:\nnone\n\nQuestion: Any losses?"
