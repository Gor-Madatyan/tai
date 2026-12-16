"""The environment, a run's input, and the pack a run works with.

The **environment** is what `PUT /environment` stores: text documents (.md, .csv, .txt) that
describe the company and its world (raw material, equipment, market). Pushing it calls no model.
It must not hold the inputs to be judged: a run whose prompt is found inside an environment
document is refused (`find_leak`).

A **run's input** is the manager's prompt (the idea, in prose), optional notes on the team (prose)
and optional text attachments. Every run bootstraps its own team, because the team depends on
what is asked: `build_pack` runs the agent creator on the environment, the attachments, the
prompt and the notes, then `assemble_pack` returns the **Pack** the run uses: the documents
(environment plus attachments under `attachments/`), the phase settings (code defaults, with the
roster's plan owners), and the roster. What the team should look like is said in prose, in the
manager's team notes; there is no team configuration file. Every agent gets every document in
its first message (see tai.run.context); `sources` names its own area.
"""

import hashlib
import json
import re
from pathlib import PurePosixPath

from pydantic import BaseModel

from tai.bootstrap.config import BootstrapConfig
from tai.bootstrap.creator import create_roster
from tai.bootstrap.roster import ROSTER_CONTRACT, AgentSpec, Roster
from tai.inference import InferenceProvider
from tai.orchestrator.phases import BUILTIN_IDS, BUILTIN_PHASES, PhaseId, PhaseSettings

TEXT_SUFFIXES = (".md", ".csv", ".txt")  # the only documents an environment or a run accepts
ATTACHMENTS_DIR = "attachments/"  # where a run's attachments sit among its documents


class Environment(BaseModel):
    """The documents every run is judged against."""

    environment_id: str  # SHA-256 of the files (see pack_hash); the name is not part of it
    name: str
    files: dict[str, str]


class Pack(BaseModel):
    """What one run works with: its documents, the settings and the team bootstrapped for it."""

    pack_id: str  # SHA-256 of `files`: the environment's and the run's attachments
    name: str
    files: dict[str, str]
    phases: PhaseSettings  # code defaults, with the roster's plan owners
    roster: Roster  # generated at bootstrap; not part of pack_id


class PackError(ValueError):
    """The environment or a run's input is invalid (a bad path or file type, a source pattern that
    matches nothing, a roster that does not fit)."""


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
            raise PackError(f"source {pat!r} matches no document")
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


def build_environment(name: str, files: dict[str, str]) -> Environment:
    """Check and parse an environment. Raises PackError."""
    problems = [e for path in files if (e := path_error(path))]
    if problems:
        raise PackError("; ".join(problems))
    if not files:
        raise PackError("the environment has no documents")
    if any(p.startswith(ATTACHMENTS_DIR) for p in files):
        raise PackError(f"`{ATTACHMENTS_DIR}` is reserved for the files attached to a prompt")
    return Environment(environment_id=pack_hash(files), name=name, files=files)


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
    return next((p for p in sorted(env_files) if needle in _flat(env_files[p])), None)


def attach_sources(roster: Roster, files: dict[str, str]) -> Roster:
    """Resolve every agent's `sources` (its primary files) to paths: the creator's patterns for
    an expert, none for chair and critic."""
    agents = [
        a.model_copy(update={"sources": [] if a.id in BUILTIN_IDS else resolve_sources(files, a.sources)})
        for a in roster.agents
    ]
    return roster.model_copy(update={"agents": agents})


async def build_pack(
    env: Environment, prompt: str, team_notes: str, attachments: dict[str, str],
    provider: InferenceProvider, config: BootstrapConfig,
) -> Pack:
    """Bootstrap a team for one run and return its pack. Raises PackError, RosterCreationError
    or InferenceError."""
    roster = await create_roster(
        provider, config, run_files(env, attachments), prompt=prompt, team_notes=team_notes,
    )
    return assemble_pack(env, attachments, roster)


def assemble_pack(env: Environment, attachments: dict[str, str], roster: Roster) -> Pack:
    """Build a run's Pack from an existing roster (bootstrapped, or loaded from a file by a dev
    script). A roster made for another process contract is refused: its role prompts describe
    rules that no longer hold. The built-in agents' phases are reset from code. Plan field owners:
    the roster's."""
    files = run_files(env, attachments)
    if roster.contract != ROSTER_CONTRACT:
        raise PackError(
            f"the roster was made for contract {roster.contract or '(none)'!r}, but this code needs "
            f"{ROSTER_CONTRACT!r}: bootstrap a new roster"
        )
    missing = [b for b in BUILTIN_IDS if b not in {a.id for a in roster.agents}]
    if missing:
        raise PackError(f"roster has no {missing}")
    owner_map = dict(roster.plan_owners)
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

    roster = roster.model_copy(update={"agents": [fixed(a) for a in roster.agents]})
    return Pack(
        pack_id=pack_hash(files),
        name=env.name,
        files=files,
        phases=PhaseSettings.model_validate({"plan": {"owners": owner_map}}),
        roster=attach_sources(roster, files),
    )
