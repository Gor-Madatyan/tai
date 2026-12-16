"""Run one idea end to end: intake, screen, debate, verdict, plan. Writes the brief's files
(verdict.json, plan.json when there is a plan, agent_log.jsonl, brief.md) and, once the run ends
or fails, state.json and the roster used. Questions are routed by TAI_ROUTER_MODEL (see
tai.run.router; `off` = the chair routes).

    # dev run: bootstrap a team for the prompt, everything in outputs/dev/<run_id>/ (gitignored)
    uv run python scripts/run_idea.py --idea sample:C

    # a deliverable run: write outputs/<input_id>/ (e.g. outputs/P01/); state.json and roster.json
    # go to outputs/<input_id>/trace/ (gitignored: they quote the data)
    uv run python scripts/run_idea.py --deliver --idea P01

    # the manager's notes on the team (the bentonite ones ask for the five usual experts)
    uv run python scripts/run_idea.py --team-notes @team_notes/bentonite.md --idea P01

    # other notes on the team, and a file attached to the prompt
    uv run python scripts/run_idea.py --idea @idea.md \\
        --team-notes "I want a food-safety expert on the team" --attach quote.csv

The environment is --env (default: the bentonite environment, without the inputs); the prompt
is --idea: `sample:A|B|C`, `P01`..`P09` (read from --data), `@path/to/file`
or the text (see run_turn.py). Every run bootstraps its own team unless --roster reuses one
(dev only: the team was made for another prompt). --input-id sets the brief's input id (default:
P01 for a profile, IDEA-B for sample B, IDEA for text). --save-roster also writes the
bootstrapped roster to the given path.
"""

import argparse
import asyncio
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path

from tai.bootstrap import BootstrapConfig
from tai.bootstrap.pack import assemble_pack, build_pack
from tai.inference import create_provider
from tai.run import Router, RunFailed, RunState, run_idea

sys.path.insert(0, str(Path(__file__).parent))
from run_turn import add_input_args, load_inputs, load_roster  # noqa: E402

from tai.run.outputs import BRIEF_FILE, LOG_FILE, PLAN_FILE, VERDICT_FILE, derive_input_id  # noqa: E402

TRACE_DIR = "trace"


def new_run_id(source: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", source.rsplit("/", 1)[-1].lower()).strip("-")[:30]
    return f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_input_args(ap)
    ap.add_argument("--roster", type=Path, help="reuse a roster instead of bootstrapping (dev only)")
    ap.add_argument("--save-roster", type=Path, help="after bootstrapping, also write the roster here")
    ap.add_argument("--idea", required=True, help="sample:A|B|C, P01..P09, @file or text")
    ap.add_argument("--input-id", help="the brief's input id (default: derived from --idea)")
    ap.add_argument("--deliver", action="store_true", help="write <out>/<input_id>/ (default out: outputs), trace in trace/")
    ap.add_argument("--out", type=Path, help="parent directory for the run (default outputs/dev, or outputs with --deliver)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    env, idea, source, team_notes, attachments = load_inputs(args)

    async with create_provider() as provider:
        if args.roster:
            pack = assemble_pack(env, attachments, load_roster(args.roster))
        else:
            print("bootstrapping the team...", flush=True)
            pack = await build_pack(env, idea, team_notes, attachments, provider, BootstrapConfig.from_env())
            for area, who in pack.roster.coverage.items():
                print(f"  {area}: {who}")
            for note in pack.roster.team_notes_not_followed:
                print(f"  team note not followed: {note}")
            if args.save_roster:
                args.save_roster.write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")

        run_id = new_run_id(source)
        input_id = args.input_id or derive_input_id(source)
        if args.deliver:
            run_dir = (args.out or Path("outputs")) / input_id
            trace_dir = run_dir / TRACE_DIR
            # A new run replaces the input's folder: no file of an older run may survive next to it.
            for name in (VERDICT_FILE, PLAN_FILE, LOG_FILE, BRIEF_FILE):
                (run_dir / name).unlink(missing_ok=True)
        else:
            run_dir = (args.out or Path("outputs/dev")) / run_id
            trace_dir = run_dir
        # The roster used, next to the state: rosters are not reproducible, so keep the one that ran.
        trace_dir.mkdir(parents=True, exist_ok=True)
        (trace_dir / "roster.json").write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")
        state = RunState(
            run_id=run_id, pack_id=pack.pack_id, idea=idea, idea_source=source, input_id=input_id,
            team_notes=team_notes, attachments=sorted(attachments),
        )
        print(f"run {run_id} ({input_id}) -> {run_dir}", flush=True)
        try:
            await run_idea(provider, pack, state, run_dir, router=Router.from_env(provider), trace_dir=trace_dir)
        except RunFailed as e:
            print(f"RUN FAILED: {e}", file=sys.stderr)
        report(state, run_dir)
    return 0 if state.status == "done" else 1


def report(state: RunState, run_dir: Path) -> None:
    ok = sum(t.status == "ok" for t in state.turns)
    cost = sum(t.usage.cost_usd or 0.0 for t in state.turns)
    prompt = sum(t.usage.prompt_tokens for t in state.turns)
    cached = sum(t.usage.cached_tokens for t in state.turns)
    completion = sum(t.usage.completion_tokens for t in state.turns)
    chair = sum(1 for t in state.turns if t.agent == "chair")
    print(f"\nstatus {state.status}; verdict {state.verdict_label} ({state.verdict_method})")
    print(f"turns {ok} ok / {len(state.turns)} ({chair} by the chair); prompt {prompt} tokens ({cached} cached); completion {completion}; ${cost:.4f}")
    by_status = {s: sum(1 for i in state.issues if i.status == s) for s in ("open", "answered", "resolved", "data_gap", "infeasible")}
    print(f"issues {len(state.issues)} {by_status} ({len(state.open_issues('blocking'))} blocking open)")
    routed = {w: sum(1 for q in state.questions if q.chosen_by == w) for w in ("decider", "chair")}
    print(f"questions {len(state.questions)} (routed by {routed}); skipped {state.skipped}")
    retries = sum(t.attempts - 1 for t in state.turns)
    adjusted = sum(len(t.adjusted) for t in state.turns)
    if state.turns:
        wall = (datetime.fromisoformat(state.turns[-1].finished) - datetime.fromisoformat(state.turns[0].started)).total_seconds()
        print(f"wall time {wall:.0f} s; retries {retries}; slips fixed by code {adjusted}")
    for e in state.events:
        print(f"  event: {e}")
    print(f"outputs: {', '.join(state.outputs) or '(none)'} in {run_dir}")
    warned = sum(len(t.warnings) for t in state.turns)
    if warned:
        print(f"wording or soft problems accepted on a last attempt: {warned}")
    if (run_dir / VERDICT_FILE).exists():
        v = json.loads((run_dir / VERDICT_FILE).read_text(encoding="utf-8"))
        for r in v["reasons"]:
            print(f"  reason ({r['effect']}): {r['finding']} {r['number_ids']}")
        print(f"  changes needed: {len(v['changes_needed'])}; blocking issues: {len(v['blocking_issues'])}")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
