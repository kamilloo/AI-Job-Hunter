#!/usr/bin/env bash
set -euo pipefail

fixtures=$(mktemp -d)
export CANDIDATE_PROFILE_FILE="$fixtures/profile.yaml"
export JOB_HUNTER_MAX_BATCH_SIZE=100
project="eligibility-smoke-$$"
compose=(docker compose -f compose.example.yaml -p "$project")

cleanup() {
    docker rm -f "$project-missing" "$project-invalid" >/dev/null 2>&1 || true
    "${compose[@]}" down
    rm -rf "$fixtures"
}
trap cleanup EXIT

printf 'core_skills: [php, postgresql]\n' > "$CANDIDATE_PROFILE_FILE"
printf 'core_skills: [\n' > "$fixtures/invalid.yaml"
chmod 644 "$CANDIDATE_PROFILE_FILE" "$fixtures/invalid.yaml"

"${compose[@]}" build
if ! "${compose[@]}" up --no-build --wait --wait-timeout 60; then
    "${compose[@]}" logs
    exit 1
fi

container=$("${compose[@]}" ps -q eligibility-api)
image=$(docker inspect --format '{{.Image}}' "$container")
test "$(docker inspect --format '{{(index .Mounts 0).RW}}' "$container")" = false
published_ports=$(docker port "$container")
test -z "$published_ports"

docker run --rm -i --network "${project}_default" "$image" python - <<'PY'
import json
from urllib.request import urlopen

with urlopen("http://eligibility-api:8000/v1/health", timeout=5) as response:
    assert response.status == 200
    assert json.load(response) == {"status": "ok"}
print("Health endpoint returned HTTP 200 from a separate container on the Compose network")
PY

"${compose[@]}" exec -T eligibility-api python - <<'PY'
import json
import os
from urllib.request import Request, urlopen

assert os.getuid() != 0
assert all(key not in os.environ for key in ("OPENAI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY"))

base_url = "http://127.0.0.1:8000"
with urlopen(f"{base_url}/v1/health", timeout=5) as response:
    assert response.status == 200
    assert json.load(response) == {"status": "ok"}
print("Health endpoint returned HTTP 200")

job = {
    "provider": "greenhouse",
    "board": "example",
    "external_id": "123",
    "title": "Senior Backend Engineer",
    "company": "Example",
    "location": "Remote - Poland",
    "description": "Work with PHP and PostgreSQL.",
    "url": "https://example.com/jobs/123",
    "remote": True,
    "verified_live": True,
}
request = Request(
    f"{base_url}/v1/evaluate/batch",
    data=json.dumps({"jobs": [job, {**job, "external_id": "124", "location": "France only"}]}).encode(),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urlopen(request, timeout=5) as response:
    assert response.status == 200
    eligible, rejected = json.load(response)["assessments"]
assert eligible["eligibility"] == "eligible"
assert eligible["eligibility_factors"] == {"location": "eligible", "remote": "eligible"}
assert rejected["eligibility"] == "rejected"
assert rejected["eligibility_factors"]["location"] == "rejected"
assert rejected["primary_rejection_reason_code"] == "location_excludes_poland"
assert "primary_rejection_reason_code" not in eligible
for assessment in (eligible, rejected):
    assert assessment["ai_backend"] is None
    assert assessment["ai_analyzed"] is False
print("Batch endpoint returned HTTP 200 with eligible and rejected assessments")
PY

assert_startup_fails() {
    local profile_case=$1 output status=0
    shift
    output=$(timeout 30s docker run --rm --name "$project-$profile_case" "$@" "$image" 2>&1) || status=$?
    printf '%s\n' "$output"
    test "$status" -eq 3
    [[ "$output" == *"JOB_HUNTER_PROFILE_PATH must point to a readable YAML profile."* ]]
    printf 'Startup failed with the %s profile\n' "$profile_case"
}

assert_startup_fails missing
assert_startup_fails invalid \
    --mount "type=bind,source=$fixtures/invalid.yaml,target=/config/profile.yaml,readonly"
