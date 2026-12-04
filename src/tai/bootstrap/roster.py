"""Team hints (from pack.yaml) and the generated agent roster."""

import re
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

SLUG = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
DEFAULT_MIN_AGENTS = 3
DEFAULT_MAX_AGENTS = 7
HARD_MAX_AGENTS = 12
REASONING_EFFORTS = ("low", "medium", "high")
MIN_MAX_TOKENS = 256
MAX_MAX_TOKENS = 32_000
# Reasoning tokens usually count toward max_tokens, so a high-effort agent with a small budget can
# spend it all thinking and return a cut-off answer. Code raises any lower value to this floor.
MAX_TOKENS_FLOOR_BY_EFFORT = {"low": 1_000, "medium": 2_000, "high": 4_000}

# Built into every team, whatever the pack says. A pack may list `critic` itself to reword the
# description; it cannot remove it.
CRITIC_ID = "critic"
CRITIC_DESCRIPTION = (
    "Critical reviewer. Does not judge the idea directly; reviews the other agents' outputs. "
    "Finds weak or unstated assumptions, missing data, unsourced or mislabelled numbers "
    "(fact vs inference vs assumption vs missing), contradictions between agents, and "
    "conclusions the evidence does not support. Names which agent each problem comes from."
)


class RequiredRole(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SLUG.pattern, description="Agent id the roster must contain.")
    description: str = Field(min_length=1, description="What this agent must cover.")


class TeamHints(BaseModel):
    """Optional `team:` section of pack.yaml. Everything has a default.

    The `critic` role is always added to `required_roles` if the pack does not list it.
    """

    model_config = ConfigDict(extra="forbid")

    min_agents: int = Field(DEFAULT_MIN_AGENTS, ge=1, le=HARD_MAX_AGENTS)
    max_agents: int = Field(DEFAULT_MAX_AGENTS, ge=1, le=HARD_MAX_AGENTS)
    required_roles: list[RequiredRole] = Field(default_factory=list)
    instructions: str = Field("", description="Free-text guidance passed to the agent creator.")

    @model_validator(mode="after")
    def check(self) -> "TeamHints":
        if self.min_agents > self.max_agents:
            raise ValueError("team.min_agents is greater than team.max_agents")
        ids = [r.id for r in self.required_roles]
        if CRITIC_ID not in ids:
            self.required_roles.append(RequiredRole(id=CRITIC_ID, description=CRITIC_DESCRIPTION))
            ids.append(CRITIC_ID)
        if len(ids) != len(set(ids)):
            raise ValueError("team.required_roles has duplicate ids")
        if len(ids) > self.max_agents:
            raise ValueError("team.required_roles has more entries than team.max_agents")
        return self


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


class Roster(BaseModel):
    """The expert team for one pack, designed by AGENT_CREATOR_MODEL at bootstrap."""

    creator_model: str
    team_rationale: str
    agents: list[AgentSpec]
