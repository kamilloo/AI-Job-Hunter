import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import yaml
from fastapi import FastAPI, HTTPException, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SerializerFunctionWrapHandler,
    StrictBool,
    ValidationError,
    model_serializer,
)
from pydantic.json_schema import SkipJsonSchema

from job_hunter.evaluate import evaluate_with_attribution
from job_hunter.model.CandidateExperience import CandidateProfile
from job_hunter.models import DeterministicEligibilityFactors, Job, Match, RejectionReasonCode


logger = logging.getLogger(__name__)


class EvaluationProfile(CandidateProfile):
    skipped_companies: list[str] = Field(default_factory=list)
    culture_flags: list[str] = Field(default_factory=list)


class NormalizedJob(Job):
    model_config = ConfigDict(extra="forbid")

    remote: StrictBool | None = None
    verified_live: StrictBool = False


class JobSyncJob(BaseModel):
    """Normalized JobSync JobDetails with optional verification metadata."""

    model_config = ConfigDict(extra="forbid")

    title: str
    company: str
    location: str
    description: str
    url: HttpUrl
    postedDate: str | None = None
    salary: str | None = None
    employmentType: str | None = None
    isRemote: StrictBool | None = None
    workplaceType: str | None = None
    verifiedLive: StrictBool = Field(
        default=False, description="Whether the caller verified the official application listing."
    )

    def to_job(self) -> Job:
        return Job(
            provider="jobsync",
            board="default",
            external_id=str(self.url),
            title=self.title,
            company=self.company,
            location=self.location,
            description=self.description,
            url=self.url,
            updated_at=self.postedDate,
            salary_text=self.salary,
            remote=self.isRemote,
            verified_live=self.verifiedLive,
        )


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: list[NormalizedJob | JobSyncJob] = Field(min_length=1)


class Assessment(Match):
    eligibility_factors: DeterministicEligibilityFactors = Field(
        description="Location and remote classifier results. Other rules can affect overall eligibility."
    )

    primary_rejection_reason_code: RejectionReasonCode | SkipJsonSchema[None] = Field(
        default_factory=lambda: None,
        description="First triggered hard-rejection rule. Present only for rejected assessments.",
    )

    @model_serializer(mode="wrap")
    def serialize_assessment(self, handler: SerializerFunctionWrapHandler):
        data = handler(self)
        if self.primary_rejection_reason_code is None:
            data.pop("primary_rejection_reason_code", None)
        return data


class BatchResponse(BaseModel):
    assessments: list[Assessment]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ErrorDetail(BaseModel):
    code: Literal["batch_limit_exceeded", "evaluation_failed"]
    message: str
    job_index: int | None = None


class ErrorResponse(BaseModel):
    detail: ErrorDetail


def api_error(status_code: int, detail: ErrorDetail) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail.model_dump(exclude_none=True))


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        max_batch_size = int(os.getenv("JOB_HUNTER_MAX_BATCH_SIZE", "100"))
        if max_batch_size < 1:
            raise ValueError
    except ValueError:
        raise RuntimeError("JOB_HUNTER_MAX_BATCH_SIZE must be a positive integer.") from None

    profile_path = Path(os.getenv("JOB_HUNTER_PROFILE_PATH", "config/profile.yaml"))
    try:
        profile = EvaluationProfile.model_validate(
            yaml.safe_load(profile_path.read_text(encoding="utf-8"))
        )
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(map(str, error["loc"])) or "profile"
            for error in exc.errors(include_input=False)
        )
        raise RuntimeError(f"Invalid candidate profile fields: {fields}.") from None
    except (OSError, ValueError, yaml.YAMLError):
        raise RuntimeError(
            "JOB_HUNTER_PROFILE_PATH must point to a readable YAML profile."
        ) from None

    app.state.profile = profile.model_dump()
    app.state.max_batch_size = max_batch_size
    yield


app = FastAPI(title="AI Job Hunter Eligibility API", version="1.0.0", lifespan=lifespan)


@app.get("/v1/health")
def health() -> HealthResponse:
    """Check whether the candidate profile and batch limit loaded successfully."""
    return HealthResponse()


@app.post(
    "/v1/evaluate/batch",
    responses={
        413: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def evaluate_batch(batch: BatchRequest, request: Request) -> BatchResponse:
    """Return one deterministic assessment per job, in input order."""
    max_batch_size = request.app.state.max_batch_size
    if len(batch.jobs) > max_batch_size:
        raise api_error(
            413,
            ErrorDetail(
                code="batch_limit_exceeded",
                message=f"Batch exceeds the limit of {max_batch_size} jobs.",
            ),
        )

    assessments = []
    for index, item in enumerate(batch.jobs):
        try:
            job = item.to_job() if isinstance(item, JobSyncJob) else item
            match, factors, primary_code = evaluate_with_attribution(job, request.app.state.profile)
            assessments.append(
                Assessment(
                    **match.model_dump(),
                    eligibility_factors=factors,
                    primary_rejection_reason_code=primary_code,
                )
            )
        except Exception as exc:
            logger.exception("Evaluation failed at batch index %d", index)
            raise api_error(
                500,
                ErrorDetail(
                    code="evaluation_failed",
                    message="Could not evaluate job.",
                    job_index=index,
                ),
            ) from exc
    return BatchResponse(assessments=assessments)
