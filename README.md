# AI Job Hunter

**Evidence-aware job discovery, eligibility screening, and LLM-assisted technical assessment.**

AI Job Hunter is a Python 3.11+ portfolio project that collects job postings from selected applicant tracking systems (ATS), compares them with a configurable candidate profile, and produces explainable job recommendations. It combines **deterministic eligibility checks** with optional AI analysis, plus an evaluation framework for measuring and investigating mistakes.

The primary use case is finding backend, platform, and AI-transition roles that can be performed remotely from Poland. The profile is configurable; the project is not a general web crawler or an automated job-application service.

## Project goals

- Discover real jobs from official public ATS endpoints rather than inventing openings.
- Normalize job data into validated Pydantic models.
- Respect hard constraints, including location, remote-work eligibility, and application verification.
- Keep eligibility (`eligible`, `review`, `rejected`) separate from relevance and AI-transition scores.
- Use an LLM to assess natural-language technical requirements while explicitly preserving uncertainty and evidence.
- Measure classification behavior using labeled fixtures, offline tests, optional live Gemini experiments, and JSON reports.
- Handle provider failures with bounded retries, partial-discovery recovery, and structured diagnostics.
- Track request and operation latency, Gemini token usage, and conservatively estimated cost; aggregate validated events into JSON operational reports.

**Design principle:** An appealing job or high similarity score must not override a confirmed hard restriction. Missing evidence calls for review, not an unsupported positive recommendation.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
pytest -q
```

Configure your candidate preferences in `config/profile.yaml`, and add actual company board IDs to `config/sources.yaml`. Board identifiers must come from official Greenhouse, Lever, or Ashby careers pages. Each configured board retrieves openings for **that company**, not jobs across the entire internet.

Run the daily discovery CLI:

```bash
job-hunter --output reports/daily.md
```

Open `reports/daily.md` to inspect ranked results and evidence. If no company boards are configured, the command can produce a valid report with zero jobs.

### Deterministic REST API

Install the optional API extra and start the service with Python 3.11 or newer. The service runs the deterministic evaluator locally and requires no AI credentials, ATS discovery, or database.

This single-profile service evaluates every request against the same candidate profile. It is intended for private Docker networking and has no built-in API authentication. Keep the API off public networks.

```bash
python -m pip install -e '.[api]'
JOB_HUNTER_PROFILE_PATH=config/profile.yaml JOB_HUNTER_MAX_BATCH_SIZE=100 \
  uvicorn job_hunter.api:app --lifespan on --host 127.0.0.1 --port 8000
```

| Environment variable | Default | Description |
| --- | --- | --- |
| `JOB_HUNTER_PROFILE_PATH` | `config/profile.yaml` | Path to a candidate YAML profile. Relative paths resolve from the server's working directory. |
| `JOB_HUNTER_MAX_BATCH_SIZE` | `100` | Positive integer limiting jobs per request. |

The API requires ASGI lifespan startup. An unreadable or invalid profile, invalid YAML, or an invalid batch limit prevents the server from starting. Restart the server to apply configuration changes. After successful startup, `GET /v1/health` returns `{"status":"ok"}`.

#### T03 integration contract

`POST /v1/evaluate/batch` accepts a JSON object with a nonempty `jobs` array. The definitive T03 success response is HTTP 200 with a top-level `assessments` array containing one result per input in the same order, including repeated jobs.

```bash
curl -sS http://127.0.0.1:8000/v1/health
curl -sS http://127.0.0.1:8000/v1/evaluate/batch \
  -H 'Content-Type: application/json' \
  --data '{
    "jobs": [
      {
        "title": "Senior Backend Engineer",
        "company": "Example",
        "location": "Remote - Poland",
        "description": "Work with PHP and PostgreSQL.",
        "url": "https://example.com/jobs/123",
        "isRemote": true
      }
    ]
  }'
```

The batch accepts JobSync's normalized `JobDetails` shape, as shown above, and AI Job Hunter's normalized `Job` shape with `provider`, `board`, and `external_id`. JobSync entries are keyed as `jobsync:default:<url>`. Set `verifiedLive` to `true` for a JobSync entry only after the caller has verified the official application listing. Use `verified_live` for normalized `Job` entries. Both fields default to `false` when omitted, so an otherwise eligible posting returns `review`, as in the example. JobSync's `isRemote` supplies the remote flag, and omission leaves remote metadata unknown.

Each assessment has a `key`, `eligibility` (`eligible`, `review`, or `rejected`), `score`, `reasons`, `concerns`, and `eligibility_factors`. The latter currently contains only `location` and `remote`. Other deterministic checks, including listing verification and skipped companies, still contribute to the final `eligibility` value.

Rejected assessments include `primary_rejection_reason_code`. The deterministic evaluator records the first hard-rejection rule that triggers, using the following precedence. Later checks still run and their concerns remain in the response.

| Priority | Code | Hard-rejection rule |
| --- | --- | --- |
| 1 | `role_outside_target` | Title outside the target engineering roles |
| 2 | `excluded_company` | Company matches the skipped-company rule |
| 3 | `excluded_specialty_or_frontend_role` | Excluded specialty or frontend-first title |
| 4 | `explicit_location_restriction_or_hybrid_posting` | Explicit location restriction or hybrid/on-site location |
| 5 | `location_excludes_poland` | Location classifier rejects the posting |
| 6 | `mandatory_office_or_nonremote` | Remote classifier rejects the posting |

Each rejected assessment has one primary category, so JobSync can count each rejected job once in its aggregate statistics. Use `concerns` for the full evaluator feedback. Eligible and review assessments omit the field. The addition is compatible with existing clients that ignore unknown response fields, including the T03 JobSync client. When connecting to older deployments, consumers should also allow rejected assessments to omit the field.

| HTTP status | Meaning |
| --- | --- |
| `422` | Invalid request, including an empty batch |
| `413` | Batch exceeds the configured job limit |
| `500` | Evaluation failed. The error includes a zero-based `job_index` and the batch returns no partial results. |

The running server publishes the [OpenAPI contract](http://127.0.0.1:8000/openapi.json) and [interactive API docs](http://127.0.0.1:8000/docs).

#### Run in Docker

Set `CANDIDATE_PROFILE_FILE` to an absolute path to your existing candidate YAML. The container runs as UID and GID 10001, so the file must be readable by that identity. Compose mounts the file read-only at `/config/profile.yaml`. Set `JOB_HUNTER_MAX_BATCH_SIZE` to override the default of 100.

```bash
export CANDIDATE_PROFILE_FILE=/absolute/path/to/profile.yaml
docker compose -f compose.example.yaml up --build --wait
```

Services on the same Compose network can reach `http://eligibility-api:8000`. The example publishes no host port. Use `docker compose -f compose.example.yaml ps` to see the status reported by the `GET /v1/health` check.

#### Update the Docker dependency lock

The Docker build installs hash-verified wheels from `requirements-api.lock`, then installs the local project with `[api]` offline. Regenerate the lock from the repository root in a disposable Linux Python 3.12 virtual environment when the API dependencies change or you want newer compatible versions.

```bash
python -m pip install 'pip-tools==7.5.2'
CUSTOM_COMPILE_COMMAND='See README.md under Update the Docker dependency lock' \
  pip-compile --extra api --all-build-deps --allow-unsafe --strip-extras \
  --generate-hashes --upgrade --index-url https://pypi.org/simple \
  --pip-args='--only-binary=:all:' --output-file=requirements-api.lock pyproject.toml
bash tests/container/smoke.sh
```

Commit the regenerated lock with any related `pyproject.toml` changes. To refresh the pinned Python base separately, update the digest in the first `FROM` line and rerun the smoke test.

### Optional AI CLI

`job-hunter --ai` adds structured technical-requirements analysis after deterministic screening. Two execution backends are available, both using Gemini as the model provider:

| Backend | CLI | Evaluation runners | Dependencies |
| --- | --- | --- | --- |
| Gemini HTTP (default) | `job-hunter --ai --ai-backend gemini` | Always used | Base installation |
| Agents SDK | `job-hunter --ai --ai-backend agent` | Not used | `pip install -e '.[ai]'` |

The SDK backend uses `Agent` and `Runner` through Gemini's OpenAI-compatible endpoint. Both backends use the same instructions, `TechnicalAssessment` output model, quotation checks, and eligibility combination. The old score-based `JobAnalysis` recommendation is not used by either backend. Reports identify the selected backend for attempted AI analyses. OpenAI API credentials are unnecessary.

Use `--ai --max-ai-jobs 5` to attempt AI assessment for at most five jobs with either backend, ranked by deterministic fit score descending and stable job key ascending for ties. Omitting the argument preserves unlimited behavior. Failed assessments count toward the cap. Deterministically rejected jobs and jobs already marked applied, skipped, or dismissed do not consume it. Remaining non-rejected jobs stay in the report as `review`, with `AI analyzed: False` and a limit-reached concern. The limit requires `--ai` and must be a positive integer; zero and negative values are rejected. It limits job assessment attempts, not HTTP requests or cost: a native Gemini assessment can retry internally. Collection and ATS verification still process all jobs.

The SDK backend disables tracing, uses one agent turn with no tools or handoffs, disables client retries, and applies a 60-second client timeout plus a 75-second runner timeout. It does not provide the native Gemini backend's usage/cost events or HTTP retry instrumentation. SDK/schema compatibility and SDK request/response processing are tested locally against an in-memory transport (with platform discovery isolated); live Gemini compatibility must be checked separately for each backend. Platform discovery through the SDK's worker thread stalled in the restricted test environment and remains a live-environment verification item. Missing SDK dependencies or failed SDK calls produce visible AI errors and review outcomes, with no automatic backend fallback.

Set `GEMINI_API_KEY` in your environment or local `.env`. Set `GEMINI_MODEL` to a model supported by your account; the repository default is `gemini-3.5-flash-lite`. `--model` overrides `GEMINI_MODEL`. Empty keys and malformed model IDs are rejected; account access and model availability require a live call. OpenAI environment variables are ignored.

**Live Gemini requests may incur charges, including failed or retried requests.** The job cap is not a monetary budget. Run the following optional smoke test only after explicitly deciding to incur provider costs:

```bash
source .venv/bin/activate
# Set GEMINI_API_KEY securely in .env; do not commit it.
export GEMINI_MODEL='gemini-3.5-flash-lite'  # replace if unsupported by your account
job_hunter_smoke_dir=$(mktemp -d /tmp/job-hunter-smoke.XXXXXX)
job-hunter --ai --ai-backend gemini --max-ai-jobs 1 --model "$GEMINI_MODEL" \
  --profile config/profile.yaml --sources config/sources.yaml \
  --database "$job_hunter_smoke_dir/jobs.sqlite3" --output "$job_hunter_smoke_dir/daily.md"
```

Use a sources file containing one official company board to bound discovery, and a fresh disposable database. This command attempts AI assessment for at most one job; internal retries may still make more than one provider request. Inspect the report's eligibility counts, `AI analyzed` fields, concerns and AI error section. For a single-case provider test using the separate evaluation runner, use `python -m evaluations.run_ai_evaluation --job-id E05`. No live provider integration or production readiness is claimed from mocked tests.

To check candidate-grounding quality after an authorized bounded run, open `daily.md` in the temporary directory and expand the assessed job's evidence details. Count nonempty candidate quotations with provenance “Yes” and “No,” compare each quotation with one original experience context, and inspect `unknown` requirements separately. For an SDK comparison, install `.[ai]`, repeat with `--ai-backend agent`, and use another fresh temporary directory. Record the model, profile, job identity/source text, and command for each run: live ATS content and selected jobs may change, so different inputs are not a controlled before/after comparison. Neither mocked tests nor one successful quotation sample establish that grounding quality is solved.

The CLI checks employer quotations against the job description and candidate quotations against concrete `skill_experiences` contexts. Both CLI and AI evaluation use the supplied profile and the assessor’s instructions distinguishing career interests and bare skill lists from concrete experience. Candidate quotations are checked only against `skill_experiences` contexts. Empty assessments, no mandatory requirements, ungrounded evidence, and unknown or unmet mandatory requirements require `review`. AI never upgrades deterministic `review` or `rejected`; hard rejections skip AI entirely. A failed call or invalid output leaves `AI analyzed: False`, moves a non-rejected job to `review`, and adds a diagnostic exception type without raw provider messages. Warnings appear in the report and console count; partial AI failures do not change the CLI exit code.

**Candidate quotation contract:** Every nonempty `candidate_evidence` must be a verbatim contiguous substring from exactly one `skill_experiences[].context`. Do not paraphrase, combine contexts, or add technology names, years, or production metadata absent from that context. The prompt identifies allowed values with references such as `E1 → skill_experiences[0].context`; these references are not part of the quotation. The full structured profile is retained once for interpretation. Core skill lists, titles, interests, and transferable-language metadata are not quotation sources. The existing validator tolerates case and whitespace differences only; reconstructed or invented quotations still fail, including on preferred and `unknown` requirements, and conservatively lead to `review`.

A real experience may remain `unknown` if its context does not document the specific requirement adequately. Related experience belongs in the explanation, not in a claim of direct experience with another technology: a genuine Docker quotation does not prove Kubernetes production experience. Empty candidate evidence is accepted only as `unknown`; explicit `unmet` claims require a grounded quotation establishing the mismatch. Quotation provenance is distinct from semantic support and final eligibility. The prompt guides those judgments, but the validator does not perform semantic matching or repair model output. Live improvements from the strengthened instructions remain unverified.

Completed AI assessments appear beneath each reported job as a technical-requirements table and expandable evidence details. Both backends show the same structure: mandatory/preferred classification, model status, employer and candidate quotations, provenance results, and model explanations. Overall technical fit is shown when supplied; model confidence is not a calibrated probability. Missing evidence is labeled “Not established,” and validations that did not run are labeled “Not checked.” Invalid quotations remain visible with failed provenance checks. Failed, skipped, and deterministic-only jobs have no invented assessment details.

Model summaries, quotations, and explanations are untrusted and escaped for Markdown display. Quotation checks prove provenance, not semantic sufficiency, production experience, or completeness of requirement extraction. Inspect source evidence manually before relying on an eligible result. Fit and AI-transition scores remain deterministic heuristics, and rendering adds no LLM calls or eligibility changes. All extracted requirements are retained in each displayed job's table; evidence details are expandable to keep long assessments manageable. The existing report limit of 20 jobs per eligibility group remains. These local reports can now contain candidate experience quotations: review and redact them before explicitly sharing. Gemini retains its bounded retry policy. Candidate experience is sent to Gemini.

The separate evaluation runners assess checked-in snapshots against references and save detailed JSON artifacts. They do not collect daily ATS jobs. The AI evaluation runner and CLI share the same grounded technical-eligibility policy, including candidate quotation checks. The focused requirements runner retains its reference-based regression checks. The deterministic CLI needs no LLM key and is unchanged.

## How the application works

1. **Collect:** `src/job_hunter/collectors/ats.py` retrieves public Greenhouse, Lever, and Ashby postings.
2. **Normalize:** Structured `Job` objects are validated with Pydantic and deduplicated by `provider:board:external_id`.
3. **Verify:** The CLI checks Greenhouse/Lever job-detail endpoints or uses the current Ashby public board response to record listing availability. This does **not** verify that an application form accepts submissions.
4. **Evaluate:** `src/job_hunter/evaluate.py` applies deterministic checks for role, location, remote-work conditions, company history and other evidence; it produces eligibility, scores, reasons and concerns.
5. **Review technical requirements:** The separate Gemini assessor extracts job requirements and compares them with the candidate profile, recording `met`, `unknown`, or other supported requirement statuses and their evidence. The AI evaluation runner combines its technical verdict with deterministic eligibility; a deterministic rejection cannot be overridden.
6. **Report:** The CLI generates a Markdown job report and stores seen jobs in SQLite. Evaluation scripts generate detailed JSON artifacts with reference comparisons and reproducibility metadata.

**Interpretation of labels:** In a *deterministic-only* evaluation, `eligible` means that the deterministic gates pass; it does **not** prove every specialist technical requirement is met. The AI-assisted final classification may downgrade such a case to `review` when mandatory skills are not established.

### Job tracking

The SQLite database tracks seen jobs and lets the CLI skip jobs marked `applied`, `skipped`, or `dismissed`. To inspect or manually mark a job:

```bash
python -c "import sqlite3; c=sqlite3.connect('jobs.sqlite3'); print(c.execute('select key,status from jobs').fetchall())"
python -c "import sqlite3; c=sqlite3.connect('jobs.sqlite3'); c.execute('update jobs set status=? where key=?', ('applied','greenhouse:example:123')); c.commit()"
```

These examples manipulate the local database directly; a dedicated job-status CLI is not yet provided.

## Operational reliability and metrics

**Milestone 6 is implemented for its documented scope.** ATS and Gemini HTTP operations classify failures and use bounded retry policies. ATS GET requests allow up to three total attempts; Gemini generation allows up to two for eligible failures, while ambiguous timeout failures are not retried automatically. Discovery isolates failing boards, preserves successful sources, and reports `complete`, `partial`, `failed`, or `no_sources` rather than silently dropping failures.

### Structured logging and latency

Validated JSON log events record scheduled retries, terminal HTTP failures, individual HTTP attempt durations (`http_attempt_completed`), and end-to-end operation durations (`operation_completed`). Operation timing includes retries and backoff; Gemini operation timing also includes assessment response parsing and validation. The metrics aggregator counts operation durations **without adding HTTP attempt durations again**. Diagnostics avoid logging raw job descriptions, candidate details, API keys, URLs, and raw provider exceptions.

### Gemini usage and estimated costs

When Gemini provides valid usage metadata, the assessor emits `gemini_usage_reported` with observed token counts. Cost estimates use strict token accounting, model-specific pricing lookup, and `Decimal` arithmetic for uncached input, cached input, and billable output (including thinking tokens where reported). A `gemini_cost_estimated` event is emitted **only** if usage is complete and consistent and a pricing configuration exists for the exact model.

**Production pricing is intentionally not configured.** Without verified model rates, usage can be observed but no monetary estimate is emitted. Missing thinking or cached-token categories can also prevent an estimate. Known estimated USD is therefore a **subtotal of available estimates, not an invoice**; missing cost data does not imply a free request. Failed technical assessment validation can still produce billable usage and an estimate.

### Operational JSON reports

The tested reporting pipeline accepts validated structured events, aggregates operation outcomes, latency, Gemini usage, and known estimated USD, then serializes the result as JSON:

```text
JSONL log lines → parse_log_lines() → build_operational_report() → JSON report
```

For example, to report on an existing file containing **only structured JSONL log events**:

```python
from pathlib import Path

from job_hunter.metrics.build_operational_report import build_operational_report
from job_hunter.metrics.parse_log_lines import parse_log_lines

with Path("logs.jsonl").open(encoding="utf-8") as lines:
    report_json = build_operational_report(parse_log_lines(lines))

print(report_json)
```

This is a Python API example, **not** a `job-hunter metrics` CLI command. The parser rejects malformed nonblank records with line-numbered errors. Monetary amounts are represented as decimal strings in JSON to preserve precision. The report distinguishes the number of observed cost estimates from their subtotal.

An optional `operation_id` exists in the log schema, but IDs are not yet propagated through requests. Per-operation cost attribution and exact missing-estimate coverage remain deferred, as does a public metrics-reporting CLI.

### CI and offline verification

The existing GitHub Actions workflow has run checks on both pushes and pull requests. The full local test suite has also passed with the Gemini key absent:

```bash
env -u GEMINI_API_KEY pytest -q
```

Explicit live Gemini evaluation commands remain separate from the default test suite. Full network-isolation auditing and additional CI failure-path verification remain potential hardening tasks.

## Evaluation framework

Evaluation is a first-class part of the project, not a future feature. It uses checked-in job snapshots and reference datasets, but generated evaluation reports remain local.

### Offline deterministic evaluation

```bash
python -m evaluations.run_evaluation
```

This evaluates the labeled deterministic fixtures **without LLM calls** and writes a new timestamped artifact under `evaluations/results/`.

To evaluate selected cases:

```bash
python -m evaluations.run_evaluation --job-id E02 --job-id E05
```

The runner records predictions, expected labels, scores, reasons, concerns, a confusion matrix, accuracy, false-eligible/false-rejected counts, execution errors, and input hashes. It will not overwrite an existing output artifact.

**Documented baseline (October 26, 2026):** 12/12 deterministic predictions matched the current curated reference labels (100% agreement, zero false-eligible classifications in that dataset). This is a **small in-sample benchmark**, not an estimate of real-world accuracy on unseen jobs.

### Optional live Gemini technical evaluation

The separate AI evaluation runner uses **real paid Gemini API calls**. It is not invoked by `pytest`.

```bash
export GEMINI_API_KEY='your-key-here'
# Optional: export GEMINI_MODEL='a-model-supported-by-your-account'
python -m evaluations.run_ai_evaluation --job-id E05
```

The runner loads `.env` when present (without overriding an existing environment variable). It records the job description, model/prompt metadata, structured technical assessment, predicted technical eligibility, and combined final eligibility. Golden labels and reference explanations are **not** sent to the assessor.

Four exploratory live Gemini evaluations were recorded for E02, E05, E07 and E12. E05 demonstrated a useful `review` decision for unverified TypeScript/Go skills. E12 exposed a meaningful distinction between **strong transferable fit** and **verification of every mandatory requirement**. Do not interpret the existing deterministic classification metrics in these AI reports as a separately validated metric of technical-assessment quality.

### Focused Gemini requirement regressions

The focused regression suite tests known technical-assessment failure modes: preferred titles without verified experience, Redis queues incorrectly treated as AWS SQS experience, missing TypeScript/Node.js production evidence, and a positive control with verified AWS SQS production work. It validates requirement classification, exact quotations from the job posting, and candidate quotations against structured experience records.

```bash
# Explicit live Gemini calls; requires GEMINI_API_KEY
python -m evaluations.run_requirements_evaluation

# Offline comparison of two saved focused evaluation reports
python -m evaluations.compare_reports \
    evaluations/results/baseline.json \
    evaluations/results/current.json
```

The focused runner writes individual validation outcomes and aggregate metrics to a timestamped JSON report. Technical-fit agreement compares Gemini's `strong` / `partial` / `weak` prediction with curated reference labels and records mismatches separately from the classification-and-grounding regression result. The offline comparator matches cases by ID and warns about changes to the dataset, model, instructions, or output schema; a changed prediction is not automatically an improvement.

**Focused live baseline (October 30, 2026; Gemini 3.5 Flash Lite):**

| Measure | Recorded result |
| --- | ---: |
| Requirement classification (case-level regression pass) | 4/4 |
| Job-description quotation grounding | 4/4 |
| Candidate quotation grounding (cases with nonempty quotations) | 1/1 |
| Technical-fit agreement against curated labels | 4/4 |
| Overall focused regression pass | 4/4 |

These are four small, curated regression controls, **not** estimates of accuracy on new job postings. The three cases without candidate quotations correctly leave that evidence blank; they do not count as independently grounded candidate quotations. Exact-substring validation establishes quotation provenance, not whether the evidence logically proves a technical skill. Live results may vary between identical runs.

Run metrics against a saved evaluation report:

```bash
python -m evaluations.metrics evaluations/results/<your-report>.json
```

Details on datasets, interpretation, known limitations, and reproducibility are in [Evaluation Methodology](docs/EVALUATION.md).

### Tests

```bash
pytest -q
pytest -q tests/test_evaluation_metrics.py tests/test_evaluation_reports.py tests/test_evaluation_scripts.py
```

The test suite includes classification metrics, malformed labels, empty inputs, offline runner artifacts, overwrite protection, mocked Gemini calls, reference-label isolation, error continuation, and key-redaction checks. It also covers retry behavior, latency boundaries, usage and cost estimates, structured event aggregation, JSONL parsing, and reporting. The normal test suite does not require paid Gemini calls.

## Roadmap

| Milestone | Focus | Status |
| --- | --- | --- |
| 1. MVP | Python CLI, structured models, collection, basic matching | Completed |
| 2. Real discovery and AI integration | ATS sources and optional LLM analysis | Implemented; CLI AI path verified with mocks; live smoke test remains opt-in |
| 3. Eligibility vs. scoring | Explicit hard constraints, uncertainty, separate ranking | Completed |
| 4. Evaluation framework | Golden fixtures, offline and live runners, metrics, tests | Functionally complete; minor validation/documentation refinements |
| 5. AI quality | Structured candidate evidence, deterministic grounding, focused Gemini regressions, metrics and saved-report comparison | Completed |
| 6. Operational reliability | Rate limits, retries, partial recovery, structured diagnostics, latency, usage/cost estimation, JSONL reporting, CI | Completed for implemented scope; correlation and live pricing deferred |
| 7. Portfolio readiness | Architecture and trade-offs, reproducible demo, documentation | Planned |

See [Project Roadmap](docs/PROJECT_ROADMAP.md) for completed milestones, engineering decisions, known limitations and upcoming priorities.

## Key engineering decisions

- **Deterministic gates remain authoritative:** Confirmed location or remote-work restrictions cannot be overridden by an attractive score or favorable LLM assessment.
- **Fit differs from verification:** `TechnicalFit` communicates overall alignment and transferable experience; mandatory-requirement verification determines whether evidence is sufficient to proceed without review.
- **LLM outputs are untrusted until checked:** Requirements cite employer text; deterministic validators check job quotations and candidate quotations against documented experience contexts. Unsupported or missing direct experience remains visible as uncertainty.
- **Quality measures stay separate:** Deterministic eligibility accuracy, focused requirement-classification pass rates, evidence-grounding rates and technical-fit agreement answer different questions. Small curated datasets are regression tools, not calibrated real-world performance.
- **Evaluation is reproducible and deliberately opt-in:** Offline tests and report comparisons need no API key. Live Gemini runs are explicit and may incur provider charges; reports preserve useful experiment metadata and remain local.
- **Operational costs are conservative estimates:** Report only supported token accounting and configured model prices. Missing costs remain unknown, and aggregated known estimates are not treated as a complete bill.
- **Retry and latency semantics are explicit:** Retry budgets are bounded, ambiguous Gemini transport failures are handled conservatively, and operation latency is not double-counted with individual HTTP attempts.

## Limitations and safety boundaries

- **Curated discovery:** Only configured ATS company boards are searched; there is no broad autonomous web crawl or automated application submission.
- **ATS verification is limited:** Seeing a listing via a public API does not guarantee the external apply form is operational or that employment from Poland is permitted.
- **Remote and location heuristics:** Regex-based and text-based checks can misinterpret context; manually verify legal eligibility and office requirements before applying.
- **Compensation:** Rates may be extracted but are not consistently compared across currencies, hourly/monthly periods, tax arrangements, and contract types. Missing compensation is not evidence of suitability.
- **Technical uncertainty:** An LLM's assessment is not proof of candidate experience; unverified mandatory skills should remain visible. Exact-quotation grounding does not establish semantic correctness, and technical-fit labels can involve judgment.
- **Scoring:** Relevance and AI-transition scores are baseline heuristics, not calibrated hiring probabilities.
- **Privacy and artifacts:** Evaluation reports can include candidate-profile content, job descriptions, prompts, and model outputs. Files in `evaluations/results/` are intentionally Git-ignored. Review any artifact before sharing it.
- **API use:** Live AI runs incur provider costs and may encounter model variability, API errors, and rate limits. Use a supported model and keep API keys out of source control. Retries cannot guarantee exactly-once Gemini execution or billing; capped `Retry-After` delays may be shorter than provider guidance.
- **Operational cost coverage:** No verified production Gemini pricing is configured; strict usage accounting may omit valid provider responses. Structured reports contain known estimated subtotals, not actual bills or per-operation attribution. Operation correlation and a public metrics CLI are deferred.
- **Scheduling:** Despite the project name, unattended production scheduling has not been established as a completed feature.

## References

- [Greenhouse public Job Board API](https://docs.greenhouse.io/job-board)
- [Ashby public postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)
- [Lever Postings API](https://github.com/lever/postings-api)
