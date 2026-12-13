"""Run single turns by hand, without the server (dev tool for the turn layer).

    # bootstrap a team (about 40 s), then run the intake turn on sample idea C
    uv run python scripts/run_turn.py domain_packs/bentonite --data data --idea sample:C

    # reuse a roster saved by `push_pack.py --out resp.json` instead of bootstrapping again
    uv run python scripts/run_turn.py domain_packs/bentonite --data data --roster resp.json --idea sample:C

    # more turns on an existing run: --run <dir> --agent raw_material --phase screen --step checks
    # (the script saves state.json after its turn; pools and inboxes are restored from it)

--idea takes `sample:A|B|C` (from data/05_sample_inputs.md), a product profile id such as `P01`,
`@path/to/file`, or the idea text itself. The run directory (default outputs/dev/<run_id>) holds
state.json after the turn. A roster loaded with --roster must belong to the same pack. Steps that
need rules from the orchestrator (moderate, decide, answer) are better tried through run_idea.py.
"""

import argparse
import asyncio
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path

from tai.bootstrap import BootstrapConfig, Roster
from tai.bootstrap.pack import assemble_pack, build_pack, pack_hash, parse_pack
from tai.inference import create_provider
from tai.orchestrator.phases import PhaseId
from tai.run import RunState, TurnFailed, run_turn

sys.path.insert(0, str(Path(__file__).parent))
from push_pack import read_tree  # noqa: E402

SAMPLES_FILE = "data/05_sample_inputs.md"
PROFILES_DIR = "data/01_product_profiles/"


def resolve_idea(arg: str, files: dict[str, str]) -> tuple[str, str]:
    """(idea text, idea source) from the --idea argument."""
    if m := re.fullmatch(r"sample:([A-Za-z])", arg):
        letter = m.group(1).upper()
        text = files.get(SAMPLES_FILE, "")
        block = re.search(rf"\*\*Idea {letter}\b.*?\n((?:>.*\n?)+)", text)
        if not block:
            raise SystemExit(f"idea {letter} not found in {SAMPLES_FILE}")
        return "\n".join(line.lstrip("> ").rstrip() for line in block.group(1).splitlines()), f"sample:{letter}"
    if re.fullmatch(r"P\d\d", arg, re.IGNORECASE):
        hits = [p for p in files if p.startswith(PROFILES_DIR + arg.upper())]
        if len(hits) != 1:
            raise SystemExit(f"profile {arg} not found under {PROFILES_DIR}")
        return files[hits[0]], hits[0]
    if arg.startswith("@"):
        return Path(arg[1:]).read_text(encoding="utf-8"), arg[1:]
    return arg, "text"


def input_ref(source: str) -> str:
    """Where the input is in the pack, for facts read from it (RunState.input_ref): a profile's
    path, or the samples file and the idea's name. Empty for text typed by a person."""
    if m := re.fullmatch(r"sample:([A-Z])", source):
        return f"{SAMPLES_FILE}, Idea {m.group(1)}"
    return source if source.startswith("data/") else ""


def load_roster(path: Path) -> Roster:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return Roster.model_validate(doc.get("roster", doc))


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pack", type=Path)
    ap.add_argument("--data", type=Path, help="data directory to attach under data/")
    ap.add_argument("--roster", type=Path, help="reuse a roster (push_pack.py --out file or a bare roster)")
    ap.add_argument("--save-roster", type=Path, help="after bootstrapping, write the roster here")
    ap.add_argument("--idea", help="sample:A|B|C, P01..P09, @file or text (needed for a new run)")
    ap.add_argument("--run", type=Path, help="continue the run in this directory")
    ap.add_argument("--out", type=Path, default=Path("outputs/dev"), help="parent directory for new runs")
    ap.add_argument("--agent", default="chair")
    ap.add_argument("--phase", default="intake", choices=[p.value for p in PhaseId])
    ap.add_argument("--step", default="normalize")
    ap.add_argument("--question", help="question id to answer (with --step answer)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    files = read_tree(args.pack)
    if args.data:
        files |= read_tree(args.data, "data/")
    config = BootstrapConfig.from_env()

    async with create_provider() as provider:
        if args.roster:
            team, phases = parse_pack(files)
            pack = assemble_pack(args.pack.name, files, team, phases, load_roster(args.roster))
        else:
            print("bootstrapping the team...", flush=True)
            pack = await build_pack(args.pack.name, files, provider, config)
            if args.save_roster:
                args.save_roster.write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")

        if args.run:
            run_dir = args.run
            state = RunState.load(run_dir)
            if state.pack_id != pack_hash(files):
                print("warning: the pack files changed since this run started", file=sys.stderr)
        else:
            if not args.idea:
                raise SystemExit("--idea is needed for a new run")
            idea, source = resolve_idea(args.idea, files)
            slug = re.sub(r"[^a-z0-9]+", "-", source.rsplit("/", 1)[-1].lower()).strip("-")[:30]
            run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"
            run_dir = args.out / run_id
            state = RunState(run_id=run_id, pack_id=pack.pack_id, idea=idea, idea_source=source, input_ref=input_ref(source))

        question = state.question(args.question) if args.question else None
        try:
            record = await run_turn(provider, pack, state, args.agent, PhaseId(args.phase), args.step, question=question)
        except TurnFailed as e:
            state.save(run_dir)
            print(f"FAILED: {e}", file=sys.stderr)
            print(f"state: {run_dir}/state.json", file=sys.stderr)
            return 1
        state.save(run_dir)

    print(json.dumps(record.message, ensure_ascii=False, indent=2))
    u = record.usage
    print(
        f"\nt{record.n:03d} {record.agent} {record.phase}/{record.step}: ok after {record.attempts} attempt(s), "
        f"{u.prompt_tokens} ({u.cached_tokens} cached)+{u.completion_tokens} tokens, model {record.answered_by}"
    )
    print(f"state: {run_dir}/state.json")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
