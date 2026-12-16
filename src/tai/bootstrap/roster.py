"""The generated agent roster, and the limits the agent creator works within."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from tai.orchestrator.phases import CHAIR_ID, CRITIC_ID, MIN_TEAM_SIZE, PhaseId

SLUG = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
# Team size, chair and critic included. The manager's team notes can ask for a size inside these.
MIN_AGENTS = MIN_TEAM_SIZE  # chair + critic + enough experts for the debate
MAX_AGENTS = 7
REASONING_EFFORTS = ("low", "medium", "high")
MIN_MAX_TOKENS = 256
MAX_MAX_TOKENS = 32_000
# Reasoning tokens usually count toward max_tokens, so a high-effort agent with a small budget can
# spend it all thinking and return a cut-off answer. Code raises any lower value to this floor, at
# bootstrap and again at every turn (so older rosters get it too). The run envelope is large: expert
# turns of 4-8K completion tokens are normal, and a cut-off reply costs a whole retry.
MAX_TOKENS_FLOOR_BY_EFFORT = {"low": 4_000, "medium": 8_000, "high": 12_000}

# Built into every team; the manager's team notes cannot remove them or change their jobs. Their
# phases are fixed in code (orchestrator.phases).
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


# The agents every roster must contain, with what each covers (told to the agent creator).
BUILTIN_ROLES = {CHAIR_ID: CHAIR_DESCRIPTION, CRITIC_ID: CRITIC_DESCRIPTION}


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
    # every document; these are its own area. The creator names them for the experts; chair and
    # critic have none.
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
    # Plan field -> the expert that fills it. The creator sets every field.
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
