from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator


def now() -> datetime:
    return datetime.now(timezone.utc)


class Timed(BaseModel):
    created: datetime = Field(default_factory=now)
    updated: datetime = Field(default_factory=now)


class DocumentMeta(BaseModel):
    hash: str
    url: str | None = None
    title: str | None = None
    fetched_at: datetime = Field(default_factory=now)
    fetch_method: Literal["url", "edgar", "register"]
    media_type: str = "application/octet-stream"
    byte_len: int
    text_path: str | None = None
    derived_from: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    retired: bool = False


SourceType = Literal["interview", "survey", "filing", "transcript", "press", "forum", "dataset", "internal_doc", "other"]
EvidenceType = Literal["behavioral", "archival", "testimony", "stated_preference", "anecdote"]
ClaimStatus = Literal["assumed", "indicated", "contested", "supported", "stale"]


class Source(Timed):
    id: str
    name: str
    type: SourceType
    reliability: Literal["A", "B", "C", "D", "E", "F", "S"] = "F"
    internal: bool = False
    docs: list[str] = Field(default_factory=list)
    notes: str | None = None


class Evidence(Timed):
    id: str
    text: str
    source: str
    doc: str | None = None
    locator: str | None = None
    type: EvidenceType
    credibility: int = Field(ge=1, le=6)
    observed_at: date | None = None
    tags: list[str] = Field(default_factory=list)
    retired: bool = False


class Claim(Timed):
    id: str
    text: str
    about: Literal["market", "customers", "competitors", "us", "environment"]
    supports: list[str] = Field(default_factory=list)
    contradicts: list[str] = Field(default_factory=list)
    status: ClaimStatus = "assumed"
    status_override: ClaimStatus | None = None
    override_note: str | None = None
    half_life_days: int | None = None
    tags: list[str] = Field(default_factory=list)
    retired: bool = False

    @model_validator(mode="after")
    def override_has_note(self):
        if self.status_override and not self.override_note:
            raise ValueError("status override requires --override-note")
        return self


class Watch(Timed):
    id: str
    claim: str
    query: str
    source_types: list[str] = Field(default_factory=list)
    active: bool = True
    last_run: datetime | None = None


class Decision(Timed):
    id: str
    text: str
    decided_at: date = Field(default_factory=date.today)
    claims: list[str] = Field(default_factory=list)
    kernel_consistent: bool | None = None
    notes: str | None = None


class StrategicOption(Timed):
    id: str
    name: str
    description: str
    quadrant: Literal["market_penetration", "product_development", "market_development", "diversification"]
    supporting_claims: list[str] = Field(default_factory=list)
    challenging_claims: list[str] = Field(default_factory=list)
    assumption_claims: list[str] = Field(default_factory=list)
    predictions: list[str] = Field(default_factory=list)
    status: Literal["active", "retired"] = "active"


class Recommendation(Timed):
    id: str
    option: str
    rationale: str
    override_note: str | None = None
    readiness: dict = Field(default_factory=dict)


class ProposedExtraction(BaseModel):
    text: str
    locator: str | None = None
    type: EvidenceType
    credibility: int = Field(ge=1, le=6)
    source: str | None = None
    claim_links: list[dict] = Field(default_factory=list)


class TriageItem(BaseModel):
    doc: str
    status: Literal["pending", "extracted", "dismissed"] = "pending"
    routed_claims: list[str] = Field(default_factory=list)
    proposed: list[ProposedExtraction] = Field(default_factory=list)
    dismissed_reason: str | None = None
    created: datetime = Field(default_factory=now)


class SurveyTarget(BaseModel):
    claim: str
    rationale: str = ""


class SurveyQuestion(BaseModel):
    qid: str
    text: str
    qtype: Literal["mc", "scale", "open", "conjoint_stub"]
    options: list[str] = Field(default_factory=list)
    tests: list[dict] = Field(default_factory=list)


class Survey(Timed):
    id: str
    name: str
    audience: Literal["customers", "executives", "experts", "other"]
    targets: list[SurveyTarget]
    questions: list[SurveyQuestion] = Field(default_factory=list)
    status: Literal["draft", "pretested", "fielded", "ingested"] = "draft"
    fielded_at: datetime | None = None
    source: str | None = None
