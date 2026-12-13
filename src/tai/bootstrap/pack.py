"""A bootstrapped domain pack: its files, parsed settings and the generated roster.

`build_pack` is what a pack push does (the API route and the CLI scripts share it): parse the
`team:` and `phases:` sections, check that every source pattern matches a file, run the agent
creator, then attach each agent's resolved primary files to its spec. Every agent gets every
document in its first message (see tai.run.context); `sources` names its own area.
"""

import hashlib
import json

from pydantic import BaseModel

from tai.bootstrap.config import BootstrapConfig
from tai.bootstrap.creator import create_roster
from tai.bootstrap.roster import ROSTER_CONTRACT, AgentSpec, Roster, TeamHints, parse_team_hints
from tai.inference import InferenceProvider
from tai.orchestrator.phases import (
    BUILTIN_IDS,
    BUILTIN_PHASES,
    PhaseId,
    PhaseSettings,
    parse_phase_settings,
)

PACK_ENTRY = "pack.yaml"


class Pack(BaseModel):
    pack_id: str
    name: str
    files: dict[str, str]
    team: TeamHints
    phases: PhaseSettings
    roster: Roster  # generated at bootstrap; not part of pack_id


class PackError(ValueError):
    """The pack itself is invalid (bad pack.yaml, a source pattern that matches nothing)."""


def pack_hash(files: dict[str, str]) -> str:
    canonical = json.dumps(files, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def resolve_sources(files: dict[str, str], patterns: list[str]) -> list[str]:
    """Pack paths matched by `patterns` (exact paths, or prefixes ending in `/`), sorted, no
    duplicates. Raises PackError for a pattern that matches nothing."""
    out: set[str] = set()
    for pat in patterns:
        hits = [p for p in files if p == pat or (pat.endswith("/") and p.startswith(pat))]
        if not hits:
            raise PackError(f"source {pat!r} matches no file in the pack")
        out.update(hits)
    return sorted(out)


def parse_pack(files: dict[str, str]) -> tuple[TeamHints, PhaseSettings]:
    """Parse and check pack.yaml against the files. Raises PackError."""
    if PACK_ENTRY not in files:
        raise PackError(f"missing required file: {PACK_ENTRY}")
    try:
        team = parse_team_hints(files[PACK_ENTRY])
        phases = parse_phase_settings(files[PACK_ENTRY])
    except ValueError as e:
        raise PackError(str(e)) from None
    resolve_sources(files, team.shared_sources)
    for patterns in team.role_sources().values():
        resolve_sources(files, patterns)
    return team, phases


def attach_sources(roster: Roster, files: dict[str, str], team: TeamHints) -> Roster:
    """Set every agent's `sources` (its primary files): shared_sources plus its own role's sources."""
    own = team.role_sources()
    agents = []
    for a in roster.agents:
        patterns = list(team.shared_sources) + own.get(a.id, [])
        agents.append(a.model_copy(update={"sources": resolve_sources(files, patterns)}))
    return roster.model_copy(update={"agents": agents})


async def build_pack(
    name: str, files: dict[str, str], provider: InferenceProvider, config: BootstrapConfig
) -> Pack:
    """Parse, bootstrap and return a pack. Raises PackError, RosterCreationError or InferenceError."""
    team, phases = parse_pack(files)
    roster = await create_roster(provider, config, files, team)
    return assemble_pack(name, files, team, phases, roster)


def assemble_pack(
    name: str, files: dict[str, str], team: TeamHints, phases: PhaseSettings, roster: Roster
) -> Pack:
    """Build a Pack from an existing roster (e.g. one loaded from a file by a dev script).
    A roster made for another process contract is refused: its role prompts describe rules that
    no longer hold. The built-in agents' phases are reset from code."""
    if roster.contract != ROSTER_CONTRACT:
        raise PackError(
            f"the roster was made for contract {roster.contract or '(none)'!r}, but this code needs "
            f"{ROSTER_CONTRACT!r}: bootstrap a new roster"
        )
    missing = [b for b in BUILTIN_IDS if b not in {a.id for a in roster.agents}]
    if missing:
        raise PackError(f"roster has no {missing}")
    unknown = sorted({o for o in phases.plan.owners.values() if o not in {a.id for a in roster.agents}})
    if unknown:
        raise PackError(f"phases.plan.owners names {unknown}, which are not in the roster")
    owners = set(phases.plan.owners.values())

    def fixed(a: AgentSpec) -> AgentSpec:
        if a.id in BUILTIN_IDS:
            return a.model_copy(update={"phases": list(BUILTIN_PHASES[a.id])})
        if a.id in owners and PhaseId.PLAN not in a.phases:  # an owner of plan fields always plans
            return a.model_copy(update={"phases": [*a.phases, PhaseId.PLAN]})
        return a

    roster = roster.model_copy(update={"agents": [fixed(a) for a in roster.agents]})
    return Pack(
        pack_id=pack_hash(files),
        name=name,
        files=files,
        team=team,
        phases=phases,
        roster=attach_sources(roster, files, team),
    )
