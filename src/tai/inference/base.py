"""Provider-neutral inference interface.

The rest of the app depends only on this module. A provider (OpenRouter today) is an
abstract factory: `InferenceProvider` creates `ChatModel` products bound to a model id, and
optionally `DecisionModel` products (models that return probabilities over fixed options).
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
    # A cap on reasoning tokens, sent instead of `reasoning_effort` when set, so part of
    # `max_tokens` is always left for the answer. None: the effort alone sets how much it reasons.
    reasoning_max_tokens: int | None = None
    # Identifies one conversation (here: one agent's message pool) so the provider can keep it on
    # the same upstream and reuse its prompt cache. None: no session.
    session_id: str | None = None
    # Ask for prompt caching where a model needs it requested explicitly (Anthropic models).
    prompt_cache: bool = False
    # Hard wall-clock limit for the whole call, retries included, in seconds. None: only the
    # provider's own HTTP timeouts apply (a stalled upstream can then hold the call for minutes).
    timeout: float | None = None


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None = None  # None when the provider does not report cost
    cached_tokens: int = 0  # prompt tokens read from the provider's cache (part of prompt_tokens)
    cache_write_tokens: int = 0  # prompt tokens written to the cache


@dataclass(frozen=True)
class ChatResponse:
    content: str
    model: str  # the model that actually answered (may differ from the requested id)
    finish_reason: str | None
    usage: Usage | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)
    reasoning: str = ""  # the model's reasoning text, where the provider returns it ("" otherwise)


@dataclass(frozen=True)
class ChoiceRequest:
    """One multiple-choice decision: pick one of `options` (key -> description) given `state`."""

    state: str
    instructions: str
    options: dict[str, str]


@dataclass(frozen=True)
class ChoiceResult:
    choice: str | None  # None when the model refused
    probabilities: dict[str, float]
    confidence: float | None
    model: str
    usage: Usage | None = None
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


class DecisionModel(ABC):
    """Product: a decision model bound to one model id. It returns calibrated probabilities over
    fixed options instead of text."""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    @abstractmethod
    async def choose(self, request: ChoiceRequest) -> ChoiceResult: ...


class InferenceProvider(ABC):
    """Abstract factory: creates chat models for one provider and owns shared resources
    (HTTP connection pool, credentials). Close it when done, or use `async with`."""

    name: str

    @abstractmethod
    def chat_model(self, model_id: str) -> ChatModel: ...

    def decision_model(self, model_id: str) -> DecisionModel:
        """A decision model. Providers without decision models raise NotImplementedError."""
        raise NotImplementedError(f"{self.name} has no decision models")

    async def aclose(self) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()
