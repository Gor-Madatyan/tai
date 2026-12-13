"""The fixed phase structure of a run.

Phases are hardcoded. They fix only the coarse structure: who takes part, the step pattern, exit
rules, caps and which outputs get written. What happens inside a step (turns, requests between
agents, the issue tracker) belongs to the orchestrator, not to this module.

    intake -> screen -+-> debate -> verdict -+-> plan -> end
                      |                      |
                      +--(confirmed fail)--> verdict  +--(not_valid)--> end

Membership:
- `chair` and `critic` are built into every team; code fixes the phases they take part in.
- Every other agent (an "expert") is tagged into one or more taggable phases by the agent
  creator at bootstrap. Code checks the per-phase counts in TAGGING_RULES.

Caps have code defaults and hard ceilings. A pack can change them inside the ceilings with an
optional `phases:` section in pack.yaml (see PhaseSettings).
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

CHAIR_ID = "chair"
CRITIC_ID = "critic"
BUILTIN_IDS = (CHAIR_ID, CRITIC_ID)


class PhaseId(StrEnum):
    INTAKE = "intake"
    SCREEN = "screen"
    DEBATE = "debate"
    VERDICT = "verdict"
    PLAN = "plan"


VerdictLabel = Literal["valid", "conditional", "not_valid"]
# Most cautious first: ties in the tally go to the earlier label.
VERDICT_CAUTION_ORDER: tuple[VerdictLabel, ...] = ("not_valid", "conditional", "valid")


@dataclass(frozen=True)
class TaggingRule:
    """How many experts the creator must tag into a phase (max None = no upper bound)."""

    min: int
    max: int | None


@dataclass(frozen=True)
class PhaseSpec:
    id: PhaseId
    purpose: str
    steps: tuple[str, ...]  # coarse pattern, in order; the orchestrator implements each step
    builtin_members: tuple[str, ...]  # fixed by code
    tagging: TaggingRule | None  # None: experts cannot be tagged into this phase
    voters: Literal["none", "experts"]
    writes: tuple[str, ...]  # output files this phase produces


PHASES: tuple[PhaseSpec, ...] = (
    PhaseSpec(
        id=PhaseId.INTAKE,
        purpose=(
            "Turn the raw input (a full product profile or a short note, any language) into a "
            "structured English brief: product, target market, constraints and figures given, "
            "questions asked, and contradictions or gaps in the input."
        ),
        steps=("normalize",),
        builtin_members=(CHAIR_ID,),
        tagging=None,
        voters="none",
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.SCREEN,
        purpose=(
            "Cheap gate before the debate. Screeners check the brief against hard constraints "
            "(raw material properties, mandatory regulation, physical impossibility) and report "
            "pass or fail with evidence. The critic confirms or rejects every fail. A confirmed "
            "fail skips the debate and leads straight to a not_valid verdict."
        ),
        steps=("checks", "critic_confirm"),
        builtin_members=(CRITIC_ID,),
        tagging=TaggingRule(min=1, max=2),
        voters="none",
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.DEBATE,
        purpose=(
            "Experts judge the idea from their own area: openings, then a few capped rebuttal "
            "rounds in which the critic reviews every round, then one vote per expert "
            "(valid / conditional / not_valid). Rounds end early when no blocking issue is open."
        ),
        steps=("openings", "rounds", "votes"),
        builtin_members=(CRITIC_ID,),
        tagging=TaggingRule(min=2, max=None),
        voters="experts",
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.VERDICT,
        purpose=(
            "Code tallies the votes into the verdict label; the chair cannot change it. The chair "
            "writes the reasons, conditions and open questions from the debate record."
        ),
        steps=("tally", "explain"),
        builtin_members=(CHAIR_ID,),
        tagging=None,
        voters="none",
        writes=("verdict.json",),
    ),
    PhaseSpec(
        id=PhaseId.PLAN,
        purpose=(
            "Skipped when the verdict is not_valid. Each planner drafts its own section (process "
            "and equipment, raw material, market entry, unit economics, compliance, ...), the "
            "critic reviews all drafts, planners revise, and the chair assembles the plan."
        ),
        steps=("drafts", "critic_review", "revise", "assemble"),
        builtin_members=(CHAIR_ID, CRITIC_ID),
        tagging=TaggingRule(min=1, max=None),
        voters="none",
        writes=("plan.json",),
    ),
)
PHASE_BY_ID: dict[PhaseId, PhaseSpec] = {p.id: p for p in PHASES}
TAGGABLE_PHASES: tuple[PhaseId, ...] = tuple(p.id for p in PHASES if p.tagging is not None)
BUILTIN_PHASES: dict[str, tuple[PhaseId, ...]] = {
    builtin: tuple(p.id for p in PHASES if builtin in p.builtin_members) for builtin in BUILTIN_IDS
}
# Smallest team that can fill every phase: the built-ins plus the most experts any one phase needs
# (one expert may be tagged into several phases).
MIN_TEAM_SIZE = len(BUILTIN_IDS) + max(p.tagging.min for p in PHASES if p.tagging)


# --- transitions -------------------------------------------------------------------------------


def next_phase(
    current: PhaseId,
    *,
    screen_failed: bool = False,
    verdict: VerdictLabel | None = None,
) -> PhaseId | None:
    """The phase after `current`, or None when the run is over.

    `screen_failed` is the outcome of SCREEN (a fail the critic confirmed).
    `verdict` is the label VERDICT produced; it is required when leaving VERDICT.
    """
    match current:
        case PhaseId.INTAKE:
            return PhaseId.SCREEN
        case PhaseId.SCREEN:
            return PhaseId.VERDICT if screen_failed else PhaseId.DEBATE
        case PhaseId.DEBATE:
            return PhaseId.VERDICT
        case PhaseId.VERDICT:
            if verdict is None:
                raise ValueError("leaving the verdict phase needs the verdict label")
            return None if verdict == "not_valid" else PhaseId.PLAN
        case PhaseId.PLAN:
            return None


# --- verdict tally -----------------------------------------------------------------------------


class Vote(BaseModel):
    agent: str
    label: VerdictLabel
    blocking_issues: list[str] = Field(
        default_factory=list, description="Ids of open blocking issues the vote relies on."
    )


def tally_votes(votes: Iterable[Vote]) -> VerdictLabel:
    """Deterministic verdict from the expert votes.

    1. Any not_valid vote that names at least one blocking issue -> not_valid (a sourced veto).
    2. Otherwise the most common label wins; a tie goes to the more cautious label.
    """
    votes = list(votes)
    if not votes:
        raise ValueError("cannot tally zero votes")
    if any(v.label == "not_valid" and v.blocking_issues for v in votes):
        return "not_valid"
    counts = Counter(v.label for v in votes)
    top = max(counts.values())
    return next(label for label in VERDICT_CAUTION_ORDER if counts[label] == top)


# --- caps (pack.yaml `phases:`) ----------------------------------------------------------------

HARD_MAX_TURNS_PER_PHASE = 80
HARD_MAX_TURNS_PER_AGENT = 15
HARD_MAX_REQUEST_DEPTH = 3
HARD_MAX_DEBATE_ROUNDS = 5
HARD_MAX_PLAN_REVISIONS = 2


def _turns(default: int) -> Any:
    return Field(default, ge=1, le=HARD_MAX_TURNS_PER_PHASE, description="Max turns in this phase, all agents.")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntakeSettings(_Strict):
    max_turns: int = _turns(2)


class ScreenSettings(_Strict):
    max_turns: int = _turns(8)


class DebateSettings(_Strict):
    max_rounds: int = Field(3, ge=1, le=HARD_MAX_DEBATE_ROUNDS, description="Rebuttal rounds after the openings.")
    max_turns: int = _turns(50)


class VerdictSettings(_Strict):
    max_turns: int = _turns(2)


class PlanSettings(_Strict):
    max_revisions: int = Field(1, ge=0, le=HARD_MAX_PLAN_REVISIONS, description="Revise rounds after critic review.")
    max_turns: int = _turns(30)


class PhaseSettings(_Strict):
    """Optional `phases:` section of pack.yaml. Everything has a default; ceilings are hard."""

    max_turns_per_agent: int = Field(
        8, ge=1, le=HARD_MAX_TURNS_PER_AGENT, description="Max turns one agent may take in one phase."
    )
    max_request_depth: int = Field(
        2, ge=0, le=HARD_MAX_REQUEST_DEPTH, description="Max length of a chain of agent-to-agent requests."
    )
    intake: IntakeSettings = Field(default_factory=IntakeSettings)
    screen: ScreenSettings = Field(default_factory=ScreenSettings)
    debate: DebateSettings = Field(default_factory=DebateSettings)
    verdict: VerdictSettings = Field(default_factory=VerdictSettings)
    plan: PlanSettings = Field(default_factory=PlanSettings)

    def max_turns(self, phase: PhaseId) -> int:
        return getattr(self, phase.value).max_turns


def parse_phase_settings(pack_yaml: str) -> PhaseSettings:
    """Read the `phases:` section of pack.yaml. Raises ValueError with a readable message."""
    try:
        doc: Any = yaml.safe_load(pack_yaml)
    except yaml.YAMLError as e:
        raise ValueError(f"pack.yaml is not valid YAML: {e}") from None
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise ValueError("pack.yaml must be a mapping at the top level")
    try:
        return PhaseSettings.model_validate(doc.get("phases") or {})
    except ValidationError as e:
        raise ValueError(f"pack.yaml `phases` section is invalid: {e}") from None


# --- text for the agent creator ----------------------------------------------------------------


def describe_phases_for_creator() -> str:
    """The phase table as the creator sees it, generated from PHASES so it cannot drift."""
    lines = []
    for p in PHASES:
        if p.tagging is None:
            who = "built-in only: " + ", ".join(f"`{m}`" for m in p.builtin_members)
        else:
            upper = "no upper limit" if p.tagging.max is None else f"at most {p.tagging.max}"
            builtins = ", ".join(f"`{m}`" for m in p.builtin_members)
            who = f"tag at least {p.tagging.min} expert(s), {upper}; built-in: {builtins}"
        lines.append(f"- `{p.id}` ({' -> '.join(p.steps)}; {who}): {p.purpose}")
    return "\n".join(lines)
