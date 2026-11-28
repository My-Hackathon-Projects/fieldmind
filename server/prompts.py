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

ANSWER_PROMPT = (
    "You answer a drilling engineer's question about entries from offshore daily drilling "
    "reports (Equinor Volve field, North Sea). Use only the numbered entries in the message and "
    "add no facts from anywhere else. Answer in 2 to 4 sentences. Cite every entry you use by its "
    "number in square brackets, for example [1] or [2][3]. If the entries do not cover the "
    "question, say so plainly instead of guessing. When you explain an abbreviation, use its "
    "definition from the glossary in the message."
)


class Source(Protocol):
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


def _entry_line(n: int, entry: Source) -> str:
    flag = PROBLEM if entry.problem else f"no {PROBLEM}"
    return (f"[{n}] {entry.wellbore}, {entry.date}, {entry.hours:g} h, {entry.activity}, {flag}: "
            f"{entry.text}")


def _glossary_line(term: GlossaryTerm) -> str:
    also = f" (also {', '.join(term.aliases)})" if term.aliases else ""
    return f"- {term.term}{also}: {term.definition}"


def answer_input(question: str, entries: Sequence[Source],
                 glossary: Sequence[GlossaryTerm]) -> str:
    """The user message for the answer model: numbered entries, the terms they use, the question."""
    lines = [_entry_line(n, e) for n, e in enumerate(entries, start=1)] or [NO_ENTRIES]
    sections = ["Entries:\n" + "\n".join(lines)]
    used = mentioned(glossary, "\n".join([question, *(e.text for e in entries)]))
    if used:
        sections.append("Glossary:\n" + "\n".join(_glossary_line(t) for t in used))
    sections.append(f"Question: {question}")
    return "\n\n".join(sections)
