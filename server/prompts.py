"""What the model servers are asked: the classifier prompts and labels, and the answer prompt.

The classifier prompts are read from the distil job descriptions the models were trained with,
because the models only answer as evaluated when they see the same system prompt.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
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
    "reports (Equinor Volve field, North Sea). Each numbered entry gives its wellbore, date, "
    "hours, activity, whether the crew logged a problem and of which type, and its text. Lines "
    f"starting with \"{FOLLOWING_MARK}\" under an entry are what the same report logged next; "
    "cite them by the number of the entry they sit under. Use only the numbered entries in the "
    "message and add no facts from anywhere else. State only what the entries say. Say that "
    "something fixed a problem only when an entry's text says the problem stopped. Answer in 2 "
    "to 4 sentences. After each sentence, cite by number in square brackets, for example [1] or "
    "[2][3], only the entries that support that sentence. If no entry describes the event the "
    "question asks about, say so plainly instead of guessing, and do not present routine work as "
    "that event. When you explain an abbreviation, use its definition from the glossary in the "
    "message."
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


def _describe(entry: EntryFields) -> str:
    if not entry.problem:
        flag = f"no {PROBLEM}"
    elif entry.problem_type:
        flag = f"{PROBLEM} ({entry.problem_type})"
    else:
        flag = PROBLEM
    return (f"{entry.wellbore}, {entry.date}, {entry.hours:g} h, {entry.activity}, {flag}: "
            f"{entry.text}")


def _source_lines(n: int, source: Source) -> list[str]:
    return [f"[{n}] {_describe(source.entry)}",
            *(f"{FOLLOWING_INDENT}{FOLLOWING_MARK} {_describe(e)}" for e in source.following)]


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
