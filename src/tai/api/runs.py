"""POST /runs starts a run on the manager's prompt; GET /runs/{id} reports on it.

A run takes minutes, so POST returns at once with a `run_id` and the run goes on in the
background. It first bootstraps its own team (the agent creator reads the environment, the
prompt, the manager's notes on the team and the attachments), then runs the phases. The run holds
its own reference to the environment it started with, so a later `PUT /environment` cannot change
a run in flight. A run keeps its state in memory and writes state.json only when it ends, so GET
reads a run in progress from the in-memory registry (`app.state.live_runs`) and a finished one
from disk.

Every run writes what it was given to input.json when it starts, so `POST /runs/{id}/rerun` can
start a failed or interrupted run again on the same inputs without the client sending them again.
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

from tai.api.deps import Bootstrap, Provider
from tai.api.environment import active
from tai.bootstrap import Roster, RosterCreationError
from tai.bootstrap.pack import TEXT_SUFFIXES, PackError, build_pack, check_attachments, find_leak, pack_hash, run_files
from tai.inference import InferenceError
from tai.run import Router, RunFailed, RunState, run_idea
from tai.run.outputs import derive_input_id
from tai.run.state import STATE_FILE

log = logging.getLogger(__name__)
RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9-]+$")
ROSTER_FILE = "roster.json"
INPUT_FILE = "input.json"  # the run's RunIn, attachments included
RERUNNABLE = {"failed", "interrupted"}


def runs_dir() -> Path:
    """Where runs are written. Defaults to outputs/dev (gitignored); set TAI_RUNS_DIR=outputs for real runs."""
    return Path(os.environ.get("TAI_RUNS_DIR", "outputs/dev"))


class RunIn(BaseModel):
    prompt: str = Field(
        min_length=1,
        description="What the manager asks the team to judge, in prose (markdown), any language: a product profile or a short note.",
    )
    team_notes: str = Field(
        "",
        description=(
            "Optional notes on the AI team, in prose: experts the manager wants, areas to stress, roles to leave out. "
            "The agent creator follows them within fixed limits and reports each note it did not follow, with the reason."
        ),
    )
    attachments: dict[str, str] = Field(
        default_factory=dict,
        description=f"Optional text files that come with the prompt: file name -> contents ({', '.join(TEXT_SUFFIXES)}). "
        "The agents see them as `attachments/<name>`.",
    )
    source: str = Field(
        "api",
        description="Where the prompt came from (e.g. a profile's file name). Recorded in the outputs; never shown to the agents.",
    )
    input_id: str | None = Field(None, description="The brief's input id (P01, IDEA-B, ...). Default: derived from `source`.")


router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", status_code=202)
async def start_run(body: RunIn, request: Request, provider: Provider, config: Bootstrap) -> dict:
    """Start a run: bootstrap a team for this prompt, then judge it. Without an environment: 404.
    Bad attachments, or a prompt found inside an environment document (the inputs to judge must
    not be part of the environment): 422. A failed bootstrap fails the run (see GET)."""
    return _start(body, request, provider, config)


@router.post("/{run_id}/rerun", status_code=202)
async def rerun(run_id: str, request: Request, provider: Provider, config: Bootstrap) -> dict:
    """Start a new run on a failed or interrupted run's inputs (from its input.json), against the
    environment active now. Answers like POST /runs, plus `rerun_of`. No such run: 404; a run that
    is running or done, or one from before input.json was written that had attachments: 409."""
    if not RUN_ID.match(run_id):
        raise HTTPException(404, "no such run")
    run_dir = runs_dir() / run_id
    if not run_dir.is_dir() and run_id not in request.app.state.live_runs:
        raise HTTPException(404, "no such run")
    status = _status(run_id, request)
    if status not in RERUNNABLE:
        raise HTTPException(409, f"run {run_id} is {status}; only a failed or interrupted run can be resubmitted")
    if (run_dir / INPUT_FILE).exists():
        body = RunIn.model_validate_json((run_dir / INPUT_FILE).read_text(encoding="utf-8"))
    else:  # a run from before input.json: its state holds everything but the attachments' text
        state = RunState.load(run_dir) if (run_dir / STATE_FILE).exists() else None
        if state is None or state.attachments:
            raise HTTPException(409, f"run {run_id} did not keep its inputs (it predates input.json); start it from the form")
        body = RunIn(prompt=state.idea, team_notes=state.team_notes, source=state.idea_source, input_id=state.input_id or None)
    return _start(body, request, provider, config) | {"rerun_of": run_id}


def _status(run_id: str, request: Request) -> str:
    """running, done, failed, or interrupted (a directory with no state.json and no run in memory)."""
    if (state := request.app.state.live_runs.get(run_id)) is not None:
        return state.status
    path = runs_dir() / run_id
    if not (path / STATE_FILE).exists():
        return "interrupted"
    try:
        return RunState.load(path).status
    except ValidationError:
        return "unreadable"


def _start(body: RunIn, request: Request, provider: Any, config: Any) -> dict:
    env = active(request)  # this run keeps this environment, whatever is pushed later
    problems = check_attachments(body.attachments)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    if leak := find_leak(env.files, body.prompt):
        raise HTTPException(
            422,
            f"the prompt is part of the environment document {leak}: the agents would read it, and anything next "
            "to it, as reference data. Remove the inputs to be judged from the environment",
        )
    slug = re.sub(r"[^a-z0-9]+", "-", body.source.rsplit("/", 1)[-1].lower()).strip("-")[:30] or "idea"
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"
    run_dir = runs_dir() / run_id
    if run_dir.exists():
        raise HTTPException(409, f"run {run_id} already exists; retry in a second")
    run_dir.mkdir(parents=True)
    (run_dir / INPUT_FILE).write_text(body.model_dump_json(indent=2), encoding="utf-8")
    state = RunState(
        run_id=run_id, pack_id=pack_hash(run_files(env, body.attachments)), idea=body.prompt,
        idea_source=body.source, input_id=body.input_id or derive_input_id(body.source),
        team_notes=body.team_notes, attachments=sorted(body.attachments),
    )
    live: dict[str, RunState] = request.app.state.live_runs
    live[run_id] = state

    async def go() -> None:
        try:
            try:
                pack = await build_pack(env, body.prompt, body.team_notes, body.attachments, provider, config)
            except (PackError, InferenceError, RosterCreationError) as e:
                state.status, state.error = "failed", f"bootstrap failed: {e}"
                state.save(run_dir)
                log.warning("run %s: %s", run_id, state.error)
                return
            (run_dir / ROSTER_FILE).write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")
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
    return {"run_id": run_id, "status": "running", "environment_id": env.environment_id, "pack_id": state.pack_id}


@router.get("")
async def list_runs(request: Request) -> list[dict[str, Any]]:
    """Every run in TAI_RUNS_DIR and in memory, newest first: id, status, phase, verdict, input id,
    source and start time. A directory with no state.json and no run in memory was cut short
    (for example by a restart): its status is `interrupted`."""
    live: dict[str, RunState] = request.app.state.live_runs
    root = runs_dir()
    ids = set(live) | ({p.name for p in root.iterdir() if p.is_dir() and RUN_ID.match(p.name)} if root.is_dir() else set())
    out = []
    for run_id in sorted(ids, reverse=True):
        run_dir = root / run_id
        state = live.get(run_id)
        if state is None and (run_dir / STATE_FILE).exists():
            try:
                state = RunState.load(run_dir)
            except ValidationError:
                state = None
        if state is None:
            out.append({"run_id": run_id, "status": "interrupted", "phase": None, "verdict": None,
                        "input_id": None, "source": None, "created": None})
            continue
        out.append({
            "run_id": run_id, "status": state.status,
            "phase": state.phase if (run_dir / ROSTER_FILE).exists() else "bootstrap",
            "verdict": state.verdict_label, "input_id": state.input_id, "source": state.idea_source,
            "created": state.created,
        })
    return out


def _roster(run_dir: Path) -> Roster | None:
    path = run_dir / ROSTER_FILE
    return Roster.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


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
    roster = _roster(run_dir)
    return {
        "run_id": state.run_id,
        "input_id": state.input_id,
        "source": state.idea_source,
        "created": state.created,
        "prompt": state.idea,
        "team_notes": state.team_notes,
        "attachments": state.attachments,
        "status": state.status,
        "error": state.error,
        # "bootstrap" until the team exists (a failed bootstrap stays there)
        "phase": state.phase if roster is not None else "bootstrap",
        "team": None if roster is None else {
            "agents": [{"id": a.id, "name": a.name, "model": a.model, "phases": a.phases} for a in roster.agents],
            "team_notes_not_followed": roster.team_notes_not_followed,
            "coverage": roster.coverage,  # area of the team guidance -> the expert covering it
        },
        "turns": len(state.turns),
        "last_turn": None if last is None else {"agent": last.agent, "phase": last.phase, "step": last.step, "status": last.status},
        "verdict": state.verdict_label,
        "verdict_method": state.verdict_method,
        "questions": len(state.questions),
        "events": state.events,
        "outputs": {name: _read_output(run_dir / name) for name in state.outputs},
    }


@router.get("/{run_id}/roster")
def get_run_roster(run_id: str) -> Roster:
    """The team bootstrapped for this run, with every agent's system prompt and the plan owners."""
    roster = _roster(runs_dir() / run_id) if RUN_ID.match(run_id) else None
    if roster is None:
        raise HTTPException(404, "no such run, or its team is not bootstrapped yet")
    return roster


def _read_output(path: Path) -> Any:
    """A JSON file parsed, agent_log.jsonl as a list of lines, brief.md as text."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return text
