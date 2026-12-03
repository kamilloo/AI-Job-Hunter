import json
from pathlib import Path

import pytest

from job_hunter.evaluate import evaluate, evaluate_with_attribution, evaluate_with_factors
from job_hunter.models import Job


PROFILE = {"core_skills": ["php", "postgresql"], "skipped_companies": ["Skipped Inc"]}
JOB = {
    "provider": "greenhouse",
    "board": "example",
    "external_id": "123",
    "title": "Senior Backend Engineer",
    "company": "Example",
    "location": "Poland",
    "description": "Work with PHP, PostgreSQL and AI.",
    "url": "https://example.com/jobs/123",
    "remote": True,
    "verified_live": True,
}

ROLE = ("role_outside_target", {"title": "Accountant"})
COMPANY = ("excluded_company", {"company": "Skipped Inc"})
SPECIALTY = ("excluded_specialty_or_frontend_role", {"title": "Backend Engineer, Frontend"})
EXPLICIT_LOCATION = (
    "explicit_location_restriction_or_hybrid_posting",
    {"location": "Poland, US only"},
)
HYBRID = ("explicit_location_restriction_or_hybrid_posting", {"location": "Hybrid, Poland"})
LOCATION = (
    "location_excludes_poland",
    {"description": "Work with PHP, PostgreSQL and AI. France only."},
)
OFFICE = (
    "mandatory_office_or_nonremote",
    {"description": "Work with PHP, PostgreSQL and AI. Attend the office 3 days per week."},
)
NONREMOTE = ("mandatory_office_or_nonremote", {"remote": False})

CASES = {
    "role": ROLE,
    "company": COMPANY,
    "specialty": SPECIALTY,
    "explicit_location": EXPLICIT_LOCATION,
    "hybrid": HYBRID,
    "location": LOCATION,
    "office": OFFICE,
    "nonremote": NONREMOTE,
    "role_before_company": (ROLE[0], {**ROLE[1], **COMPANY[1]}),
    "company_before_specialty": (COMPANY[0], {**COMPANY[1], **SPECIALTY[1]}),
    "specialty_before_explicit_location": (SPECIALTY[0], {**SPECIALTY[1], **EXPLICIT_LOCATION[1]}),
    "explicit_location_before_location": (EXPLICIT_LOCATION[0], {**EXPLICIT_LOCATION[1], **LOCATION[1]}),
    "location_before_nonremote": (LOCATION[0], {**LOCATION[1], **NONREMOTE[1]}),
    "all_rules": (
        ROLE[0],
        {
            **COMPANY[1],
            **EXPLICIT_LOCATION[1],
            "title": "Senior Frontend Designer",
            "description": f"{OFFICE[1]['description']} France only.",
        },
    ),
    "eligible": (None, {}),
    "unverified": (None, {"verified_live": False}),
    "ambiguous_location": (None, {"location": "Unknown"}),
    "ambiguous_remote": (None, {"remote": None}),
    "remote_metadata_conflict": (None, {"remote": False, "location": "Remote - Poland"}),
}

# Captured by running evaluate_with_factors from c037a4b48331a61faf90430397460c97dacc0841
# with the synthetic inputs above.
BASELINE = Path(__file__).parent / "fixtures" / "deterministic_eligibility_baseline.json"


@pytest.mark.parametrize("case", CASES)
def test_authoritative_code_and_baseline_parity(case):
    expected_code, overrides = CASES[case]
    job = Job.model_validate({**JOB, **overrides})
    match, factors, code = evaluate_with_attribution(job, PROFILE)

    assert code == expected_code
    assert (code is not None) == (match.eligibility == "rejected")
    assert evaluate(job, PROFILE) == match
    assert evaluate_with_factors(job, PROFILE) == (match, factors)
    assert {
        "match": match.model_dump(mode="json"),
        "factors": factors.model_dump(mode="json"),
    } == json.loads(BASELINE.read_text(encoding="utf-8"))[case]
