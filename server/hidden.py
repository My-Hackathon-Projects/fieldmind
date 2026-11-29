"""Hidden problems: report entries the crew logged as ok that FieldMind's problem decision flags.

The flags come from the file `make flags` writes. They are listed only while the file still
matches the problem model the server runs, the reports file the store is built from, the threshold
and the safety terms, and each listed entry still has the flag's wellbore, date and decision;
otherwise the reply says why and that `make flags` rebuilds them.
"""

import logging
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from pipeline.config import ACTIVITIES_NAME
from pipeline.digest import sha256_file
from server.api import EntryStore, ServicesDep, requested_wellbore
from server.auth import require_token
from server.flags import (
    FLAGS_NAME,
    FlagsFileError,
    FlagsSource,
    Reason,
    flags_source,
    read_flags,
    reason_of,
)
from server.safety import MODEL_REASON, SAFETY_REASON, ProblemRules, decide
from server.schemas import EntryOut, HiddenEntryOut, HiddenGroupOut, HiddenResponse
from server.settings import Settings
from server.store import Entry, split_id

log = logging.getLogger(__name__)

PAGE_GROUPS = 10
MAX_PAGE_GROUPS = 50
FOLLOWING_SHOWN = 3
REBUILD = "Run make flags on the laptop, then open this tab again."
NOT_BUILT = "they have not been built"
OTHER_MODEL = "they were built for another problem model"
OTHER_RULES = "they were built with another threshold or safety term list"
UNREADABLE = "the flags file cannot be read"
OTHER_STORE = "they do not match the stored reports"
NO_MODEL = "the problem model file is missing, so the flags cannot be checked against it"
FLAG_COLUMNS = ("id", "wellbore", "date", "p_problem", "reasons", "terms")


@dataclass(frozen=True)
class Flag:
    id: str
    wellbore: str
    date: str
    reason: Reason
    confidence: float
    terms: tuple[str, ...]


@dataclass(frozen=True)
class Group:
    wellbore: str
    date: str
    flags: tuple[Flag, ...]


class FlagsUnavailableError(RuntimeError):
    def __init__(self, why: str) -> None:
        super().__init__(f"Hidden problems are not ready: {why}. {REBUILD}")
        self.why = why


def _row_flag(row: tuple[Any, ...], threshold: float) -> Flag | None:
    """The flag of one (id, wellbore, date, P(problem), reasons, terms) row, or None when nothing
    flags it; FlagsFileError for a row that cannot be read or whose reasons do not follow from its
    P(problem), the file's threshold and its terms."""
    entry_id, wellbore, day, p_problem, reasons, terms = row
    try:
        split_id(str(entry_id))
        confidence = float(p_problem)
        named = [str(item) for item in reasons]
        found = tuple(str(term) for term in terms)
    except (TypeError, ValueError) as error:
        raise FlagsFileError(f"entry {entry_id!r}: {error}") from error
    if not 0 <= confidence <= 1:
        raise FlagsFileError(f"entry {entry_id!r} has P(problem) {p_problem!r}")
    if ((MODEL_REASON in named) != (confidence >= threshold)
            or (SAFETY_REASON in named) != bool(found)):
        raise FlagsFileError(f"entry {entry_id!r} has reasons {named} with P(problem) "
                             f"{confidence} at threshold {threshold} and terms {list(found)}")
    reason = reason_of(named)
    return None if reason is None else Flag(str(entry_id), str(wellbore), str(day), reason,
                                            confidence, found)


def hidden_flags(frame: pd.DataFrame, threshold: float) -> list[Flag]:
    """The entries the crew logged as ok and FieldMind flags, by wellbore, date and report row.
    FlagsFileError names the first row that cannot be read."""
    found = []
    rows = zip(*(frame[name].tolist() for name in FLAG_COLUMNS), strict=True)
    for row, crew in zip(rows, frame["crew_problem"].tolist(), strict=True):
        flag = _row_flag(row, threshold)
        if flag is not None and not crew:
            found.append(flag)
    return sorted(found, key=lambda flag: (flag.wellbore, flag.date, split_id(flag.id)))


def grouped(flags: Sequence[Flag], wellbore: str | None, reason: Reason | None) -> list[Group]:
    chosen = [flag for flag in flags if (wellbore is None or flag.wellbore == wellbore)
              and (reason is None or flag.reason == reason)]
    return [Group(key[0], key[1], tuple(members))
            for key, members in groupby(chosen, key=lambda flag: (flag.wellbore, flag.date))]


FileKey = tuple[int, int, int, int]


def _identity(path: Path) -> FileKey | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class FileDigest:
    """A file's sha256, computed again only when the file changes; None while it is missing."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._known: tuple[FileKey, str] | None = None

    def current(self) -> str | None:
        key = _identity(self._path)
        if key is None:
            return None
        if self._known is None or self._known[0] != key:
            self._known = (key, sha256_file(self._path))
        return self._known[1]


class HiddenFlags:
    """The flags file and the sha256 of the problem model and the reports, each read again only
    when its file changes."""

    def __init__(self, path: Path, model: Path, reports: Path) -> None:
        self._path = path
        self._model = FileDigest(model)
        self._reports = FileDigest(reports)
        self._lock = threading.Lock()
        self._loaded: tuple[FileKey, FlagsSource, list[Flag]] | None = None

    def current(self, rules: ProblemRules) -> list[Flag]:
        """The hidden flags, or FlagsUnavailableError naming why they cannot be shown."""
        with self._lock:
            model_sha256 = self._model.current()
            reports_sha256 = self._reports.current()
            source, flags = self._current_flags()
        if model_sha256 is None:
            raise FlagsUnavailableError(NO_MODEL)
        if source.model_sha256 != model_sha256:
            raise FlagsUnavailableError(OTHER_MODEL)
        if source.reports_sha256 != reports_sha256:
            raise FlagsUnavailableError(OTHER_STORE)
        if source != flags_source(model_sha256, source.reports_sha256, rules):
            raise FlagsUnavailableError(OTHER_RULES)
        return flags

    def _current_flags(self) -> tuple[FlagsSource, list[Flag]]:
        key = _identity(self._path)
        if key is None:
            raise FlagsUnavailableError(NOT_BUILT)
        if self._loaded is None or self._loaded[0] != key:
            try:
                source, frame = read_flags(self._path)
                flags = hidden_flags(frame, source.threshold)
            except (OSError, ValueError) as error:
                log.warning("flags file %s refused: %s", self._path, error,
                            extra={"flags_file": str(self._path)})
                raise FlagsUnavailableError(UNREADABLE) from error
            self._loaded = (key, source, flags)
        return self._loaded[1], self._loaded[2]


def _agrees(flag: Flag, entry: Entry, rules: ProblemRules) -> bool:
    """Whether the stored entry is still the one the flag was computed for."""
    if entry.problem or (entry.wellbore, entry.date) != (flag.wellbore, flag.date):
        return False
    decision = decide(flag.confidence, entry.text, rules)
    return (reason_of(decision.reasons), tuple(decision.terms)) == (flag.reason, flag.terms)


def reasons_in(flags: Sequence[Flag], entries: Sequence[Entry],
               rules: ProblemRules) -> dict[str, Reason]:
    """FieldMind's reason for each of these stored entries that a hidden flag names, or
    FlagsUnavailableError when a flag no longer matches its entry."""
    by_id = {flag.id: flag for flag in flags}
    found = {}
    for entry in entries:
        flag = by_id.get(entry.id)
        if flag is None:
            continue
        if not _agrees(flag, entry, rules):
            raise FlagsUnavailableError(OTHER_STORE)
        found[entry.id] = flag.reason
    return found


def _entry_out(store: EntryStore, flag: Flag, rules: ProblemRules) -> HiddenEntryOut:
    entry = store.entry(flag.id)
    if entry is None or not _agrees(flag, entry, rules):
        raise FlagsUnavailableError(OTHER_STORE)
    following = store.following(flag.id, FOLLOWING_SHOWN)
    return HiddenEntryOut(**EntryOut.of(entry).model_dump(), reason=flag.reason,
                          confidence=flag.confidence, terms=list(flag.terms),
                          following=[EntryOut.of(after) for after in following])


def _page(store: EntryStore, groups: Sequence[Group],
          rules: ProblemRules) -> list[HiddenGroupOut]:
    return [HiddenGroupOut(wellbore=group.wellbore, date=group.date,
                           entries=[_entry_out(store, flag, rules) for flag in group.flags])
            for group in groups]


def _not_ready(error: FlagsUnavailableError) -> HiddenResponse:
    log.info("hidden problems not ready: %s", error.why, extra={"reason": error.why})
    return HiddenResponse(ready=False, message=str(error), wellbores=[], total_entries=0,
                          total_groups=0, offset=0, next_offset=None, groups=[])


def flags_file(config: Settings) -> HiddenFlags:
    return HiddenFlags(config.data_dir / FLAGS_NAME, config.problem_model,
                       config.data_dir / ACTIVITIES_NAME)


def hidden_router(token: str, flags: HiddenFlags) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_token(token))])

    @router.get("/hidden")
    async def hidden(services: ServicesDep, wellbore: str | None = None,
                     reason: Reason | None = None, offset: Annotated[int, Query(ge=0)] = 0,
                     limit: Annotated[int, Query(ge=1, le=MAX_PAGE_GROUPS)] = PAGE_GROUPS,
                     ) -> HiddenResponse:
        """Entries the crew logged as ok that FieldMind flags, a page of report days at a time."""
        requested_wellbore(services.store, wellbore)
        try:
            every = await run_in_threadpool(flags.current, services.rules)
            groups = grouped(every, wellbore, reason)
            page = groups[offset:offset + limit]
            shown = await run_in_threadpool(_page, services.store, page, services.rules)
        except FlagsUnavailableError as error:
            return _not_ready(error)
        end = offset + len(page)
        return HiddenResponse(
            ready=True, message="", wellbores=sorted({flag.wellbore for flag in every}),
            total_entries=sum(len(group.flags) for group in groups), total_groups=len(groups),
            offset=offset, next_offset=end if end < len(groups) else None, groups=shown)

    return router
