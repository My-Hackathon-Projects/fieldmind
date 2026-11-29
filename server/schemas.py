"""Request and response bodies of the HTTP API, with the input limits from settings."""

from dataclasses import asdict
from typing import Annotated, Any, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from server.flags import Reason
from server.settings import settings
from server.shift_brief import Kind, Section
from server.store import Entry

MAX_EARLIER_ENTRIES = 2
# The phone names an entry with 16 random bytes in lower-case hex before it is ever sent.
CLIENT_ID_PATTERN = r"^[0-9a-f]{32}$"

EntryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                             max_length=settings.max_entry_chars)]
EarlierText = Annotated[str, StringConstraints(max_length=settings.max_entry_chars)]
QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                max_length=settings.max_question_chars)]
SpokenText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                              max_length=settings.max_tts_chars)]


class ClassifyRequest(BaseModel):
    text: EntryText
    earlier: list[EarlierText] = Field(default_factory=list, max_length=MAX_EARLIER_ENTRIES)
    wellbore: str | None = None


class FieldEntryRequest(BaseModel):
    id: Annotated[str, StringConstraints(pattern=CLIENT_ID_PATTERN)]
    wellbore: str
    text: EntryText
    earlier: list[EarlierText] = Field(default_factory=list, max_length=MAX_EARLIER_ENTRIES)
    logged_at: AwareDatetime


class AskRequest(BaseModel):
    question: QuestionText
    wellbore: str | None = None


class SpeakRequest(BaseModel):
    text: SpokenText


class EntryOut(BaseModel):
    id: str
    wellbore: str
    date: str
    hours: float
    text: str
    activity: str
    problem: bool
    problem_type: str

    @classmethod
    def of(cls, entry: Entry) -> Self:
        return cls(**asdict(entry))


class SourceOut(EntryOut):
    n: int


class ClassifyResponse(BaseModel):
    activity: str
    problem: bool
    problem_confidence: float
    problem_reasons: list[str]
    safety_terms: list[str]
    ms: float
    similar: list[EntryOut]


class FieldEntryResponse(BaseModel):
    entry: EntryOut
    recorded: bool
    similar: list[EntryOut]


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceOut]
    ms: float


class TranscriptResponse(BaseModel):
    text: str
    ms: float


class WellboresResponse(BaseModel):
    wellbores: list[str]


class StatsRow(BaseModel):
    wellbore: str
    label: str
    hours: float
    entries: int


class StatsResponse(BaseModel):
    rows: list[StatsRow]


class HiddenEntryOut(EntryOut):
    reason: Reason
    confidence: float
    terms: list[str]
    following: list[EntryOut]


class HiddenGroupOut(BaseModel):
    wellbore: str
    date: str
    entries: list[HiddenEntryOut]


class HiddenResponse(BaseModel):
    ready: bool
    message: str
    wellbores: list[str]
    total_entries: int
    total_groups: int
    offset: int
    next_offset: int | None
    groups: list[HiddenGroupOut]


class BriefEntryOut(SourceOut):
    reason: Reason | None


class BriefSentenceOut(BaseModel):
    section: Section
    kind: Kind
    text: str
    cites: list[int]


class ActivityHoursOut(BaseModel):
    activity: str
    hours: float
    cites: list[int]


class BriefResponse(BaseModel):
    wellbore: str
    hours: float
    flags_ready: bool
    message: str
    entries: list[BriefEntryOut]
    flagged: list[int]
    hidden: list[int]
    activity_mix: list[ActivityHoursOut]
    sentences: list[BriefSentenceOut]
    spoken: str


class HealthResponse(BaseModel):
    ok: bool
    servers: dict[str, bool]
    voice: str


class OnDeviceModel(BaseModel):
    url: str
    system: str
    labels: list[str]


class OnDeviceAlert(BaseModel):
    threshold: float
    safety_terms: dict[str, Any]


class OnDeviceResponse(BaseModel):
    problem: OnDeviceModel
    activity: OnDeviceModel
    alert: OnDeviceAlert


class IncidentsRequest(BaseModel):
    text: EntryText


class IncidentOut(BaseModel):
    report: str
    date: str
    wellbore: str
    md_m: float | None
    happened: list[SourceOut]
    resolved: list[SourceOut]


class IncidentsResponse(BaseModel):
    incidents: list[IncidentOut]
    summary: str
    ms: float
