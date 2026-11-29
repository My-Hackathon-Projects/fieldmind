"""GET /api/brief: the shift brief of one wellbore, from the store and FieldMind's flags.

Stored entries are not classified again: the flags `make flags` wrote say which entries logged as
ok FieldMind flags, and a field entry carries the label it was stored with.
"""

import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from server.api import EntryStore, ServicesDep, known_wellbore
from server.auth import require_token
from server.hidden import FlagsUnavailableError, HiddenFlags, reasons_in
from server.safety import ProblemRules
from server.schemas import ActivityHoursOut, BriefEntryOut, BriefResponse, BriefSentenceOut
from server.shift_brief import Brief, shift_brief, window

log = logging.getLogger(__name__)

FLAGS_LEFT_OUT = "Hidden problems are left out: {why}. Run make flags on the laptop."


def _brief(store: EntryStore, flags: HiddenFlags, rules: ProblemRules, wellbore: str,
           spoken_chars: int) -> tuple[Brief, str]:
    shown = window(store.wellbore_entries(wellbore))
    try:
        hidden = reasons_in(flags.current(rules), shown, rules)
    except FlagsUnavailableError as error:
        log.info("shift brief without FieldMind's flags: %s", error.why,
                 extra={"reason": error.why})
        return shift_brief(wellbore, shown, None, spoken_chars), FLAGS_LEFT_OUT.format(
            why=error.why)
    return shift_brief(wellbore, shown, hidden, spoken_chars), ""


def brief_response(made: Brief, message: str) -> BriefResponse:
    return BriefResponse(
        wellbore=made.wellbore, hours=float(made.hours), flags_ready=made.flags_ready,
        message=message,
        entries=[BriefEntryOut(n=c.n, reason=c.reason, **asdict(c.entry)) for c in made.entries],
        flagged=[c.n for c in made.entries if c.entry.problem or c.reason is not None],
        hidden=[c.n for c in made.entries if c.reason is not None],
        activity_mix=[ActivityHoursOut(activity=item.activity, hours=float(item.hours),
                                       cites=list(item.cites)) for item in made.activity_mix],
        sentences=[BriefSentenceOut(section=s.section, kind=s.kind, text=s.text,
                                    cites=list(s.cites)) for s in made.sentences],
        spoken=made.spoken)


def brief_router(token: str, flags: HiddenFlags) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_token(token))])

    @router.get("/brief")
    async def brief(wellbore: str, services: ServicesDep) -> BriefResponse:
        """The wellbore's last report hours: flagged entries, hidden problems, activity mix."""
        known = known_wellbore(services.store, wellbore)
        made, message = await run_in_threadpool(_brief, services.store, flags, services.rules,
                                                known, services.settings.max_tts_chars)
        return brief_response(made, message)

    return router
