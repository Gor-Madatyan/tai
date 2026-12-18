# Running the system

Every real run makes paid or rate-limited API calls through OpenRouter, so ask the user before starting one. `uv run pytest` is offline.

```bash
# .env: copy .env.example (tracked, placeholders only) and fill in the key
set -a; source .env; set +a   # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE (smoke | dev | prod)
```

Environment variables: [configuration.md](configuration.md) (the essentials are in the root [README](../README.md#settings)).

## `scripts/run_idea.py`: one idea, end to end

```bash
uv run python scripts/run_idea.py --idea sample:C                                          # bootstrap, then run
uv run python scripts/run_idea.py --idea P01 --deliver                                     # deliverable run: outputs/P01/
uv run python scripts/run_idea.py --idea P01 --team-notes @team_notes/general.md         # the general team notes
uv run python scripts/run_idea.py --idea @idea.md --team-notes @team.md --attach quote.csv # other notes and an attachment
uv run python scripts/run_idea.py --idea P01 --roster roster.json                          # reuse a roster (dev only)
```

| Option | Meaning |
|--------|---------|
| `--idea` | Required. `sample:A`, `sample:B` or `sample:C`, `P01`..`P09`, `@file`, or text. Read from `--data`, never from the environment. |
| `--data` | Where the samples and profiles are read from (default `data`). |
| `--env` | Environment documents or folders (default: the bentonite environment below). |
| `--team-notes` | The manager's notes on the team: text, or `@file`. |
| `--attach` | A text file attached to the prompt (repeatable). |
| `--input-id` | The input id from the brief (default: derived from `--idea`: `P01`, `IDEA-B` for `sample:B`, `IDEA` for text). |
| `--deliver` | Write a deliverable run to `outputs/<input_id>/`. |
| `--out` | Parent directory (default `outputs/dev`, or `outputs` with `--deliver`). |
| `--roster` | Reuse a saved roster instead of bootstrapping. That team was made for another prompt, so this is for dev only. |
| `--save-roster` | After bootstrapping, also write the roster here. |

The script stops if the prompt is inside an environment document. At the end it prints:

- turns, prompt and cached tokens, and cost;
- issues by status and how questions were routed;
- the reasons and their effects;
- the coverage;
- how many wording or soft problems were accepted on a last attempt.

## Dev runs and deliverable runs

| | Dev run | Deliverable run (`--deliver`) |
|---|---|---|
| Where | `outputs/dev/<run_id>/` (`outputs/` is gitignored) | `outputs/<input_id>/`, for example `outputs/P01/` or `outputs/IDEA-B/` |
| Files | the four outputs, `roster.json`, `state.json`, `turns.jsonl` | the four outputs; `roster.json`, `state.json` and `turns.jsonl` in `trace/` (all of `outputs/` is gitignored) |
| Committed | never | the four files; `trace/` never, because `state.json` quotes the confidential data |

A deliverable run first deletes the four files of any earlier run in its directory. Never hand-edit anything in `outputs/`: fix the system and run again. File details: [outputs.md](outputs.md).

## The bentonite environment

The default environment is `data/02_raw_material.md`, `data/03_equipment/` and `data/04_market/` (`ENVIRONMENT` in [push_environment.py](../scripts/push_environment.py)). It never includes the inputs: `data/01_product_profiles/`, `data/05_sample_inputs.md`, or `data/README.md`, which describes them. Optional general team notes for picking a team: [team_notes/general.md](../team_notes/general.md).

## The server

```bash
TAI_RUNS_DIR=outputs/dev/<folder> uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_environment.py --name bentonite [--server URL]   # the documents only
uv run python scripts/push_environment.py notes/clay.md notes/market/       # another environment
curl -X POST localhost:8000/runs -H 'content-type: application/json' -d '{"prompt": "...", "input_id": "P06"}'
curl localhost:8000/runs/<run_id>
```

Open http://localhost:8000/ (it redirects to `/ui/`) for the web interface, which does the same as the commands above in a browser: [web.md](web.md).

`push_environment.py` sends the given files or folders (relative paths, sent as given), or the bentonite environment when none is given. Dotfiles and non-text files in a folder are skipped. API: [api.md](api.md).

## Docker

The run and stop scripts in [scripts/](../scripts/) wrap compose, one per shell:

| Shell | Start | Stop |
| --- | --- | --- |
| sh, bash, zsh (macOS, Linux, WSL, Git Bash) | `scripts/run.sh` | `scripts/stop.sh` |
| PowerShell (Windows, or `pwsh` anywhere) | `scripts\run.ps1` | `scripts\stop.ps1` |
| cmd (Windows) | `scripts\run.cmd` | `scripts\stop.cmd` |

The run script checks that Docker is running and `.env` exists, creates `outputs/`, builds `tai:latest` if the image is missing (or always with `--build`, `-Build` in PowerShell), then runs `docker compose up -d` and prints the URL. `--profile prod|dev|smoke` (`-Profile` in PowerShell) picks the model catalog for this start: the script checks that `config/model_catalog[.NAME].yaml` exists and passes `AGENT_MODEL_PROFILE` to the container, overriding `.env`; without it the scripts use `dev` (the default of the scripts only; the server itself defaults to prod when `AGENT_MODEL_PROFILE` is unset), so a profile in `.env` is ignored by them. It combines with `--build`, e.g. `scripts/run.sh --build --profile dev`. The stop script runs `docker compose down`; the image and `outputs/` stay. They work from any folder. [.gitattributes](../.gitattributes) keeps `.sh` files LF and `.cmd` files CRLF, and `.dockerignore` keeps the scripts out of the image.

The same by hand:

```bash
docker compose up -d --build                                              # server and web interface on http://localhost:8000/
docker compose exec tai python scripts/push_environment.py --name bentonite
docker compose exec tai python scripts/run_idea.py --idea sample:C        # the CLI, inside the container
docker compose logs -f tai
docker compose down
```

- [Dockerfile](../Dockerfile) builds the server with `uv sync --locked --no-dev` and copies `config/`, `web/`, `team_notes/` and `scripts/`. [.dockerignore](../.dockerignore) keeps `data/`, `.env` and `outputs/` out of the image, so the image holds nothing confidential.
- [compose.yaml](../compose.yaml) reads `.env` (required), mounts `./data` read-only at `/app/data` and `./outputs` at `/app/outputs`, so runs land in the host's `outputs/` as without Docker. `AGENT_MODEL_PROFILE` is passed through from the shell when set (the run scripts always set it, `dev` by default) and wins over `.env`. A plain `docker compose up` does not set it, so `.env` decides there. `TAI_PORT` changes the host port (default 8000). The container runs as uid 1000.
- The environment is held in memory, so push it again after every restart of the container.

## `scripts/run_turn.py`: one turn by hand

```bash
uv run python scripts/run_turn.py --save-roster roster.json --idea sample:C
uv run python scripts/run_turn.py --roster roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks
```

The script runs one agent for one step, against a new run or an existing run directory (`--run`), and saves `state.json` after the turn. `--idea`, `--env`, `--data`, `--team-notes` and `--attach` work as for `run_idea.py`. `--question` gives the question id for `--step answer`. A roster saved for an older `ROSTER_CONTRACT` is refused ("bootstrap a new roster"), see [bootstrap.md](bootstrap.md).

## Tests

`uv run pytest` runs the offline tests in [tests/test_orchestrator.py](../tests/test_orchestrator.py), [tests/test_openrouter.py](../tests/test_openrouter.py), [tests/test_api_rerun.py](../tests/test_api_rerun.py) and [tests/test_api_environment.py](../tests/test_api_environment.py) (86 at present). They use a scripted fake provider, which fills every schema with minimal values, and a fake decision model, so no API is called. They cover:

- phase order, moderation, questions and routing, skipping, caps;
- the verdict rule, merges, pools;
- the roster checks, the wording and source checks;
- the money chain and the four output files;
- a cut-off reply with no text being retried with a bigger budget, one effort level lower (or with a reasoning cap at low) and a note, with the end of its reasoning kept;
- a retry after a cut-off keeping the last rejection's problems as a note, and the plan-section slips fixed in code (competitor prices, equipment ids, copied ledger numbers);
- every finished turn being appended to `turns.jsonl`;
- the environment and its leak check, `POST /runs` with its bootstrap, `GET /runs`, resubmitting a run (`POST /runs/{run_id}/rerun`), changing or unloading the environment (`PATCH`/`DELETE /environment`), and the web interface being served.

Per-test scenario functions edit the reply for a given (phase, step, agent). This is the quickest way to see a whole run with no network.
