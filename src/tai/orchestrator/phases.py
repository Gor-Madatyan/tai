"""The fixed phase structure of a run.

Phases are hardcoded. They fix only the coarse structure: who takes part, the step pattern, exit
rules, caps and which outputs get written. What happens inside a step (the speaking order,
moderation, questions to the chair, the issue list) belongs to the orchestrator, not to this module.

    intake -> screen -+-> debate -> verdict -+-> plan -> end
                      |                      |
                      +--(confirmed fail)--> verdict  +--(not_valid)--> end

Membership:
- `chair` and `critic` are built into every team; code fixes the phases they take part in.
- Every other agent (an "expert") is tagged into one or more taggable phases by the agent
  creator at bootstrap, which also fixes the order in which they speak there. Code checks the
  per-phase counts in TAGGING_RULES.

Agents speak one at a time. The chair opens screen, debate and plan, moderates after every turn
in debate and plan, and decides the verdict. See docs/speaking-model.md.

Caps have code defaults and hard ceilings. A pack can change them inside the ceilings with an
optional `phases:` section in pack.yaml (see PhaseSettings).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CHAIR_ID = "chair"
CRITIC_ID = "critic"
BUILTIN_IDS = (CHAIR_ID, CRITIC_ID)


class PhaseId(StrEnum):
    INTAKE = "intake"
    SCREEN = "screen"
    DEBATE = "debate"
    VERDICT = "verdict"
    PLAN = "plan"


# The brief's labels. Code derives the label from the issue list (RunState.computed_label):
# not_valid when a confirmed screen fail or an `infeasible` blocking issue stands,
# valid_with_changes when a blocking issue still stands that a change, test or quote could
# settle, valid when no blocking issue stands.
VerdictLabel = Literal["valid", "valid_with_changes", "not_valid"]

# The plan fields (plan.json, as the brief lists them, plus `quality_checks`). Each is owned by
# one planner (the roster's `plan_owners`, set by the creator; a guided pack.yaml may fix some in
# `phases.plan.owners`), which fills it in its section; code assembles plan.json from the
# sections. A field nobody delivers is written as missing.
PLAN_FIELDS: tuple[str, ...] = (
    "process_steps", "equipment", "capacity_target", "quality_checks",
    "packaging_format", "claims", "price_per_unit", "competitor_prices",
    "sales_volume", "cost_per_unit", "capex",
)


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
    writes: tuple[str, ...]  # output files this phase produces


# The source of an assumption that rests on no number or file of the pack.
GENERAL_KNOWLEDGE = "general industry knowledge, not in the data"
# How the plan treats money figures the data lacks (user decision, 13.12): estimate, labelled.
MONEY_ESTIMATES = (
    "Price, sales volume, cost per unit and CAPEX are estimated, not left missing because the data "
    "lacks them: each is a labelled `assumption` resting on cited numbers where the data has "
    f"them, else on general industry knowledge (`source`: \"{GENERAL_KNOWLEDGE}\"; `explanation`: "
    "the reference used and why this value). Code works the payback out from them (CAPEX over "
    "price minus cost, times the sales volume); nobody writes it. Such an estimate is challenged "
    "for a weak basis or an implausible size, never for being an assumption, and it never settles "
    "an issue: the data gap behind it stays."
)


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
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.SCREEN,
        purpose=(
            "Cheap gate before the debate. The chair opens the phase; the screeners, one after "
            "another in the given order, check the brief against hard constraints (raw material "
            "properties, mandatory regulation, physical impossibility) and report pass or fail "
            "with evidence. The critic then confirms or rejects every fail and may raise issues "
            "for the debate. A confirmed fail skips the debate and leads straight to a not_valid verdict."
        ),
        steps=("open", "checks", "critic_review"),
        builtin_members=(CHAIR_ID, CRITIC_ID),
        tagging=TaggingRule(min=1, max=2),
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.DEBATE,
        purpose=(
            "Experts judge the idea from their own area, one at a time in the given order: an "
            "opening, then a few capped passes of rebuttals. After every turn the chair moderates: "
            "it passes each expert what concerns it, routes questions (experts ask only the chair), "
            "calls the critic, skips experts that have said enough and ends the phase when no "
            "blocking issue is open. Experts do not know each other; they know only the chair."
        ),
        steps=("open", "openings", "rounds"),
        builtin_members=(CHAIR_ID, CRITIC_ID),
        tagging=TaggingRule(min=2, max=None),
        writes=(),
    ),
    PhaseSpec(
        id=PhaseId.VERDICT,
        purpose=(
            "The critic gives its final opinion and settles the issue statuses; the chair may ask "
            "the debate experts one final question, which each answers; then code sets the label "
            "from the issue list (valid, valid_with_changes or not_valid) and the chair writes the "
            "reasons, the changes needed and every expert's final position, citing issues and "
            "numbers. There are no votes. After a confirmed screen fail the label is not_valid and "
            "the chair only writes the reasons."
        ),
        steps=("critic_final", "final_question", "final_answer", "decide"),
        builtin_members=(CHAIR_ID, CRITIC_ID),
        tagging=None,
        writes=("verdict.json",),
    ),
    PhaseSpec(
        id=PhaseId.PLAN,
        purpose=(
            "Skipped when the verdict is not_valid. The chair opens the phase; each planner, in "
            "the given order, fills the plan fields it owns (process steps, equipment, capacity "
            "target, quality checks, packaging, claims, prices, sales volume, cost, CAPEX) with chair "
            "moderation after every draft; the critic reviews all drafts, planners with open plan "
            "issues revise, the critic re-reviews the revised sections, and the chair writes the "
            "plan summary. Code assembles plan.json from the fields. " + MONEY_ESTIMATES
        ),
        steps=("open", "drafts", "critic_review", "revise", "critic_rereview", "assemble"),
        builtin_members=(CHAIR_ID, CRITIC_ID),
        tagging=TaggingRule(min=1, max=None),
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


# --- caps (pack.yaml `phases:`) ----------------------------------------------------------------

HARD_MAX_TURNS_PER_AGENT = 30
HARD_MAX_REQUEST_DEPTH = 3
HARD_MAX_DEBATE_ROUNDS = 5
HARD_MAX_PLAN_REVISIONS = 2


def _turns(default: int, ceiling: int) -> Any:
    return Field(default, ge=1, le=ceiling, description="Max turns in this phase, all agents (the chair included).")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntakeSettings(_Strict):
    max_turns: int = _turns(2, 10)


class ScreenSettings(_Strict):
    max_turns: int = _turns(8, 20)
    parallel: bool = Field(
        False,
        description=(
            "Run the screeners' checks concurrently instead of in creator order. Off by default: concurrent "
            "replies are checked against a state the other screener may change before they are applied."
        ),
    )


class DebateSettings(_Strict):
    max_rounds: int = Field(3, ge=1, le=HARD_MAX_DEBATE_ROUNDS, description="Passes over the debaters (the first is the openings).")
    max_turns: int = _turns(150, 250)


class VerdictSettings(_Strict):
    max_turns: int = _turns(12, 20)


class PlanSettings(_Strict):
    max_revisions: int = Field(1, ge=0, le=HARD_MAX_PLAN_REVISIONS, description="Revise rounds after critic review.")
    max_turns: int = _turns(100, 200)
    owners: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Plan field -> id of the expert that fills it (one of PLAN_FIELDS). In pack.yaml: the owners the "
            "pack fixes, which win over the creator's. In a run's pack: every owner (the roster's plan_owners "
            "with the pack's winning). An owner always plans; a field nobody delivers is written as missing."
        ),
    )

    @model_validator(mode="after")
    def check_owners(self) -> "PlanSettings":
        bad = sorted(set(self.owners) - set(PLAN_FIELDS))
        if bad:
            raise ValueError(f"plan.owners: unknown plan fields {bad}; the fields are {list(PLAN_FIELDS)}")
        builtin = sorted(f for f, a in self.owners.items() if a in BUILTIN_IDS)
        if builtin:
            raise ValueError(f"plan.owners: {builtin} are given to a built-in agent; only experts own plan fields")
        return self

    def fields_of(self, agent_id: str) -> tuple[str, ...]:
        """The plan fields this agent owns, in PLAN_FIELDS order."""
        return tuple(f for f in PLAN_FIELDS if self.owners.get(f) == agent_id)


class PhaseSettings(_Strict):
    """Optional `phases:` section of pack.yaml. Everything has a default; ceilings are hard."""

    max_turns_per_agent: int = Field(
        15, ge=1, le=HARD_MAX_TURNS_PER_AGENT,
        description="Max turns one agent may take in one phase. The chair is exempt: the phase cap bounds it.",
    )
    max_request_depth: int = Field(
        2, ge=1, le=HARD_MAX_REQUEST_DEPTH,
        description="Max depth of questions to the chair: 1 = no nested question, 2 = one agent answering may ask once.",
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
