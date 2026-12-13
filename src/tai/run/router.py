"""Routing a question to the agent who should answer it, with a decision model.

A decision model (e.g. Perplexity Decider on OpenRouter) returns calibrated probabilities over
fixed options instead of text. The options are the phase members who may answer, each described
by its roster role, plus `chair` (the chair answers a procedural question itself). If the top
probability reaches the threshold, code routes there. Otherwise, or when the model fails or
refuses, the chair routes in its moderation turn. The router never fails a run and never
touches an issue or the verdict.

    TAI_ROUTER_MODEL      decision model id on OpenRouter (default perplexity/pplx-decider-v1.3:free);
                          `off` disables routing by model: the chair always routes
    TAI_ROUTER_THRESHOLD  minimum top probability to accept the model's choice (default 0.6)
"""

import logging
import os
from dataclasses import dataclass, field

from tai.inference import ChoiceRequest, InferenceAuthError, InferenceProvider

log = logging.getLogger(__name__)

DEFAULT_MODEL = "perplexity/pplx-decider-v1.3:free"
DEFAULT_THRESHOLD = 0.6
CHAIR_OPTION = "chair"
CHAIR_OPTION_TEXT = (
    "The chair answers itself: a procedural or scope question (what the task is, which area owns a "
    "topic, what the process allows) that needs no new facts or domain expertise."
)
INSTRUCTIONS = (
    "A member of an expert team asked the question in the state. Pick the one option (a team "
    "member, described by its area of expertise) best placed to answer it from its own area."
)


@dataclass(frozen=True)
class RouteResult:
    choice: str | None  # the accepted choice, or None (the chair must route)
    probabilities: dict[str, float] = field(default_factory=dict)
    confidence: float | None = None
    model: str | None = None
    note: str = ""  # why the choice was not accepted


class Router:
    def __init__(self, provider: InferenceProvider, model_id: str, threshold: float = DEFAULT_THRESHOLD) -> None:
        self.provider, self.model_id, self.threshold = provider, model_id, threshold

    @classmethod
    def from_env(cls, provider: InferenceProvider) -> "Router | None":
        model = os.environ.get("TAI_ROUTER_MODEL", DEFAULT_MODEL).strip()
        if not model or model.lower() == "off":
            return None
        raw = os.environ.get("TAI_ROUTER_THRESHOLD", "").strip()
        try:
            threshold = float(raw) if raw else DEFAULT_THRESHOLD
        except ValueError:
            raise ValueError(f"TAI_ROUTER_THRESHOLD must be a number, got {raw!r}") from None
        return cls(provider, model, threshold)

    async def route(self, question: str, options: dict[str, str]) -> RouteResult:
        """`options`: agent id -> role description (the chair option is added here)."""
        if not options:
            return RouteResult(None, note="no agent can answer")
        opts = {**options, CHAIR_OPTION: CHAIR_OPTION_TEXT}
        try:
            result = await self.provider.decision_model(self.model_id).choose(
                ChoiceRequest(state=f"Question: {question}", instructions=INSTRUCTIONS, options=opts)
            )
        except InferenceAuthError:
            raise
        except NotImplementedError as e:
            return RouteResult(None, note=str(e))
        except Exception as e:  # noqa: BLE001  any failure only means the chair routes
            log.warning("router %s failed: %r", self.model_id, e)
            return RouteResult(None, model=self.model_id, note=f"decision model failed: {e}")
        base = dict(probabilities=result.probabilities, confidence=result.confidence, model=result.model)
        if result.choice is None:
            return RouteResult(None, note="decision model refused", **base)
        if result.choice not in opts:
            return RouteResult(None, note=f"decision model chose {result.choice!r}, not an option", **base)
        top = result.probabilities.get(result.choice, result.confidence or 0.0)
        if top < self.threshold:
            return RouteResult(None, note=f"top probability {top:.2f} below {self.threshold}", **base)
        return RouteResult(result.choice, **base)
