"""Run single turns by hand, without the server (dev tool for the turn layer).

    # bootstrap a team for sample idea C, then run its intake turn
    uv run python scripts/run_turn.py --pack domain_packs/bentonite --idea sample:C

    # reuse a roster saved with --save-roster (or a run's roster.json) instead of bootstrapping
    uv run python scripts/run_turn.py --pack domain_packs/bentonite --roster roster.json --idea sample:C

    # more turns on an existing run: --run <dir> --agent raw_material --phase screen --step checks
    # (the script saves state.json after its turn; pools and inboxes are restored from it)

The environment is --env (default: the bentonite environment, see push_environment.ENVIRONMENT)
plus the guided pack.yaml from --pack. The prompt is --idea: `sample:A|B|C` (read from
<data>/05_sample_inputs.md), a product profile id such as `P01` (from <data>/01_product_profiles/),
`@path/to/file`, or the text itself. The inputs are read from --data (default `data`), never put
into the environment. --team-notes gives the manager's notes on the team (text or @file);
--attach adds a text file to the prompt (repeatable). The run directory (default
outputs/dev/<run_id>) holds state.json after the turn. Steps that need rules from the
orchestrator (moderate, decide, answer) are better tried through run_idea.py.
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
from tai.bootstrap.pack import (
    Environment,
    PackError,
    assemble_pack,
    build_environment,
    build_pack,
    check_attachments,
    find_leak,
    pack_hash,
    run_files,
)
from tai.inference import create_provider
from tai.orchestrator.phases import PhaseId
from tai.run import RunState, TurnFailed, run_turn

sys.path.insert(0, str(Path(__file__).parent))
from push_environment import ENVIRONMENT, read_environment  # noqa: E402

SAMPLES_FILE = "05_sample_inputs.md"
PROFILES_DIR = "01_product_profiles"


def resolve_idea(arg: str, data: Path) -> tuple[str, str]:
    """(prompt text, its source label) from the --idea argument. The label is recorded in the
    outputs; the agents never see it."""
    if m := re.fullmatch(r"sample:([A-Za-z])", arg):
        letter = m.group(1).upper()
        path = data / SAMPLES_FILE
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        block = re.search(rf"\*\*Idea {letter}\b.*?\n((?:>.*\n?)+)", text)
        if not block:
            raise SystemExit(f"idea {letter} not found in {path}")
        return "\n".join(line.lstrip("> ").rstrip() for line in block.group(1).splitlines()), f"sample:{letter}"
    if re.fullmatch(r"P\d\d", arg, re.IGNORECASE):
        hits = sorted((data / PROFILES_DIR).glob(f"{arg.upper()}*.md"))
        if len(hits) != 1:
            raise SystemExit(f"profile {arg} not found under {data / PROFILES_DIR}")
        return hits[0].read_text(encoding="utf-8"), hits[0].as_posix()
    if arg.startswith("@"):
        return Path(arg[1:]).read_text(encoding="utf-8"), arg[1:]
    return arg, "text"


def text_arg(value: str | None) -> str:
    """A text argument, or a file's contents for `@path`."""
    if not value:
        return ""
    return Path(value[1:]).read_text(encoding="utf-8") if value.startswith("@") else value


def add_input_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--pack", type=Path, help="folder with the guided pack.yaml (e.g. domain_packs/bentonite)")
    ap.add_argument("--env", nargs="+", default=list(ENVIRONMENT), help="environment documents or folders (default: bentonite)")
    ap.add_argument("--data", type=Path, default=Path("data"), help="where sample:X and P01..P09 are read from")
    ap.add_argument("--team-notes", help="the manager's notes on the team: text, or @file")
    ap.add_argument("--attach", type=Path, action="append", default=[], help="a text file attached to the prompt (repeatable)")


def load_inputs(args: argparse.Namespace) -> tuple[Environment, str, str, str, dict[str, str]]:
    """(environment, prompt, source, team notes, attachments) from the arguments. Exits when the
    prompt is part of the environment: the agents would see the input as reference data."""
    try:
        env = build_environment(args.pack.name if args.pack else "environment", read_environment(args.env, args.pack))
    except PackError as e:
        raise SystemExit(f"environment: {e}") from None
    attachments = {p.name: p.read_text(encoding="utf-8") for p in args.attach}
    if problems := check_attachments(attachments):
        raise SystemExit("; ".join(problems))
    idea, source = resolve_idea(args.idea, args.data) if args.idea else ("", "")
    if idea and (leak := find_leak(env.files, idea)):
        raise SystemExit(f"the prompt is part of the environment document {leak}: remove the inputs from --env")
    return env, idea, source, text_arg(args.team_notes), attachments


def load_roster(path: Path) -> Roster:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return Roster.model_validate(doc.get("roster", doc))


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_input_args(ap)
    ap.add_argument("--roster", type=Path, help="reuse a roster (a run's roster.json or --save-roster file)")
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

    env, idea, source, team_notes, attachments = load_inputs(args)
    if args.run:
        state = RunState.load(args.run)
        idea, team_notes = state.idea, state.team_notes
    elif not idea:
        raise SystemExit("--idea is needed for a new run")

    async with create_provider() as provider:
        if args.roster:
            pack = assemble_pack(env, attachments, load_roster(args.roster))
        else:
            print("bootstrapping the team...", flush=True)
            pack = await build_pack(env, idea, team_notes, attachments, provider, BootstrapConfig.from_env())
            if args.save_roster:
                args.save_roster.write_text(pack.roster.model_dump_json(indent=2), encoding="utf-8")

        if args.run:
            run_dir = args.run
            if state.pack_id != pack_hash(run_files(env, attachments)):
                print("warning: the documents changed since this run started", file=sys.stderr)
        else:
            slug = re.sub(r"[^a-z0-9]+", "-", source.rsplit("/", 1)[-1].lower()).strip("-")[:30]
            run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"
            run_dir = args.out / run_id
            state = RunState(
                run_id=run_id, pack_id=pack.pack_id, idea=idea, idea_source=source,
                team_notes=team_notes, attachments=sorted(attachments),
            )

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
