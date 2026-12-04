"""Pick a concrete provider by name. The only place that knows the concrete classes."""

import os
from collections.abc import Callable
from typing import Any

from tai.inference.base import InferenceProvider
from tai.inference.openrouter import OpenRouterProvider

_PROVIDERS: dict[str, Callable[..., InferenceProvider]] = {
    "openrouter": OpenRouterProvider.from_env,
}


def register_provider(name: str, builder: Callable[..., InferenceProvider]) -> None:
    _PROVIDERS[name] = builder


def create_provider(name: str | None = None, **kwargs: Any) -> InferenceProvider:
    """Build a provider. `name` defaults to $TAI_INFERENCE_PROVIDER, then "openrouter"."""
    name = name or os.environ.get("TAI_INFERENCE_PROVIDER", "openrouter")
    try:
        builder = _PROVIDERS[name]
    except KeyError:
        raise ValueError(f"unknown inference provider {name!r}; known: {sorted(_PROVIDERS)}") from None
    return builder(**kwargs)
