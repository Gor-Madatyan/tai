from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from tai.api import environment, runs
from tai.bootstrap import BootstrapConfig
from tai.inference import InferenceProvider, create_provider


def create_app(
    provider: InferenceProvider | None = None,
    bootstrap_config: BootstrapConfig | None = None,
) -> FastAPI:
    """Build the app. Pass `provider` to inject one (e.g. in tests); the caller then owns it
    and must close it. Otherwise one is built from the environment at startup and closed at shutdown.
    `bootstrap_config` defaults to AGENT_CREATOR_MODEL and the AGENT_MODEL_CATALOG file."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # Fail fast at startup if the agent creator is not configured.
        app.state.bootstrap_config = bootstrap_config or BootstrapConfig.from_env()
        if provider is not None:
            app.state.provider = provider
            yield
            return
        # Fail fast at startup if credentials are missing, not on the first request.
        async with create_provider() as owned:
            app.state.provider = owned
            yield

    app = FastAPI(title="tai: AI Brainstorm Team", lifespan=lifespan)
    # Global state: the one active environment. In memory only; the client re-pushes after a restart.
    # Runs must take a reference to this object when they start, so a later push cannot change a run in flight.
    app.state.environment = None
    # Global state: the shared InferenceProvider (one connection pool for all runs). Set in lifespan.
    app.state.provider = None
    # Global state: settings for the agent creator, which runs at the start of every run. Set in lifespan.
    app.state.bootstrap_config = None
    # Global state: background tasks of runs in flight (kept so they are not garbage-collected).
    app.state.runs = set()
    # Global state: run_id -> RunState of runs in flight. A run writes state.json only when it
    # ends, so GET /runs/{id} reads a running run from here.
    app.state.live_runs = {}
    app.include_router(environment.router)
    app.include_router(runs.router)
    return app


app = create_app()
