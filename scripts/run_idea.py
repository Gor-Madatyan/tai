"""Run one idea end to end: intake, screen, debate, verdict, plan. Writes verdict.json (and
plan.json when there is a plan) in the run directory, and state.json once, when the run ends
or fails. Questions are routed by TAI_ROUTER_MODEL (see tai.run.router; `off` = the chair routes).

    # dev run (outputs/dev is gitignored), reusing a saved roster
    uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster /tmp/roster.json --idea sample:C

    # a deliverable run: bootstrap a fresh team, write to outputs/<run_id>/
    uv run python scripts/run_idea.py domain_packs/bentonite --data data --out outputs --idea P01

--idea takes `sample:A|B|C`, `P01`..`P09`, `@path/to/file` or the idea text (see run_turn.py).
--save-roster writes the bootstrapped roster next to the outputs, as roster.json, unless a path is given.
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
from tai.bootstrap.pack import assemble_pack, build_pack, parse_pack
from tai.inference import create_provider
from tai.run import Router, RunFailed, RunState, run_idea

sys.path.insert(0, str(Path(__file__).parent))
from push_pack import read_tree  # noqa: E402
from run_turn import load_roster, resolve_idea  # noqa: E402


def new_run_id(source: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", source.rsplit("/", 1)[-1].lower()).strip("-")[:30]
    return f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pack", type=Path)
    ap.add_argument("--data", type=Path, help="data directory to attach under data/")
    ap.add_argument("--roster", type=Path, help="reuse a roster instead of bootstrapping (dev only)")
    ap.add_argument("--save-roster", type=Path, help="after bootstrapping, also write the roster here")
    ap.add_argument("--idea", required=True, help="sample:A|B|C, P01..P09, @file or text")
    ap.add_argument("--out", type=Path, default=Path("outputs/dev"), help="parent directory for the run")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    files = read_tree(args.pack)
    if args.data:
        files |= read_tree(args.data, "data/")
    idea, source = resolve_idea(args.idea, files)

    async with create_provider() as provider:
        if args.roster:
            team, phases = parse_pack(files)
            pack = assemble_pack(args.pack.name, files, team, phases, load_roster(args.roster))
        else:
            print("bootstrapping the team...", flush=True)
            pack = await build_pack(args.pack.name, files, provider, BootstrapConfig.from_env())
            if args.save_roster:
                args.save_roster.write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")

        run_id = new_run_id(source)
        run_dir = args.out / run_id
        # The roster used, next to the outputs: rosters are not reproducible, so keep the one that ran.
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "roster.json").write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")
        state = RunState(run_id=run_id, pack_id=pack.pack_id, idea=idea, idea_source=source)
        print(f"run {run_id} -> {run_dir}", flush=True)
        try:
            await run_idea(provider, pack, state, run_dir, router=Router.from_env(provider))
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
    by_status = {s: sum(1 for i in state.issues if i.status == s) for s in ("open", "answered", "resolved", "data_gap")}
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
    if (run_dir / "verdict.json").exists():
        v = json.loads((run_dir / "verdict.json").read_text(encoding="utf-8"))
        for r in v["reasons"]:
            print(f"  reason: {r['text']} {[n['id'] for n in r['numbers']]}")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
