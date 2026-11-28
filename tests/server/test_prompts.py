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
    written_date,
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


def test_answer_prompt_fixes_the_format_and_when_a_fix_may_be_named() -> None:
    assert '"The entries do not cover this."' in ANSWER_PROMPT
    assert '"On <date> on <wellbore>, <what happened> [n]."' in ANSWER_PROMPT
    assert '"Next, <what they say was done> [n]."' in ANSWER_PROMPT
    assert "at most six sentences, each ending with its [n]" in ANSWER_PROMPT
    assert "Copy dates and numbers exactly as written" in ANSWER_PROMPT
    assert "only when a then: line shows full returns or says so" in ANSWER_PROMPT
    assert '"No entry shows that the problem stopped."' in ANSWER_PROMPT
    assert '"then:"' in ANSWER_PROMPT
    assert "glossary" in ANSWER_PROMPT


@pytest.mark.parametrize(("iso", "written"), [("1992-12-25", "25 December 1992"),
                                               ("2013-04-03", "3 April 2013")])
def test_dates_are_written_out_for_the_model_to_copy(iso: str, written: str) -> None:
    assert written_date(iso) == written


def test_answer_input_numbers_entries_and_defines_the_terms_used() -> None:
    text = answer_input("Why so slow?", [Source(entry("POOH to shoe")),
                                         Source(entry("Stuck at 2010 m", True))], GLOSSARY)
    assert text == (
        "Entries:\n"
        "[1] 3 April 2013, NO 15/9-F-11, 2.5 h, drilling_trip, no problem: POOH to shoe\n"
        "[2] 3 April 2013, NO 15/9-F-11, 2.5 h, drilling_trip, problem: Stuck at 2010 m\n"
        "\n"
        "Glossary:\n"
        "- POOH (also POH): pull out of hole\n"
        "- stuck pipe (also stuck): the string cannot be moved\n"
        "\n"
        "Question: Why so slow?")


def test_answer_input_gives_what_followed_without_repeating_the_date_and_wellbore() -> None:
    lost = Source(entry("No returns at 3035 m", True, "circulation loss"),
                  (entry("Pumped LCM pill, regained circulation"),
                   entry("Losses again", True, "circulation loss")))
    text = answer_input("What fixed it?", [lost, Source(entry("Drilled ahead"))], GLOSSARY)
    assert text == (
        "Entries:\n"
        "[1] 3 April 2013, NO 15/9-F-11, 2.5 h, drilling_trip, problem (circulation loss): "
        "No returns at 3035 m\n"
        "    then: 2.5 h, no problem: Pumped LCM pill, regained circulation\n"
        "    then: 2.5 h, problem (circulation loss): Losses again\n"
        "[2] 3 April 2013, NO 15/9-F-11, 2.5 h, drilling_trip, no problem: Drilled ahead\n"
        "\n"
        "Question: What fixed it?")


def test_answer_input_without_entries_or_terms() -> None:
    assert answer_input("Any losses?", [], GLOSSARY) == "Entries:\nnone\n\nQuestion: Any losses?"
