"""Provider-neutral inference interface.

The rest of the app depends only on this module. A provider (OpenRouter today) is an
abstract factory: `InferenceProvider` creates `ChatModel` products bound to a model id.
To add another provider, subclass both and register the provider in `tai.inference.factory`.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True)
class Message:
    role: Role
    content: str

    @classmethod
    def system(cls, content: str) -> Self:
        return cls(Role.SYSTEM, content)

    @classmethod
    def user(cls, content: str) -> Self:
        return cls(Role.USER, content)

    @classmethod
    def assistant(cls, content: str) -> Self:
        return cls(Role.ASSISTANT, content)


@dataclass(frozen=True)
class JsonSchema:
    """Ask the model for JSON that matches `schema` (structured output)."""

    name: str
    schema: dict[str, Any]
    strict: bool = True


@dataclass(frozen=True)
class ChatRequest:
    messages: list[Message]
    temperature: float | None = None
    max_tokens: int | None = None
    seed: int | None = None
    json_schema: JsonSchema | None = None
    reasoning_effort: str | None = None  # "low" | "medium" | "high"; ignored by models without reasoning


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None = None  # None when the provider does not report cost


@dataclass(frozen=True)
class ChatResponse:
    content: str
    model: str  # the model that actually answered (may differ from the requested id)
    finish_reason: str | None
    usage: Usage | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)


class InferenceError(Exception):
    """Base error for all providers."""


class InferenceAuthError(InferenceError):
    """Bad or missing credentials. Not retryable."""


class InferenceRateLimitError(InferenceError):
    """Rate limited, still failing after retries."""


class InferenceResponseError(InferenceError):
    """The provider answered, but not with a usable completion."""


class ChatModel(ABC):
    """Product: a chat model bound to one model id."""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    @abstractmethod
    async def complete(self, request: ChatRequest) -> ChatResponse: ...


class InferenceProvider(ABC):
    """Abstract factory: creates chat models for one provider and owns shared resources
    (HTTP connection pool, credentials). Close it when done, or use `async with`."""

    name: str

    @abstractmethod
    def chat_model(self, model_id: str) -> ChatModel: ...

    async def aclose(self) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()
