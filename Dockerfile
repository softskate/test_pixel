FROM python:3.13-slim AS base
WORKDIR /srv
ENV PATH="/srv/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

FROM base AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

FROM deps AS tests
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project
COPY app ./app
COPY migrations ./migrations
COPY tests ./tests
USER 10001
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS api
COPY --from=deps /srv/.venv ./.venv
COPY app ./app
COPY migrations ./migrations
USER 10001
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
