"""POST /api/incidents: what fixed it last time, for an entry flagged as a problem."""

import time
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, status
from starlette.concurrency import run_in_threadpool

from server.api import ServicesDep
from server.auth import require_token
from server.incident_summary import Cited, CitedIncident, cite, summary
from server.schemas import IncidentOut, IncidentsRequest, IncidentsResponse, SourceOut
from server.timing import elapsed_ms

INCIDENTS = 3
NOT_LOADED = "past incidents are not loaded on this server"


def _sources(cited: tuple[Cited, ...]) -> list[SourceOut]:
    return [SourceOut(n=c.n, **asdict(c.entry)) for c in cited]


def _incident(cited: CitedIncident) -> IncidentOut:
    incident = cited.incident
    return IncidentOut(report=incident.report, date=incident.date, wellbore=incident.wellbore,
                       md_m=incident.md_m, happened=_sources(cited.happened),
                       resolved=_sources(cited.resolved))


def incident_router(token: str) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_token(token))])

    @router.post("/incidents")
    async def incidents(body: IncidentsRequest, services: ServicesDep) -> IncidentsResponse:
        start = time.perf_counter()
        index = services.incidents
        if index is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_LOADED)
        found = await run_in_threadpool(index.search, body.text, INCIDENTS)
        cited = cite(found)
        return IncidentsResponse(incidents=[_incident(c) for c in cited], summary=summary(cited),
                                 ms=elapsed_ms(start))

    return router
