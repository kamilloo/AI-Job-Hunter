FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base

FROM base AS build
WORKDIR /build
COPY requirements-api.lock ./
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir --require-hashes -r requirements-api.lock
COPY pyproject.toml ./
COPY src/job_hunter/ ./src/job_hunter/
RUN --network=none /opt/venv/bin/pip install --no-build-isolation --no-index '.[api]'

FROM base
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JOB_HUNTER_PROFILE_PATH=/config/profile.yaml \
    JOB_HUNTER_MAX_BATCH_SIZE=100
COPY --from=build /opt/venv /opt/venv
RUN groupadd --gid 10001 job-hunter && \
    useradd --uid 10001 --gid job-hunter --no-create-home job-hunter && \
    mkdir /config
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; response = urlopen('http://127.0.0.1:8000/v1/health', timeout=2); raise SystemExit(response.status != 200)"]
CMD ["uvicorn", "job_hunter.api:app", "--lifespan", "on", "--host", "0.0.0.0", "--port", "8000"]
