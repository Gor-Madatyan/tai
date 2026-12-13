import hashlib
import json
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from tai.api.deps import Bootstrap, Provider
from tai.bootstrap import Roster, RosterCreationError, TeamHints, create_roster, parse_team_hints
from tai.inference import InferenceError
from tai.orchestrator import PhaseSettings, parse_phase_settings

PACK_ENTRY = "pack.yaml"


class PackIn(BaseModel):
    """A domain pack sent as a virtual filesystem: a flat map from relative path to UTF-8 text.

    The client reads the pack directory and sends every file it wants the server to see.
    Directories are implied by the paths; there are no directory entries and no binary files.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "bentonite",
                    "files": {
                        "pack.yaml": "name: bentonite\n...",
                        "prompts/expert.md": "You are ...",
                    },
                }
            ]
        }
    )

    name: str = Field(description="Human-readable pack name. Not part of `pack_id`.")
    files: dict[str, str] = Field(
        description=(
            f"Relative path -> file contents (UTF-8 text). Must contain `{PACK_ENTRY}` at the root. "
            "Paths use `/` separators and must be relative: no leading `/`, no `..` segments, "
            "no backslashes, not empty."
        )
    )

    @field_validator("files")
    @classmethod
    def check_paths(cls, files: dict[str, str]) -> dict[str, str]:
        if PACK_ENTRY not in files:
            raise ValueError(f"missing required file: {PACK_ENTRY}")
        for path in files:
            p = PurePosixPath(path)
            if p.is_absolute() or ".." in p.parts or not p.parts or "\\" in path:
                raise ValueError(f"unsafe path: {path!r}")
        return files


class Pack(BaseModel):
    pack_id: str
    name: str
    files: dict[str, str]
    team: TeamHints
    phases: PhaseSettings
    roster: Roster  # generated at bootstrap; not part of pack_id


def pack_hash(files: dict[str, str]) -> str:
    canonical = json.dumps(files, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


router = APIRouter(prefix="/pack", tags=["pack"])


@router.put("")
async def load_pack(body: PackIn, request: Request, provider: Provider, config: Bootstrap) -> dict:
    """Bootstrap and activate a pack. AGENT_CREATOR_MODEL reads every file and designs the expert
    team (agents, their models, their system prompts). The call blocks until the roster exists;
    if bootstrap fails, the previous pack stays active.

    `pack_id` is a SHA-256 of the canonical JSON of `files` (keys sorted), so the same files always
    give the same id regardless of `name`. The roster is not part of `pack_id`.
    Every push runs the creator; the roster is kept in memory only. The pack's `team:` section
    (agent count, required roles, pinned phases) constrains what the creator may return.

    Invalid bodies or an invalid `team:` or `phases:` section in pack.yaml get 422; a failed
    bootstrap gets 502."""
    try:
        team = parse_team_hints(body.files[PACK_ENTRY])
        phases = parse_phase_settings(body.files[PACK_ENTRY])
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    try:
        roster = await create_roster(provider, config, body.files, team)
    except (InferenceError, RosterCreationError) as e:
        raise HTTPException(502, f"bootstrap failed: {e}") from None
    pack = Pack(
        pack_id=pack_hash(body.files), name=body.name, files=body.files, team=team, phases=phases, roster=roster
    )
    request.app.state.pack = pack
    return {"pack_id": pack.pack_id, "name": pack.name, "files": len(pack.files), "roster": roster}


def _active(request: Request) -> Pack:
    pack = request.app.state.pack
    if pack is None:
        raise HTTPException(404, "no pack loaded")
    return pack


@router.get("")
def get_pack(request: Request) -> dict:
    pack = _active(request)
    return {
        "pack_id": pack.pack_id,
        "name": pack.name,
        "paths": sorted(pack.files),
        "agents": [{"id": a.id, "name": a.name, "model": a.model, "phases": a.phases} for a in pack.roster.agents],
        "phases": pack.phases,
    }


@router.get("/roster")
def get_roster(request: Request) -> Roster:
    """The full roster of the active pack, including every agent's system prompt."""
    return _active(request).roster
