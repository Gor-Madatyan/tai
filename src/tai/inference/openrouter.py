"""OpenRouter implementation of the inference interface: OpenAI-compatible chat completions,
and decision models through OpenRouter's Decisions API (`POST /api/alpha/decisions`).

Prompt caching: a request with `session_id` lets OpenRouter keep the conversation on the same
upstream provider (sticky routing), so its cache stays warm. Setting a manual `provider.order`
would turn sticky routing off, so we never set one. Anthropic models cache only when asked: for
them, `prompt_cache` adds the top-level `cache_control`, which moves the breakpoint forward as
the conversation grows.
"""

import asyncio
import logging
import os
from typing import Any

import httpx

from tai.inference.base import (
    ChatModel,
    ChatRequest,
    ChatResponse,
    ChoiceRequest,
    ChoiceResult,
    DecisionModel,
    InferenceAuthError,
    InferenceError,
    InferenceProvider,
    InferenceRateLimitError,
    InferenceResponseError,
    Usage,
)

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DECISIONS_PATH = "/alpha/decisions"  # under /api, next to /v1
# Models that cache only with an explicit cache_control (OpenRouter model id prefixes).
EXPLICIT_CACHE_PREFIXES = ("anthropic/",)
# Calls are non-streaming, so the whole completion must arrive within the read timeout.
# Bootstrap calls have taken up to ~150 s; 600 s leaves room. Connecting stays short so an
# unreachable OpenRouter fails fast instead of hanging.
DEFAULT_TIMEOUT = 600.0
CONNECT_TIMEOUT = 10.0
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
# Optional request fields (payload key -> OpenRouter supported_parameters name). If a model does not
# list one, it is dropped instead of sent: with require_parameters, sending it would leave no endpoints.
OPTIONAL_PARAMS = {"temperature": "temperature", "seed": "seed", "reasoning": "reasoning"}

log = logging.getLogger(__name__)


class OpenRouterProvider(InferenceProvider):
    name = "openrouter"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float | None = DEFAULT_TIMEOUT,  # None: wait for the model indefinitely
        max_retries: int = 3,
        app_title: str | None = "tai",
        transport: httpx.AsyncBaseTransport | None = None,  # for tests
    ) -> None:
        if not api_key:
            raise InferenceAuthError("OpenRouter API key is empty")
        headers = {"Authorization": f"Bearer {api_key}"}
        if app_title:
            headers["X-Title"] = app_title
        self.max_retries = max_retries
        self._supported: dict[str, frozenset[str]] | None = None
        self._supported_lock = asyncio.Lock()
        self._decisions_url = base_url.rstrip("/").rsplit("/", 1)[0] + DECISIONS_PATH
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT),
            transport=transport,
        )

    @classmethod
    def from_env(cls, **kwargs: Any) -> "OpenRouterProvider":
        key = os.environ.get("OPENROUTER_API_KEY", "")
        if not key:
            raise InferenceAuthError("OPENROUTER_API_KEY is not set")
        if "timeout" not in kwargs and (raw := os.environ.get("OPENROUTER_TIMEOUT", "").strip()):
            kwargs["timeout"] = _parse_timeout(raw)
        return cls(key, **kwargs)

    def chat_model(self, model_id: str) -> ChatModel:
        return OpenRouterChatModel(self, model_id)

    def decision_model(self, model_id: str) -> DecisionModel:
        return OpenRouterDecisionModel(self, model_id)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def supported_parameters(self, model_id: str) -> frozenset[str] | None:
        """Parameters the model accepts, from GET /models (fetched once). None if unknown,
        in which case callers send everything as requested."""
        async with self._supported_lock:
            if self._supported is None:
                try:
                    resp = await self._http.get("/models")
                    resp.raise_for_status()
                    self._supported = {
                        m["id"]: frozenset(m.get("supported_parameters") or ())
                        for m in resp.json()["data"]
                    }
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                    log.warning("could not load OpenRouter model list: %r", e)
                    return None  # try again next call
        return self._supported.get(model_id)

    async def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST with retry and exponential backoff on transient failures. `path` is relative to
        the base URL, or an absolute URL."""
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                await asyncio.sleep(min(2**attempt, 30))
            try:
                resp = await self._http.post(path, json=payload)
            except httpx.TransportError as e:
                last = InferenceError(f"network error: {e!r}")
                continue
            if resp.status_code in (401, 403):
                raise InferenceAuthError(f"OpenRouter {resp.status_code}: {resp.text}")
            if resp.status_code in RETRYABLE_STATUS:
                cls = InferenceRateLimitError if resp.status_code == 429 else InferenceError
                last = cls(f"OpenRouter {resp.status_code}: {resp.text}")
                continue
            if resp.is_error:
                raise InferenceError(f"OpenRouter {resp.status_code}: {resp.text}")
            try:
                return resp.json()
            except ValueError as e:
                raise InferenceResponseError(f"non-JSON response: {resp.text[:500]}") from e
        assert last is not None
        raise last


def _parse_timeout(raw: str) -> float | None:
    """OPENROUTER_TIMEOUT: seconds to wait for a completion, or "none" to wait indefinitely."""
    if raw.lower() in ("none", "off", "0"):
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"OPENROUTER_TIMEOUT must be seconds or 'none', got {raw!r}") from None
    if value < 0:
        raise ValueError(f"OPENROUTER_TIMEOUT must not be negative, got {raw!r}")
    return value


class OpenRouterChatModel(ChatModel):
    def __init__(self, provider: OpenRouterProvider, model_id: str) -> None:
        super().__init__(model_id)
        self._provider = provider

    def _payload(self, req: ChatRequest, supported: frozenset[str] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": [{"role": m.role.value, "content": m.content} for m in req.messages],
        }
        if req.temperature is not None:
            payload["temperature"] = req.temperature
        if req.max_tokens is not None:
            payload["max_tokens"] = req.max_tokens
        if req.seed is not None:
            payload["seed"] = req.seed
        if req.reasoning_max_tokens is not None:
            payload["reasoning"] = {"max_tokens": req.reasoning_max_tokens}
        elif req.reasoning_effort is not None:
            payload["reasoning"] = {"effort": req.reasoning_effort}
        if req.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": req.json_schema.name,
                    "strict": req.json_schema.strict,
                    "schema": req.json_schema.schema,
                },
            }
            # Route only to upstream providers that honour response_format.
            payload["provider"] = {"require_parameters": True}
        if req.session_id is not None:
            payload["session_id"] = req.session_id[:256]
        if req.prompt_cache and self.model_id.startswith(EXPLICIT_CACHE_PREFIXES):
            payload["cache_control"] = {"type": "ephemeral"}
        if supported is not None:
            for key, param in OPTIONAL_PARAMS.items():
                if key in payload and param not in supported:
                    log.info("%s does not support %r; dropping it", self.model_id, param)
                    del payload[key]
        return payload

    async def complete(self, request: ChatRequest) -> ChatResponse:
        supported = await self._provider.supported_parameters(self.model_id)
        post = self._provider.post("/chat/completions", self._payload(request, supported))
        try:
            # The read timeout alone does not bound a call: OpenRouter answers 200 at once and can
            # hold the connection open while an upstream stalls, then end with a 504 in the body
            # or a cut-off completion. The deadline covers the whole call, HTTP retries included.
            data = await asyncio.wait_for(post, request.timeout) if request.timeout else await post
        except TimeoutError:
            raise InferenceError(f"no reply within {request.timeout:.0f} s") from None
        # OpenRouter can return HTTP 200 with an error body (e.g. upstream failure).
        if "error" in data:
            raise InferenceResponseError(f"OpenRouter error: {data['error']}")
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise InferenceResponseError(f"unexpected response shape: {data}") from e
        if content is None:
            # A reasoning model can spend the whole max_tokens thinking and return no text. That is
            # a cut-off, not a broken reply: return it as one (with its usage) so the caller can
            # retry with a bigger budget instead of the same one.
            if choice.get("finish_reason") != "length":
                raise InferenceResponseError(f"empty completion (finish_reason={choice.get('finish_reason')})")
            content = ""

        usage = None
        if u := data.get("usage"):
            details = u.get("prompt_tokens_details") or {}
            usage = Usage(
                prompt_tokens=u.get("prompt_tokens", 0),
                completion_tokens=u.get("completion_tokens", 0),
                cost_usd=u.get("cost"),
                cached_tokens=details.get("cached_tokens") or 0,
                cache_write_tokens=details.get("cache_write_tokens") or 0,
            )
        return ChatResponse(
            content=content,
            model=data.get("model", self.model_id),
            finish_reason=choice.get("finish_reason"),
            usage=usage,
            raw=data,
            reasoning=choice["message"].get("reasoning") or "",
        )


class OpenRouterDecisionModel(DecisionModel):
    """A decision model (e.g. perplexity/pplx-decider-v1.3:free) behind OpenRouter's Decisions API."""

    QUESTION = "pick"

    def __init__(self, provider: OpenRouterProvider, model_id: str) -> None:
        super().__init__(model_id)
        self._provider = provider

    async def choose(self, request: ChoiceRequest) -> ChoiceResult:
        payload = {
            "model": self.model_id,
            "state": request.state,
            "questions": {
                self.QUESTION: {"type": "choice", "instructions": request.instructions, "criteria": request.options}
            },
        }
        data = await self._provider.post(self._provider._decisions_url, payload)
        if "error" in data:
            raise InferenceResponseError(f"OpenRouter error: {data['error']}")
        try:
            answer = data["answers"][self.QUESTION]
        except (KeyError, TypeError) as e:
            raise InferenceResponseError(f"unexpected decision response shape: {data}") from e
        usage = None
        if u := data.get("usage"):
            usage = Usage(
                prompt_tokens=u.get("input_tokens", 0),
                completion_tokens=u.get("output_tokens", 0),
                cost_usd=u.get("cost"),
                cached_tokens=(u.get("input_tokens_details") or {}).get("cached_tokens") or 0,
            )
        model = data.get("model", self.model_id)
        if answer.get("type") != "choice":  # a refusal, or an answer of another type
            return ChoiceResult(choice=None, probabilities={}, confidence=None, model=model, usage=usage, raw=data)
        probs = {str(k): float(v) for k, v in (answer.get("probabilities") or {}).items()}
        return ChoiceResult(
            choice=answer.get("choice"), probabilities=probs, confidence=answer.get("confidence"),
            model=model, usage=usage, raw=data,
        )
