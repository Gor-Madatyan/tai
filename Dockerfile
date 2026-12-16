# The tai server (FastAPI + web interface), with the scripts for one-off runs.
# The data pack (data/), .env and outputs/ are never baked in: compose mounts them at run time.

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
# Dependencies first, so a code change does not reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN useradd --create-home --uid 1000 tai
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY config ./config
COPY web ./web
COPY team_notes ./team_notes
COPY scripts ./scripts
RUN mkdir -p outputs/dev && chown -R tai:tai outputs
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    TAI_RUNS_DIR=outputs/dev \
    TAI_WEB_DIR=web
USER tai
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/docs', timeout=4)"
CMD ["uvicorn", "tai.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
