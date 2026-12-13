"""POST /runs starts a run of the active pack on one idea; GET /runs/{id} reports on it.

A run takes minutes, so POST returns at once with a `run_id` and the run goes on in the
background. The run holds its own reference to the pack it started with, so a later
`PUT /pack` cannot change a run in flight. A run keeps its state in memory and writes state.json
only when it ends, so GET reads a run in progress from the in-memory registry
(`app.state.live_runs`) and a finished one from disk.
"""

import asyncio
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from tai.api.deps import Provider
from tai.api.pack import _active
from tai.run import Router, RunFailed, RunState, run_idea
from tai.run.outputs import derive_input_id
from tai.run.state import STATE_FILE

log = logging.getLogger(__name__)
RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9-]+$")


def runs_dir() -> Path:
    """Where runs are written. Defaults to outputs/dev (gitignored); set TAI_RUNS_DIR=outputs for real runs."""
    return Path(os.environ.get("TAI_RUNS_DIR", "outputs/dev"))


class RunIn(BaseModel):
    idea: str = Field(min_length=1, description="The idea: a product profile or a short note, any language.")
    idea_source: str = Field(
        "api",
        description="Where the idea came from, e.g. a pack path such as data/01_product_profiles/P01_face_clay_mask.md. Recorded in the outputs.",
    )
    input_id: str | None = Field(None, description="The brief's input id (P01, IDEA-B, ...). Default: derived from idea_source.")


router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", status_code=202)
async def start_run(body: RunIn, request: Request, provider: Provider) -> dict:
    pack = _active(request)  # this run keeps this pack, whatever is pushed later
    slug = re.sub(r"[^a-z0-9]+", "-", body.idea_source.rsplit("/", 1)[-1].lower()).strip("-")[:30] or "idea"
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"
    run_dir = runs_dir() / run_id
    if run_dir.exists():
        raise HTTPException(409, f"run {run_id} already exists; retry in a second")
    run_dir.mkdir(parents=True)
    (run_dir / "roster.json").write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")
    state = RunState(
        run_id=run_id, pack_id=pack.pack_id, idea=body.idea, idea_source=body.idea_source,
        input_id=body.input_id or derive_input_id(body.idea_source),
        input_ref=body.idea_source if body.idea_source.startswith("data/") else "",
    )
    live: dict[str, RunState] = request.app.state.live_runs
    live[run_id] = state

    async def go() -> None:
        try:
            await run_idea(provider, pack, state, run_dir, router=Router.from_env(provider))
        except RunFailed as e:
            log.warning("run %s failed: %s", run_id, e)
        except Exception:  # run_idea records the failure in state.json
            log.exception("run %s crashed", run_id)
        finally:
            if (run_dir / STATE_FILE).exists():
                live.pop(run_id, None)  # served from disk from now on

    tasks: set[asyncio.Task] = request.app.state.runs
    task = asyncio.create_task(go(), name=f"run-{run_id}")
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return {"run_id": run_id, "status": "running", "pack_id": pack.pack_id}


@router.get("/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, Any]:
    """Progress and, once written, the outputs. A run in progress is read from memory; a
    finished one from its state.json, so runs from before a restart are served too.
    (Async on purpose: it runs on the event loop, so it never reads a state mid-update.)"""
    if not RUN_ID.match(run_id):
        raise HTTPException(404, "no such run")
    run_dir = runs_dir() / run_id
    state = request.app.state.live_runs.get(run_id)
    if state is None:
        if not (run_dir / STATE_FILE).exists():
            raise HTTPException(404, "no such run")
        try:
            state = RunState.load(run_dir)
        except ValidationError:
            raise HTTPException(409, f"run {run_id} was written by an older version of the run state and cannot be read") from None
    last = state.turns[-1] if state.turns else None
    return {
        "run_id": state.run_id,
        "status": state.status,
        "error": state.error,
        "phase": state.phase,
        "turns": len(state.turns),
        "last_turn": None if last is None else {"agent": last.agent, "phase": last.phase, "step": last.step, "status": last.status},
        "verdict": state.verdict_label,
        "verdict_method": state.verdict_method,
        "questions": len(state.questions),
        "events": state.events,
        "outputs": {name: _read_output(run_dir / name) for name in state.outputs},
    }


def _read_output(path: Path) -> Any:
    """A JSON file parsed, agent_log.jsonl as a list of lines, brief.md as text."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return text
