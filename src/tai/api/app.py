from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from tai.api import pack
from tai.inference import InferenceProvider, create_provider


def create_app(provider: InferenceProvider | None = None) -> FastAPI:
    """Build the app. Pass `provider` to inject one (e.g. in tests); the caller then owns it
    and must close it. Otherwise one is built from the environment at startup and closed at shutdown."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        if provider is not None:
            app.state.provider = provider
            yield
            return
        # Fail fast at startup if credentials are missing, not on the first request.
        async with create_provider() as owned:
            app.state.provider = owned
            yield

    app = FastAPI(title="tai: AI Brainstorm Team", lifespan=lifespan)
    # Global state: the one active pack. In memory only; the client re-pushes after a restart.
    # Runs must take a reference to this object when they start, so a later push cannot change a run in flight.
    app.state.pack = None
    # Global state: the shared InferenceProvider (one connection pool for all runs). Set in lifespan.
    app.state.provider = None
    app.include_router(pack.router)
    return app


app = create_app()
