"""POST /runs starts a run of the active pack on one idea; GET /runs/{id} reports on it.

A run takes minutes, so POST returns at once with a `run_id` and the run goes on in the
background. The run holds its own reference to the pack it started with, so a later
`PUT /pack` cannot change a run in flight. Progress is read from the run's state.json.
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
from pydantic import BaseModel, Field

from tai.api.deps import Provider
from tai.api.pack import _active
from tai.run import RunFailed, RunState, run_idea
from tai.run.state import STATE_FILE

log = logging.getLogger(__name__)
RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9-]+$")


def runs_dir() -> Path:
    """Where runs are written. Defaults to outputs/dev (gitignored); set TAI_RUNS_DIR=outputs for real runs."""
    return Path(os.environ.get("TAI_RUNS_DIR", "outputs/dev"))


class RunIn(BaseModel):
    idea: str = Field(min_length=1, description="The idea: a product profile or a short note, any language.")
    idea_source: str = Field("api", description="Where the idea came from, e.g. a file name. Recorded in the outputs.")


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
    state = RunState(run_id=run_id, pack_id=pack.pack_id, idea=body.idea, idea_source=body.idea_source)
    state.save(run_dir)

    async def go() -> None:
        try:
            await run_idea(provider, pack, state, run_dir)
        except RunFailed as e:
            log.warning("run %s failed: %s", run_id, e)
        except Exception:  # run_idea records the failure in state.json
            log.exception("run %s crashed", run_id)

    tasks: set[asyncio.Task] = request.app.state.runs
    task = asyncio.create_task(go(), name=f"run-{run_id}")
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return {"run_id": run_id, "status": "running", "pack_id": pack.pack_id}


@router.get("/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    """Progress and, once written, the outputs. Reads state.json, so it also serves runs from
    before a restart."""
    if not RUN_ID.match(run_id):
        raise HTTPException(404, "no such run")
    run_dir = runs_dir() / run_id
    if not (run_dir / STATE_FILE).exists():
        raise HTTPException(404, "no such run")
    state = RunState.load(run_dir)
    last = state.turns[-1] if state.turns else None
    return {
        "run_id": state.run_id,
        "status": state.status,
        "error": state.error,
        "phase": state.phase,
        "turns": len(state.turns),
        "last_turn": None if last is None else {"agent": last.agent, "phase": last.phase, "step": last.step, "status": last.status},
        "verdict": state.verdict_label,
        "events": state.events,
        "outputs": {
            name: json.loads((run_dir / name).read_text(encoding="utf-8")) for name in state.outputs
        },
    }
