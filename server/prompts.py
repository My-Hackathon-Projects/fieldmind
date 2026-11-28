"""What the model servers are asked: the classifier prompts and labels, and the answer prompt.

The classifier prompts are read from the distil job descriptions the models were trained with,
because the models only answer as evaluated when they see the same system prompt.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol

from pipeline.data.labels import OK, PROBLEM
from server.settings import ROOT

ACTIVITY = "activity"
DISTIL_DIR = ROOT / "distil"
JOB_FILE = "job_description.json"
LABELS_FILE = "labels.json"
GLOSSARY_FILE = ROOT / "server" / "glossary.json"
PROBLEM_LABELS = (PROBLEM, OK)
NO_ENTRIES = "none"
FOLLOWING_MARK = "then:"
FOLLOWING_INDENT = "    "

ANSWER_PROMPT = (
    "You answer a drilling engineer's question about entries from offshore daily drilling "
    "reports (Equinor Volve field, North Sea). Each numbered entry gives its date, wellbore, "
    "hours, activity, whether the crew logged a problem and of which type, and its text. Lines "
    f"starting with \"{FOLLOWING_MARK}\" under an entry are what the same report logged next. "
    "Use only these entries. If no entry describes what the question asks about, answer only "
    "\"The entries do not cover this.\" Otherwise pick the three entries that best answer the "
    "question and, in entry order, write for each \"On <date> on <wellbore>, <what happened> "
    "[n].\" and, only if it has then: lines, \"Next, <what they say was done> [n].\" where n is "
    "the entry's number. Write at most six sentences, each ending with its [n], in your own "
    "words and under 20 words, with no heading, list or introduction. Copy dates and numbers "
    "exactly as written; never add up, convert or estimate them. Say a problem was fixed, freed "
    "or restored only when a then: line shows full returns or says so; a then: line still "
    "marked as a problem means it went on. If the question asks what fixed a problem and no "
    "line shows it stopped, end with \"No entry shows that the problem stopped.\" When you "
    "explain an abbreviation, use its definition from the glossary in the message."
)


class EntryFields(Protocol):
    """The fields of a stored entry the answer model sees."""

    @property
    def wellbore(self) -> str: ...
    @property
    def date(self) -> str: ...
    @property
    def hours(self) -> float: ...
    @property
    def text(self) -> str: ...
    @property
    def activity(self) -> str: ...
    @property
    def problem(self) -> bool: ...
    @property
    def problem_type(self) -> str: ...


@dataclass(frozen=True)
class Source:
    """A retrieved entry and the entries its report logged right after it."""

    entry: EntryFields
    following: tuple[EntryFields, ...] = ()


@dataclass(frozen=True)
class GlossaryTerm:
    term: str
    aliases: tuple[str, ...]
    definition: str


@dataclass(frozen=True)
class Prompts:
    activity_system: str
    problem_system: str
    activity_labels: tuple[str, ...]
    problem_labels: tuple[str, ...]
    glossary: tuple[GlossaryTerm, ...]


def task_description(task: str, distil_dir: Path) -> str:
    path = distil_dir / task / JOB_FILE
    job = json.loads(path.read_text())
    if not isinstance(job.get("task_description"), str):
        raise ValueError(f"{path} has no task_description")
    return str(job["task_description"])


def read_glossary(path: Path) -> tuple[GlossaryTerm, ...]:
    return tuple(GlossaryTerm(item["term"], tuple(item["aliases"]), item["definition"])
                 for item in json.loads(path.read_text()))


def load_prompts(data_dir: Path, distil_dir: Path = DISTIL_DIR,
                 glossary_file: Path = GLOSSARY_FILE) -> Prompts:
    labels = json.loads((data_dir / LABELS_FILE).read_text())["labels"]
    return Prompts(activity_system=task_description(ACTIVITY, distil_dir),
                   problem_system=task_description(PROBLEM, distil_dir),
                   activity_labels=tuple(labels), problem_labels=PROBLEM_LABELS,
                   glossary=read_glossary(glossary_file))


def _pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.IGNORECASE)


def mentioned(glossary: Sequence[GlossaryTerm], text: str) -> list[GlossaryTerm]:
    """Glossary terms whose name or an alias appears in the text as a whole word."""
    return [term for term in glossary
            if any(_pattern(name).search(text) for name in (term.term, *term.aliases))]


def written_date(iso_date: str) -> str:
    """A YYYY-MM-DD date as the answer should say it, for example 25 December 1992."""
    day = date.fromisoformat(iso_date)
    return f"{day.day} {day:%B} {day.year}"


def _flag(entry: EntryFields) -> str:
    if not entry.problem:
        return f"no {PROBLEM}"
    if entry.problem_type:
        return f"{PROBLEM} ({entry.problem_type})"
    return PROBLEM


def _describe(entry: EntryFields) -> str:
    return (f"{written_date(entry.date)}, {entry.wellbore}, {entry.hours:g} h, {entry.activity}, "
            f"{_flag(entry)}: {entry.text}")


def _following(entry: EntryFields) -> str:
    """A later entry of the same report, so of the same date and wellbore as its source."""
    return f"{FOLLOWING_INDENT}{FOLLOWING_MARK} {entry.hours:g} h, {_flag(entry)}: {entry.text}"


def _source_lines(n: int, source: Source) -> list[str]:
    return [f"[{n}] {_describe(source.entry)}", *(_following(e) for e in source.following)]


def _glossary_line(term: GlossaryTerm) -> str:
    also = f" (also {', '.join(term.aliases)})" if term.aliases else ""
    return f"- {term.term}{also}: {term.definition}"


def answer_input(question: str, sources: Sequence[Source],
                 glossary: Sequence[GlossaryTerm]) -> str:
    """The user message for the answer model: numbered entries and what followed each, the terms
    they use, the question."""
    lines = [line for n, source in enumerate(sources, start=1)
             for line in _source_lines(n, source)] or [NO_ENTRIES]
    sections = ["Entries:\n" + "\n".join(lines)]
    texts = [e.text for source in sources for e in (source.entry, *source.following)]
    used = mentioned(glossary, "\n".join([question, *texts]))
    if used:
        sections.append("Glossary:\n" + "\n".join(_glossary_line(t) for t in used))
    sections.append(f"Question: {question}")
    return "\n\n".join(sections)
