"""The environment, a run's input, and the pack a run works with.

The **environment** is what `PUT /environment` stores: text documents (.md, .csv, .txt) that
describe the company and its world (raw material, equipment, market), and, optionally, a guided
`pack.yaml` at the root whose `team:` and `phases:` sections constrain the team and the phases.
Pushing it calls no model. It must not hold the inputs to be judged: a run whose prompt is found
inside an environment document is refused (`find_leak`).

A **run's input** is the manager's prompt (the idea, in prose), optional notes on the team (prose)
and optional text attachments. Every run bootstraps its own team, because the team depends on
what is asked: `build_pack` runs the agent creator on the environment, the attachments, the
prompt and the notes, then `assemble_pack` returns the **Pack** the run uses: the documents
(environment plus attachments under `attachments/`), the settings, and the roster. Every agent
gets every document in its first message (see tai.run.context); `sources` names its own area.
"""

import hashlib
import json
import re
from pathlib import PurePosixPath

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

PACK_ENTRY = "pack.yaml"  # the optional guided pack, at the environment's root
TEXT_SUFFIXES = (".md", ".csv", ".txt")  # the only documents an environment or a run accepts
ATTACHMENTS_DIR = "attachments/"  # where a run's attachments sit among its documents


class Environment(BaseModel):
    """The documents every run is judged against, and the guided pack's settings if any."""

    environment_id: str  # SHA-256 of the files (see pack_hash); the name is not part of it
    name: str
    files: dict[str, str]
    team: TeamHints  # from pack.yaml `team:`; defaults when there is no pack.yaml
    phases: PhaseSettings  # from pack.yaml `phases:`; defaults when there is no pack.yaml

    @property
    def guided(self) -> bool:
        return PACK_ENTRY in self.files


class Pack(BaseModel):
    """What one run works with: its documents, the settings and the team bootstrapped for it."""

    pack_id: str  # SHA-256 of `files`: the environment's and the run's attachments
    name: str
    files: dict[str, str]
    team: TeamHints
    phases: PhaseSettings
    roster: Roster  # generated at bootstrap; not part of pack_id


class PackError(ValueError):
    """The environment or a run's input is invalid (a bad path or file type, a bad pack.yaml, a
    source pattern that matches nothing, a roster that does not fit)."""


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


def path_error(path: str) -> str | None:
    """Why `path` cannot name a document (None: it can). Paths are relative, use `/`, have no `..`,
    and end in one of TEXT_SUFFIXES."""
    p = PurePosixPath(path)
    if not path or p.is_absolute() or ".." in p.parts or "\\" in path or not p.parts:
        return f"unsafe path: {path!r}"
    if not path.lower().endswith(TEXT_SUFFIXES):
        return f"{path!r}: only text documents are accepted ({', '.join(TEXT_SUFFIXES)})"
    return None


def parse_pack(files: dict[str, str]) -> tuple[TeamHints, PhaseSettings]:
    """Parse and check the guided pack.yaml against the files; defaults without one. Raises PackError."""
    if PACK_ENTRY not in files:
        return TeamHints(), PhaseSettings()
    try:
        team = parse_team_hints(files[PACK_ENTRY])
        phases = parse_phase_settings(files[PACK_ENTRY])
    except ValueError as e:
        raise PackError(str(e)) from None
    resolve_sources(files, team.shared_sources)
    for patterns in team.role_sources().values():
        resolve_sources(files, patterns)
    return team, phases


def build_environment(name: str, files: dict[str, str]) -> Environment:
    """Check and parse an environment. Raises PackError."""
    problems = [e for path in files if path != PACK_ENTRY and (e := path_error(path))]
    if problems:
        raise PackError("; ".join(problems))
    if not any(p != PACK_ENTRY for p in files):
        raise PackError("the environment has no documents")
    if any(p.startswith(ATTACHMENTS_DIR) for p in files):
        raise PackError(f"`{ATTACHMENTS_DIR}` is reserved for the files attached to a prompt")
    team, phases = parse_pack(files)
    return Environment(environment_id=pack_hash(files), name=name, files=files, team=team, phases=phases)


def check_attachments(attachments: dict[str, str]) -> list[str]:
    """Problems with a run's attachments (name -> text); empty means they are fine."""
    return [e for name in attachments if (e := path_error(name))]


def run_files(env: Environment, attachments: dict[str, str]) -> dict[str, str]:
    """Every document of a run: the environment's, and the attachments under `attachments/`."""
    return env.files | {ATTACHMENTS_DIR + name: text for name, text in attachments.items()}


def _flat(text: str) -> str:
    """Text without quote markers, case or whitespace differences, for find_leak."""
    text = re.sub(r"(?m)^\s*>+\s?", "", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def find_leak(env_files: dict[str, str], prompt: str) -> str | None:
    """The environment document that contains the prompt, or None. A document that holds the
    input would show it to the agents as reference data, with whatever sits next to it (other test
    inputs, notes on what a good answer is), so the evaluation would not be fair."""
    needle = _flat(prompt)
    if not needle:
        return None
    return next((p for p in sorted(env_files) if p != PACK_ENTRY and needle in _flat(env_files[p])), None)


def attach_sources(roster: Roster, files: dict[str, str], team: TeamHints) -> Roster:
    """Set every agent's `sources` (its primary files): shared_sources plus, for a role the pack
    lists with sources, the pack's; otherwise the creator's (none for chair and critic)."""
    own = team.role_sources()
    agents = []
    for a in roster.agents:
        mine = own.get(a.id, [] if a.id in BUILTIN_IDS else a.sources)
        agents.append(a.model_copy(update={"sources": resolve_sources(files, [*team.shared_sources, *mine])}))
    return roster.model_copy(update={"agents": agents})


async def build_pack(
    env: Environment, prompt: str, team_notes: str, attachments: dict[str, str],
    provider: InferenceProvider, config: BootstrapConfig,
) -> Pack:
    """Bootstrap a team for one run and return its pack. Raises PackError, RosterCreationError
    or InferenceError."""
    roster = await create_roster(
        provider, config, run_files(env, attachments), env.team,
        prompt=prompt, team_notes=team_notes, fixed_owners=env.phases.plan.owners,
    )
    return assemble_pack(env, attachments, roster)


def assemble_pack(env: Environment, attachments: dict[str, str], roster: Roster) -> Pack:
    """Build a run's Pack from an existing roster (bootstrapped, or loaded from a file by a dev
    script). A roster made for another process contract is refused: its role prompts describe
    rules that no longer hold. The built-in agents' phases are reset from code. Plan field owners:
    the roster's, with the pack's fixed owners winning."""
    files = run_files(env, attachments)
    if roster.contract != ROSTER_CONTRACT:
        raise PackError(
            f"the roster was made for contract {roster.contract or '(none)'!r}, but this code needs "
            f"{ROSTER_CONTRACT!r}: bootstrap a new roster"
        )
    missing = [b for b in BUILTIN_IDS if b not in {a.id for a in roster.agents}]
    if missing:
        raise PackError(f"roster has no {missing}")
    owner_map = roster.plan_owners | env.phases.plan.owners
    ids = {a.id for a in roster.agents}
    unknown = sorted({o for o in owner_map.values() if o not in ids})
    if unknown:
        raise PackError(f"plan field owners {unknown} are not in the roster")
    owners = set(owner_map.values())

    def fixed(a: AgentSpec) -> AgentSpec:
        if a.id in BUILTIN_IDS:
            return a.model_copy(update={"phases": list(BUILTIN_PHASES[a.id])})
        if a.id in owners and PhaseId.PLAN not in a.phases:  # an owner of plan fields always plans
            return a.model_copy(update={"phases": [*a.phases, PhaseId.PLAN]})
        return a

    roster = roster.model_copy(update={"agents": [fixed(a) for a in roster.agents], "plan_owners": owner_map})
    phases = env.phases.model_copy(
        update={"plan": env.phases.plan.model_copy(update={"owners": owner_map})}
    )
    return Pack(
        pack_id=pack_hash(files),
        name=env.name,
        files=files,
        team=env.team,
        phases=phases,
        roster=attach_sources(roster, files, env.team),
    )
