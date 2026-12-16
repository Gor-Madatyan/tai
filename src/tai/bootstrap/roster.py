"""Team hints (from pack.yaml) and the generated agent roster."""

import re
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tai.orchestrator.phases import BUILTIN_IDS, CHAIR_ID, CRITIC_ID, MIN_TEAM_SIZE, PHASES, TAGGABLE_PHASES, PhaseId

SLUG = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
DEFAULT_MIN_AGENTS = MIN_TEAM_SIZE  # chair + critic + enough experts for the debate
DEFAULT_MAX_AGENTS = 7
HARD_MAX_AGENTS = 12
REASONING_EFFORTS = ("low", "medium", "high")
MIN_MAX_TOKENS = 256
MAX_MAX_TOKENS = 32_000
# Reasoning tokens usually count toward max_tokens, so a high-effort agent with a small budget can
# spend it all thinking and return a cut-off answer. Code raises any lower value to this floor, at
# bootstrap and again at every turn (so older rosters get it too). The run envelope is large: expert
# turns of 4-8K completion tokens are normal, and a cut-off reply costs a whole retry.
MAX_TOKENS_FLOOR_BY_EFFORT = {"low": 4_000, "medium": 8_000, "high": 12_000}

# Built into every team, whatever the pack says. A pack may list `chair` or `critic` itself to
# reword the description; it cannot remove them. Their phases are fixed in code (orchestrator.phases).
CHAIR_DESCRIPTION = (
    "Chair and moderator. Neutral; adds no facts of its own. Turns the raw idea (a full profile "
    "or a short note, any language) into a structured English brief; opens every phase with a "
    "note for each member; after every turn passes each agent what concerns it, assigns issues, "
    "routes the questions agents ask it, and decides who speaks next and when a phase has done its "
    "job; decides the verdict from the record and states each expert's final position; assembles "
    "the plan from the experts' sections, keeping every number's value, unit, kind and source."
)
CRITIC_DESCRIPTION = (
    "Critical reviewer. Does not judge the idea directly; sees every other agent's turn and reviews "
    "them. Finds weak or unstated assumptions, missing data, unsourced or mislabelled numbers "
    "(fact vs inference vs assumption vs missing), contradictions between agents, and "
    "conclusions the evidence does not support. Names which agent each problem comes from, and "
    "gives a final opinion on the verdict at the end of the debate."
)
MIN_BUILTIN_CONTEXT_TOKENS = 128_000  # the chair and the critic read every turn of the run


class RequiredRole(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SLUG.pattern, description="Agent id the roster must contain.")
    description: str = Field(min_length=1, description="What this agent must cover.")
    phases: list[PhaseId] | None = Field(
        None,
        description=(
            "Pin the phases this expert takes part in (screen, debate, plan). Code applies them "
            "over whatever the creator returns. Omit to let the creator tag it. Not allowed for "
            "chair and critic, whose phases are fixed in code."
        ),
    )

    sources: list[str] | None = Field(
        None,
        description=(
            "This agent's primary files (its own area): exact paths, or directory prefixes ending "
            "in `/`. Each must match at least one pack file. Every agent gets every document; these "
            "are named to it as its own. Omit for none (besides shared_sources)."
        ),
    )

    @model_validator(mode="after")
    def check_phases(self) -> "RequiredRole":
        if self.phases is None:
            return self
        if self.id in BUILTIN_IDS:
            raise ValueError(f"`{self.id}` is built in; its phases are fixed in code and cannot be set")
        if not self.phases:
            raise ValueError(f"required role `{self.id}`: `phases` must not be empty (omit it instead)")
        bad = [str(ph) for ph in self.phases if ph not in TAGGABLE_PHASES]
        if bad:
            raise ValueError(
                f"required role `{self.id}`: phases {bad} cannot be assigned; "
                f"experts can only join {[str(ph) for ph in TAGGABLE_PHASES]}"
            )
        self.phases = sorted(set(self.phases), key=[ph.id for ph in PHASES].index)
        return self


class TeamHints(BaseModel):
    """Optional `team:` section of pack.yaml. Everything has a default.

    The `chair` and `critic` roles are always added to `required_roles` if the pack does not list them.
    """

    model_config = ConfigDict(extra="forbid")

    min_agents: int = Field(DEFAULT_MIN_AGENTS, ge=MIN_TEAM_SIZE, le=HARD_MAX_AGENTS)
    max_agents: int = Field(DEFAULT_MAX_AGENTS, ge=MIN_TEAM_SIZE, le=HARD_MAX_AGENTS)
    required_roles: list[RequiredRole] = Field(default_factory=list)
    instructions: str = Field("", description="Free-text guidance passed to the agent creator.")
    shared_sources: list[str] = Field(
        default_factory=list,
        description="Primary files of every agent (same syntax as required_roles[].sources).",
    )

    @model_validator(mode="after")
    def check(self) -> "TeamHints":
        if self.min_agents > self.max_agents:
            raise ValueError("team.min_agents is greater than team.max_agents")
        ids = [r.id for r in self.required_roles]
        for builtin_id, description in ((CHAIR_ID, CHAIR_DESCRIPTION), (CRITIC_ID, CRITIC_DESCRIPTION)):
            if builtin_id not in ids:
                self.required_roles.append(RequiredRole(id=builtin_id, description=description))
                ids.append(builtin_id)
        if len(ids) != len(set(ids)):
            raise ValueError("team.required_roles has duplicate ids")
        if len(ids) > self.max_agents:
            raise ValueError("team.required_roles has more entries than team.max_agents")
        for spec in PHASES:  # pinned roles alone must not already break a phase's upper limit
            if spec.tagging is None or spec.tagging.max is None:
                continue
            pinned = [r.id for r in self.required_roles if r.phases and spec.id in r.phases]
            if len(pinned) > spec.tagging.max:
                raise ValueError(
                    f"team.required_roles pins {len(pinned)} roles into `{spec.id}` ({pinned}); "
                    f"it allows at most {spec.tagging.max}"
                )
        return self

    def role_sources(self) -> dict[str, list[str]]:
        """Required role id -> its own source patterns (shared_sources not included)."""
        return {r.id: list(r.sources) for r in self.required_roles if r.sources}

    def pinned_phases(self) -> dict[str, list[PhaseId]]:
        """Required role id -> phases the pack pinned for it."""
        return {r.id: list(r.phases) for r in self.required_roles if r.phases}


def parse_team_hints(pack_yaml: str) -> TeamHints:
    """Read the `team:` section of pack.yaml. Raises ValueError with a readable message."""
    try:
        doc: Any = yaml.safe_load(pack_yaml)
    except yaml.YAMLError as e:
        raise ValueError(f"pack.yaml is not valid YAML: {e}") from None
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise ValueError("pack.yaml must be a mapping at the top level")
    team = doc.get("team") or {}
    try:
        return TeamHints.model_validate(team)
    except ValidationError as e:
        raise ValueError(f"pack.yaml `team` section is invalid: {e}") from None


class AgentSpec(BaseModel):
    id: str
    name: str
    role: str
    model: str
    model_rationale: str
    max_tokens: int
    reasoning_effort: Literal["low", "medium", "high"]
    system_prompt: str
    # Phases this agent takes part in. The creator tags experts; code sets chair and critic.
    phases: list[PhaseId] = Field(default_factory=list)
    # This agent's primary files (resolved paths), named in its first message. Every agent gets
    # every document; these are its own area. The creator names them; for a role the guided pack
    # lists (`team.required_roles[].sources`), code uses the pack's instead. `shared_sources` are
    # added to every agent's.
    sources: list[str] = Field(default_factory=list)


# The process contract a roster's prompts were written for. Bump it whenever a change to the
# process (labels, statuses, number kinds, plan fields, what may be assumed) makes the role prompts
# of older rosters wrong: assemble_pack refuses a roster made for another contract.
ROSTER_CONTRACT = "2026-12-15.sales-volume"


class Roster(BaseModel):
    """The expert team for one run, designed by AGENT_CREATOR_MODEL at the run's bootstrap from the
    environment, the manager's prompt and the manager's notes on the team."""

    contract: str = ""  # ROSTER_CONTRACT when it was made; empty for rosters older than the field
    creator_model: str
    team_rationale: str
    agents: list[AgentSpec]
    # Speaking order of the experts in each taggable phase, set by the creator. Empty (old
    # rosters): roster order.
    order: dict[PhaseId, list[str]] = Field(default_factory=dict)
    # Plan field -> the expert that fills it. The creator sets every field; a field the guided
    # pack's `phases.plan.owners` names keeps the pack's owner.
    plan_owners: dict[str, str] = Field(default_factory=dict)
    # The manager's team notes the creator did not follow, each with the reason (empty: all
    # followed, or there were none). Returned to the manager with the run.
    team_notes_not_followed: list[str] = Field(default_factory=list)
    # Area of the team guidance (config/team_guidance.md) -> the expert whose scope includes it.
    coverage: dict[str, str] = Field(default_factory=dict)

    def members(self, phase: PhaseId) -> list[AgentSpec]:
        """Agents taking part in `phase`, in roster order."""
        return [a for a in self.agents if phase in a.phases]

    def get(self, agent_id: str) -> AgentSpec:
        for a in self.agents:
            if a.id == agent_id:
                return a
        raise KeyError(agent_id)
