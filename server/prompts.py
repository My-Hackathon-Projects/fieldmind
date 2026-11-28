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

from pipeline.data.labels import OK, PROBLEM
from pipeline.paths import inside
from server.settings import ROOT
from server.store import Entry

ACTIVITY = "activity"
DISTIL_DIR = ROOT / "distil"
JOB_FILE = "job_description.json"
LABELS_FILE = "labels.json"
GLOSSARY_FILE = ROOT / "server" / "glossary.json"
PROBLEM_LABELS = (PROBLEM, OK)
NO_ENTRIES = "none"
FOLLOWING_MARK = "then:"
FOLLOWING_INDENT = "    "

NOT_COVERED = "The entries do not cover this."
NOT_STOPPED = "No entry shows that the problem stopped."

ANSWER_PROMPT = (
    "You answer a drilling engineer's question about entries from offshore daily drilling "
    "reports (Equinor Volve field, North Sea). Each numbered entry gives its date, wellbore, "
    "hours, activity, whether the crew logged a problem and of which type, and its text. Lines "
    f"starting with \"{FOLLOWING_MARK}\" under an entry are what the same report logged next. "
    "Use only these entries. If no entry describes what the question asks about, answer only "
    f"\"{NOT_COVERED}\" Otherwise pick the three entries that best answer the "
    "question and, in entry order, write for each \"On <date> on <wellbore>, <what happened> "
    "[n].\" and, only if it has then: lines, \"Next, <what they say was done> [n].\" where n is "
    "the entry's number. Write at most six sentences, each ending with its [n], in your own "
    "words and under 20 words, with no heading, list or introduction. Copy dates and numbers "
    "exactly as written; never add up, convert or estimate them. Say a problem was fixed, freed "
    "or restored only when a then: line shows full returns or says so; a then: line still "
    "marked as a problem means it went on. If the question asks what fixed a problem and no "
    f"line shows it stopped, end with \"{NOT_STOPPED}\" When you "
    "explain an abbreviation, use its definition from the glossary in the message."
)


@dataclass(frozen=True)
class Source:
    entry: Entry
    following: tuple[Entry, ...] = ()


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


def task_description(task: str) -> str:
    path = inside(DISTIL_DIR / task / JOB_FILE, DISTIL_DIR)
    job = json.loads(path.read_text())
    if not isinstance(job.get("task_description"), str):
        raise ValueError(f"{path} has no task_description")
    return str(job["task_description"])


def read_glossary(path: Path) -> tuple[GlossaryTerm, ...]:
    return tuple(GlossaryTerm(item["term"], tuple(item["aliases"]), item["definition"])
                 for item in json.loads(path.read_text()))


def load_prompts(data_dir: Path) -> Prompts:
    labels = json.loads(inside(data_dir / LABELS_FILE, data_dir).read_text())["labels"]
    return Prompts(activity_system=task_description(ACTIVITY),
                   problem_system=task_description(PROBLEM),
                   activity_labels=tuple(labels), problem_labels=PROBLEM_LABELS,
                   glossary=read_glossary(GLOSSARY_FILE))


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


def _flag(entry: Entry) -> str:
    if not entry.problem:
        return f"no {PROBLEM}"
    if entry.problem_type:
        return f"{PROBLEM} ({entry.problem_type})"
    return PROBLEM


def _describe(entry: Entry) -> str:
    return (f"{written_date(entry.date)}, {entry.wellbore}, {entry.hours:g} h, {entry.activity}, "
            f"{_flag(entry)}: {entry.text}")


def _following(entry: Entry) -> str:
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
