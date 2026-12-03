import pytest
import yaml

from job_hunter.evaluate import evaluate
from job_hunter.models import Job


pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from job_hunter import api


PROFILE = {
    "core_skills": ["php", "postgresql"],
    "skipped_companies": ["Skipped Inc"],
    "culture_flags": ["extreme ownership"],
}

JOB = {
    "provider": "greenhouse",
    "board": "example",
    "external_id": "123",
    "title": "Senior Backend Engineer",
    "company": "Example",
    "location": "Remote - Poland",
    "description": "Work with PHP and PostgreSQL. We value extreme ownership.",
    "url": "https://example.com/jobs/123",
    "remote": True,
    "verified_live": True,
}


@pytest.fixture
def profile_path(tmp_path, monkeypatch):
    path = tmp_path / "candidate.yaml"
    path.write_text(yaml.safe_dump(PROFILE), encoding="utf-8")
    monkeypatch.setenv("JOB_HUNTER_PROFILE_PATH", str(path))
    monkeypatch.delenv("JOB_HUNTER_MAX_BATCH_SIZE", raising=False)
    return path


def test_health_and_openapi(profile_path):
    with TestClient(api.app) as client:
        assert client.get("/v1/health").json() == {"status": "ok"}
        contract = client.get("/openapi.json").json()

    responses = contract["paths"]["/v1/evaluate/batch"]["post"]["responses"]
    assert set(responses) == {"200", "413", "422", "500"}
    schemas = contract["components"]["schemas"]
    assert set(schemas["Eligibility"]["enum"]) == {"eligible", "review", "rejected"}
    assert len(schemas["BatchRequest"]["properties"]["jobs"]["items"]["anyOf"]) == 2
    assessment = schemas["Assessment"]
    field = "primary_rejection_reason_code"
    assert field not in assessment["required"]
    assert assessment["properties"][field]["$ref"] == "#/components/schemas/RejectionReasonCode"
    assert schemas["RejectionReasonCode"]["enum"] == [
        "role_outside_target",
        "excluded_company",
        "excluded_specialty_or_frontend_role",
        "explicit_location_restriction_or_hybrid_posting",
        "location_excludes_poland",
        "mandatory_office_or_nonremote",
    ]


def test_batch_matches_direct_evaluation_without_credentials(profile_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    jobs = [
        JOB,
        {**JOB, "verified_live": False},
        {**JOB, "external_id": "124", "location": "France only"},
        {**JOB, "external_id": "125", "company": "Skipped Inc"},
    ]
    with TestClient(api.app) as client:
        response = client.post("/v1/evaluate/batch", json={"jobs": jobs})

    assert response.status_code == 200
    results = response.json()["assessments"]
    assert [result["eligibility"] for result in results] == [
        "eligible", "review", "rejected", "rejected"
    ]
    assert results[0]["eligibility_factors"] == {"location": "eligible", "remote": "eligible"}
    assert results[2]["eligibility_factors"]["location"] == "rejected"
    assert "Culture caution: extreme ownership" in results[0]["concerns"]
    assert results[2]["primary_rejection_reason_code"] == "location_excludes_poland"
    assert results[3]["primary_rejection_reason_code"] == "excluded_company"
    for result in results[:2]:
        assert "primary_rejection_reason_code" not in result
    for result, job in zip(results, jobs, strict=True):
        assert result["ai_backend"] is None
        assert result["ai_analyzed"] is False
        assert {
            key: value
            for key, value in result.items()
            if key not in {"eligibility_factors", "primary_rejection_reason_code"}
        } == (
            evaluate(Job.model_validate(job), PROFILE).model_dump(mode="json")
        )


def test_accepts_jobsync_job_details(profile_path):
    job = {
        "title": JOB["title"],
        "company": JOB["company"],
        "location": JOB["location"],
        "description": JOB["description"],
        "url": JOB["url"],
        "isRemote": True,
        "workplaceType": "Remote",
        "postedDate": "2026-12-01",
        "salary": "PLN 25000",
        "employmentType": "Full-time",
    }
    with TestClient(api.app) as client:
        response = client.post(
            "/v1/evaluate/batch", json={"jobs": [job, {**job, "verifiedLive": True}]}
        )

    assert response.status_code == 200
    unverified, verified = response.json()["assessments"]
    assert unverified["key"] == verified["key"] == "jobsync:default:https://example.com/jobs/123"
    assert unverified["eligibility"] == "review"
    assert verified["eligibility"] == "eligible"


def test_mixed_formats_preserve_identity_order_and_attribution(profile_path):
    native = {**JOB, "title": "Accountant", "verified_live": False}
    jobsync = {
        key: native[key]
        for key in ("title", "company", "location", "description", "url")
    }
    jobsync["isRemote"] = True
    passing = {**jobsync, "title": JOB["title"], "isRemote": False, "verifiedLive": True}
    with TestClient(api.app) as client:
        response = client.post(
            "/v1/evaluate/batch", json={"jobs": [native, passing, jobsync, native]}
        )

    assert response.status_code == 200
    first, review, third, repeated = response.json()["assessments"]
    assert first["key"] == repeated["key"] == "greenhouse:example:123"
    assert review["key"] == third["key"] == "jobsync:default:https://example.com/jobs/123"
    assert first == repeated
    assert {**first, "key": third["key"]} == third
    assert third["eligibility"] == "rejected"
    assert third["primary_rejection_reason_code"] == "role_outside_target"
    assert review["eligibility"] == review["eligibility_factors"]["remote"] == "review"
    assert "primary_rejection_reason_code" not in review


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"jobs": []},
        {"jobs": [JOB, {"title": "Missing fields"}]},
        {"jobs": [{**JOB, "url": "file:///tmp/job"}]},
        {"jobs": [{**JOB, "remote": "true"}]},
        {"jobs": [{**JOB, "unexpected": True}]},
    ],
)
def test_rejects_invalid_requests(profile_path, body):
    with TestClient(api.app) as client:
        response = client.post("/v1/evaluate/batch", json=body)
    assert response.status_code == 422


def test_batch_limit(profile_path, monkeypatch):
    monkeypatch.setenv("JOB_HUNTER_MAX_BATCH_SIZE", "1")
    with TestClient(api.app) as client:
        assert client.post("/v1/evaluate/batch", json={"jobs": [JOB]}).status_code == 200
        response = client.post("/v1/evaluate/batch", json={"jobs": [JOB, JOB]})
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "batch_limit_exceeded"


@pytest.mark.parametrize(
    ("profile", "error"),
    [
        (None, "JOB_HUNTER_PROFILE_PATH"),
        ("core_skills: [", "JOB_HUNTER_PROFILE_PATH"),
        ("- php", "Invalid candidate profile fields: profile"),
        ("culture_flags: false", "Invalid candidate profile fields: culture_flags"),
    ],
)
def test_invalid_profile_fails_startup(profile_path, profile, error):
    if profile is None:
        profile_path.unlink()
    else:
        profile_path.write_text(profile, encoding="utf-8")
    with pytest.raises(RuntimeError, match=error), TestClient(api.app):
        pytest.fail("Application startup succeeded with an invalid profile")


@pytest.mark.parametrize("limit", ["0", "-1", "", "invalid"])
def test_invalid_batch_limit_fails_startup(profile_path, monkeypatch, limit):
    monkeypatch.setenv("JOB_HUNTER_MAX_BATCH_SIZE", limit)
    with pytest.raises(RuntimeError, match="JOB_HUNTER_MAX_BATCH_SIZE"), TestClient(api.app):
        pytest.fail("Application startup succeeded with an invalid batch limit")


def test_evaluation_failure_is_explicit(profile_path, monkeypatch):
    original = api.evaluate_with_attribution

    def fail_second(job, profile):
        if job.external_id == "124":
            raise RuntimeError("internal detail")
        return original(job, profile)

    monkeypatch.setattr(api, "evaluate_with_attribution", fail_second)
    with TestClient(api.app) as client:
        response = client.post(
            "/v1/evaluate/batch", json={"jobs": [JOB, {**JOB, "external_id": "124"}]}
        )
    assert response.status_code == 500
    assert response.json() == {
        "detail": {
            "code": "evaluation_failed",
            "message": "Could not evaluate job.",
            "job_index": 1,
        }
    }
