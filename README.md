# tai

tai is an AI team that judges a product idea. You give it one idea in plain prose; a team of LLM agents reads your company's reference documents, debates the idea, and writes four files:

| File | What it is |
|------|------------|
| `verdict.json` | `valid`, `valid_with_changes` or `not_valid`, with reasons, blocking issues and the changes needed |
| `plan.json` | a build plan (none for `not_valid`) |
| `brief.md` | a one-page brief, the thing to read first |
| `agent_log.jsonl` | every message the agents sent |

A run has two inputs: the **reference documents** (the company's standing material, loaded once per server start) and your **prompt** (the idea, with optional notes on the team and text files about this one idea). Every run designs its own team of 4 to 7 agents from both. All model calls go through [OpenRouter](https://openrouter.ai/).

**Every real run costs money** (paid and rate-limited API calls) and takes several minutes. The tests do not (`uv run pytest` is offline).

## 1. Set up

You need an OpenRouter API key and either [Docker](https://www.docker.com/products/docker-desktop/) or [uv](https://docs.astral.sh/uv/) (Python 3.12). The bentonite data pack must be in `data/`. It is confidential and gitignored: never commit it.

```bash
cp .env.example .env     # then put your OPENROUTER_API_KEY in .env
```

## 2. Start the server

**With Docker** (the easiest; `data/` is mounted read-only, runs are written to `./outputs`):

```bash
scripts/run.sh                    # builds the image the first time; scripts/stop.sh stops it
scripts/run.sh --profile smoke    # pick the model profile: dev (default), prod or smoke
scripts/run.sh --build            # rebuild the image after a code change
```

On Windows use `scripts\run.ps1 -Profile smoke` (PowerShell) or `scripts\run.cmd --profile smoke` (cmd).

**Without Docker:**

```bash
uv sync
set -a; source .env; set +a       # load the settings into the shell
uv run uvicorn tai.api.app:app --port 8000
```

## 3. Load the reference documents

The server keeps them in memory, so **do this after every start** (a restart forgets them). Two ways:

- **In the web interface:** open http://localhost:8000/, go to **Reference documents** in the sidebar, choose **Add a folder** (or **Add files**), pick `data/02_raw_material.md`, `data/03_equipment/` and `data/04_market/`, then press **Save changes**. Nothing reaches the server until you save.
- **From a terminal**, which loads the same documents in one command:

```bash
docker compose exec tai python scripts/push_environment.py --name bentonite   # Docker
uv run python scripts/push_environment.py --name bentonite                    # without Docker
```

Load only those three. Never load the things being judged (`data/01_product_profiles/`, `data/05_sample_inputs.md`, `data/README.md`): the evaluation must stay fair, and the server refuses a prompt found inside a document.

## 4. Where to open what

| What | Where |
|------|-------|
| **Web interface** (start here) | http://localhost:8000/ (redirects to `/ui/`) |
| API reference (interactive) | http://localhost:8000/docs |
| A run's files on disk | `outputs/dev/<run_id>/` (`outputs/<input_id>/` for a deliverable run) |
| Server logs (Docker) | `docker compose logs -f tai` |

If you chose another host port with `TAI_PORT` (Docker only), use that instead of 8000.

## 5. Use it

### In the web interface

1. **Reference documents**: check that documents are loaded (the sidebar shows it, with a red border when none are). Add files or a folder, remove what does not belong, then **Save changes**.
2. **New run**: write or load the idea (the manager's prompt, required). Optionally add **context files** (facts about this one idea only, such as a supplier quote) and **notes on the team** (experts you want, areas to stress; [team_notes/general.md](team_notes/general.md) holds general notes for picking any team). Start the run.
3. **Runs** (the sidebar): open your run. While it runs the page shows its phase and a draft verdict, marked unfinished. When the banner says "Run finished", read the **Brief** tab first, then **Verdict**, **Plan**, **Team** (who judged it, and why) and **Log**. A failed run has a **Resubmit** button.

Details of every page: [docs/web.md](docs/web.md).

### From the command line

One idea, end to end, without a server (the idea can be `sample:A`/`B`/`C`, `P01`..`P09` from the data pack, `@file`, or text):

```bash
uv run python scripts/run_idea.py --idea sample:C
uv run python scripts/run_idea.py --idea P01 --team-notes @team_notes/general.md
uv run python scripts/run_idea.py --idea P01 --deliver        # the deliverable: outputs/P01/
```

It prints the cost, the reasons and the coverage at the end. All options: [docs/running.md](docs/running.md).

### Through the HTTP API

```bash
curl -X POST localhost:8000/runs -H 'content-type: application/json' \
     -d '{"prompt": "Can we make cat litter from our clay?", "team_notes": "Include a pet-retail expert."}'
curl localhost:8000/runs                  # every run, newest first
curl localhost:8000/runs/<run_id>         # status, and the output files once written
```

Fields and errors: [docs/api.md](docs/api.md).

## 6. Reading a result

- **Verdict**: `valid` (no blocking issue stands), `valid_with_changes` (the idea can work if the listed `changes_needed` are made), `not_valid` (a confirmed screen failure or an infeasible blocking issue; no plan is written). Code sets the label from the issue list; no model can change it.
- **Numbers** in `verdict.json` and `plan.json` are never bare: each is `{value, unit, kind, source}`, with kind `fact`, `inference`, `assumption` or `missing`. Check the kind before trusting a figure. The web interface shows them as coloured chips.
- A run is finished only when all four files exist. `verdict.json` appears minutes before the plan and the brief, so it is a draft until then.

File details: [docs/outputs.md](docs/outputs.md).

## Settings

The server reads these from the environment (`.env` with Docker or after `source .env`):

| Setting | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | Your OpenRouter key. Required. |
| `AGENT_CREATOR_MODEL` | The model that designs the team at the start of every run. Required. |
| `AGENT_MODEL_PROFILE` | Which models the team uses: `prod` (default), `dev` (cheaper, for development) or `smoke` (a free model, for checking the plumbing). The Docker scripts set it from `--profile` and default to `dev`. |
| `TAI_PORT` | Docker only: the host port (default 8000). Without Docker use `--port`. |

All settings, the editable model catalog and team guidance: [docs/configuration.md](docs/configuration.md). To get an extra expert on a team, ask for it in the team notes (no code change): [docs/adding-an-agent.md](docs/adding-an-agent.md).

## When something goes wrong

| Symptom | Cause and fix |
|---------|---------------|
| Start run is disabled, or `POST /runs` answers 404 | No reference documents are loaded: do step 3 (again after every restart). |
| `.env is missing` | `cp .env.example .env` and fill in the key. |
| `Docker is not running` | Start Docker Desktop and run the script again. |
| The server does not start | `AGENT_CREATOR_MODEL` is missing in `.env`, or the model catalog cannot be read. |
| Prompt refused with 422 | The prompt (or an attachment name or type) is invalid; a prompt that appears inside a reference document is refused. Only `.md`, `.csv` and `.txt` files are accepted. |
| A page shows old behaviour | Two servers can share port 8000 (a container on all interfaces, a local `uvicorn` on `127.0.0.1`). Stop the one you do not use. |
| A run failed or was interrupted | Open it and press **Resubmit**, or `POST /runs/<run_id>/rerun`. |
| Stop everything | `scripts/stop.sh` (Docker; the image and `outputs/` stay), or Ctrl-C for a local server. |

## Tests

```bash
uv run pytest        # offline, with a fake model provider; no API calls, no cost
```

## Repository

```
src/tai/      the engine (inference, orchestrator, bootstrap, run, api)
web/          the web interface (static HTML, CSS and JS), served at /ui/
scripts/      run_idea.py, run_turn.py, push_environment.py; run and stop for Docker (.sh, .ps1, .cmd)
config/       model catalogs per profile, team guidance
team_notes/   general.md: optional general notes for picking any team
tests/        offline tests
docs/         how it works, the handoff, the history
data/         the confidential data pack (gitignored)
outputs/      run outputs (gitignored)
Dockerfile, compose.yaml, .env.example
```

How the system works and where the work stands: [docs/README.md](docs/README.md) (start with [docs/handoff.md](docs/handoff.md)).
