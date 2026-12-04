"""FastAPI dependencies for reading global app state."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request

from tai.inference import InferenceProvider


def get_provider(request: Request) -> InferenceProvider:
    provider = request.app.state.provider
    if provider is None:
        raise HTTPException(503, "inference provider not initialised")
    return provider


Provider = Annotated[InferenceProvider, Depends(get_provider)]
