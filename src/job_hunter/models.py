from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field, HttpUrl

class Eligibility(str, Enum):
    eligible = "eligible"
    review = "review"
    rejected = "rejected"

class RejectionReasonCode(str, Enum):
    role_outside_target = "role_outside_target"
    excluded_company = "excluded_company"
    excluded_specialty_or_frontend_role = "excluded_specialty_or_frontend_role"
    explicit_location_restriction_or_hybrid_posting = "explicit_location_restriction_or_hybrid_posting"
    location_excludes_poland = "location_excludes_poland"
    mandatory_office_or_nonremote = "mandatory_office_or_nonremote"


class JobAnalysis(BaseModel):
    reasons: list[str]
    concerns: list[str]

    ai_transition_score: int = Field(ge=0, le=100)

    location_eligibility: Eligibility
    location_evidence: str

    recommendation: str


class Job(BaseModel):
    provider: str
    board: str
    external_id: str
    company: str
    title: str
    location: str = "Unknown"
    description: str = ""
    url: HttpUrl
    apply_url: HttpUrl | None = None
    remote: bool | None = None
    salary_text: str | None = None
    updated_at: str | None = None
    verified_live: bool = False
    verified_at: str | None = None
    @property
    def key(self) -> str:
        return f"{self.provider}:{self.board}:{self.external_id}"

class Match(BaseModel):
    key: str
    eligibility: Eligibility
    score: int = Field(ge=0, le=100)
    ai_transition_score: int = Field(ge=0, le=100)
    reasons: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    ai_analyzed: bool = False
    ai_backend: Literal['gemini', 'agent'] | None = None

class JobHunter(BaseModel):
    job: Job
    eligibility: Eligibility
    match: Match

class EligibilityFactors(BaseModel):
    location: Eligibility = Eligibility.review
    remote: Eligibility = Eligibility.review
    technical: Eligibility = Eligibility.review
    compensation: Eligibility = Eligibility.review
    ats: Eligibility = Eligibility.review


class DeterministicEligibilityFactors(BaseModel):
    location: Eligibility
    remote: Eligibility


