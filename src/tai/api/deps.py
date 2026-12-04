"""FastAPI dependencies for reading global app state."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request

from tai.bootstrap import BootstrapConfig
from tai.inference import InferenceProvider


def get_provider(request: Request) -> InferenceProvider:
    provider = request.app.state.provider
    if provider is None:
        raise HTTPException(503, "inference provider not initialised")
    return provider


def get_bootstrap_config(request: Request) -> BootstrapConfig:
    config = request.app.state.bootstrap_config
    if config is None:
        raise HTTPException(503, "bootstrap config not initialised")
    return config


Provider = Annotated[InferenceProvider, Depends(get_provider)]
Bootstrap = Annotated[BootstrapConfig, Depends(get_bootstrap_config)]
