# tai

tai runs a team of LLM agents over one product idea and writes four files:

- `verdict.json`: `valid`, `valid_with_changes` or `not_valid`, with reasons, blocking issues and the changes needed;
- `plan.json`: a build plan (none for `not_valid`);
- `agent_log.jsonl`: every message;
- `brief.md`: a one-page brief.

The engine is generic. A run has two inputs:

- the **environment**: the company's reference documents, pushed once;
- the manager's **prompt**: the idea in prose, with optional team notes and text attachments.

Every run bootstraps its own team of 4 to 7 agents from both. Code runs the process as a state machine and sets the verdict label. All model calls go through OpenRouter.

How the system works: [docs/README.md](docs/README.md). Where the work stands: [docs/handoff.md](docs/handoff.md).

## Quickstart

```bash
uv sync
set -a; source .env; set +a        # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE
uv run pytest                      # offline tests, no API calls

# CLI: bootstrap a team and run one idea on the bentonite environment
uv run python scripts/run_idea.py --idea sample:C

# Server, with the web interface at http://localhost:8000/ui/
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_environment.py --name bentonite
curl -X POST localhost:8000/runs -H 'content-type: application/json' -d '{"prompt": "..."}'
```

The bentonite data pack lives in `data/`. It is confidential and gitignored, so never commit it. The inputs to be judged (`data/01_product_profiles/`, `data/05_sample_inputs.md`, `data/README.md`) never go into the environment.

Or in Docker (needs `.env`; `data/` is mounted read-only, runs land in `./outputs`):

```bash
scripts/run.sh                 # builds the image first if it is missing; scripts/stop.sh stops it
docker compose exec tai python scripts/push_environment.py --name bentonite
```

On Windows use `scripts\run.ps1` / `scripts\stop.ps1` (PowerShell) or `scripts\run.cmd` / `scripts\stop.cmd` (cmd).

- CLI options, dev and deliverable runs, Docker: [docs/running.md](docs/running.md)
- HTTP API: [docs/api.md](docs/api.md)
- Web interface (push the environment, start runs, read the outputs in a browser): [docs/web.md](docs/web.md)

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `AGENT_CREATOR_MODEL` | Model that designs the team at the start of every run. Required. |
| `AGENT_MODEL_PROFILE` | `prod` (default): `config/model_catalog.yaml`. `dev`: `config/model_catalog.dev.yaml` (deepseek, with the paid `meta/muse-ember-1.1` as chair and critic). `smoke`: `config/model_catalog.smoke.yaml` (the free NVIDIA model `nvidia/nemotron-3.5-super-vl:free`, with the paid `meta/muse-ember-1.1` as chair and critic, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog. Takes precedence over `AGENT_MODEL_PROFILE`. |
| `AGENT_TEAM_GUIDANCE` | Path to the team guidance (default `config/team_guidance.md`). |
| `OPENROUTER_TIMEOUT` | Read timeout in seconds for one HTTP response (default 600; `none` waits indefinitely). Bootstrap relies on it. |
| `TAI_TURN_TIMEOUT` | Wall-clock limit in seconds for one model call in a turn, HTTP retries included (default 180). |
| `TAI_ROUTER_MODEL` | Decision model that routes agents' questions (default `perplexity/pplx-decider-v1.3:free`; `off`: the chair always routes). |
| `TAI_ROUTER_THRESHOLD` | Minimum top probability for the router's choice (default 0.6). |
| `TAI_RUNS_DIR` | Where the server writes runs (default `outputs/dev/`). |
| `TAI_WEB_DIR` | The web interface's folder, served at `/ui/` (default `web/`; not served when the folder is missing). |
| `TAI_INFERENCE_PROVIDER` | Provider implementation (default and only value: `openrouter`). |

The server refuses to start if `AGENT_CREATOR_MODEL` is missing or the catalog cannot be read. Relative paths are resolved against the working directory.

Two files can be edited without changing code:

- **The model catalog.** Code reads only the model ids under `models:` (the creator can assign no other model), their `context_tokens` and `max_agents_per_model`. The creator gets the whole file word for word, so notes and rules can be added as plain text. Code does not enforce them.
- **The team guidance.** Code reads the bullets under `## Areas every team covers`, and every roster must name an expert for each area. The rest is advice to the creator.

See [docs/bootstrap.md](docs/bootstrap.md).

## Adding an agent

**An expert needs no code change.** The team is designed per run from the documents, the team guidance and the manager's team notes. To add an expert, ask for it in prose in the team notes (`team_notes` in `POST /runs`, or `--team-notes` on the CLI). Name the role, and optionally an id, its phases (`screen`, `debate`, `plan`), its primary files and the plan fields it should own, for example:

```markdown
I want a pet-retail channel expert, id `retail_channels`, in the debate and the plan.
Its primary files are under `data/04_market/`. Give it the sales volume.
```

The creator adds the expert on top of the areas in the team guidance, never in place of one. It reports every note it did not follow, with the reason, in `team_notes_not_followed` (shown by `GET /runs/{id}` and in `roster.json`). [team_notes/bentonite.md](team_notes/bentonite.md) is a full example that asks for the five usual bentonite experts. The limits are fixed in code:

- 4 to 7 agents, the chair and the critic included;
- screen 1–2 experts, debate at least 2, plan at least 1;
- models from the catalog only.

See [docs/environment-and-prompt.md](docs/environment-and-prompt.md#what-the-manager-cannot-ask-for).

**To make an area mandatory for every team**, add a bullet under `## Areas every team covers` in [config/team_guidance.md](config/team_guidance.md). No code change is needed.

**A new built-in role** (an agent like the chair or the critic, present in every run with a fixed job) needs code:

- its id in `BUILTIN_IDS` and its phases in `PHASES` ([orchestrator/phases.py](src/tai/orchestrator/phases.py));
- its description in `BUILTIN_ROLES` ([bootstrap/roster.py](src/tai/bootstrap/roster.py));
- its steps in `STEPS` ([run/schema.py](src/tai/run/schema.py));
- its turns in the phase runners ([run/orchestrator.py](src/tai/run/orchestrator.py)).

Then bump `ROSTER_CONTRACT`, and raise `MAX_AGENTS` if the team needs the room.

## Repository

```
src/tai/      the engine (inference, orchestrator, bootstrap, run, api)
web/          the web interface (static HTML, CSS and JS), served by the server at /ui/
scripts/      push_environment.py, run_idea.py, run_turn.py; run and stop for Docker (.sh, .ps1, .cmd)
config/       model catalogs per profile, team guidance
team_notes/   bentonite.md: optional team notes for the bentonite runs
tests/        offline tests with a fake provider
docs/         how it works, the handoff, the history
Dockerfile    the server image (no data/, .env or outputs/ inside; see .dockerignore)
compose.yaml  runs the image with .env, data/ (read-only) and outputs/ mounted
outputs/      run outputs (outputs/<input_id>/, outputs/dev/); the whole folder is gitignored
```
