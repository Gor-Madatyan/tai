# tai

How the system works, what the runs show and where to optimise it: [docs/README.md](docs/README.md). This file is the API and configuration reference.

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `OPENROUTER_TIMEOUT` | Read timeout in seconds for one HTTP response (default 600), or `none` to wait indefinitely. Connecting always times out after 10 s. Bootstrap calls rely on it. |
| `TAI_TURN_TIMEOUT` | Hard wall-clock limit in seconds for one model call in a run turn, retries included (default 180). A stalled call fails and the turn tries again. |
| `AGENT_CREATOR_MODEL` | Model that designs the expert team when a pack is pushed. |
| `AGENT_MODEL_PROFILE` | `prod` (default) uses `config/model_catalog.yaml`. `dev` uses `config/model_catalog.dev.yaml` (deepseek everywhere, free Meta model as Critic). `smoke` uses `config/model_catalog.smoke.yaml` (free Meta model only, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog YAML. Wins over `AGENT_MODEL_PROFILE`. Relative to the working directory. |
| `TAI_ROUTER_MODEL` | Decision model on OpenRouter that routes the questions agents ask the chair (default `perplexity/pplx-decider-v1.3:free`). `off`: the chair always routes. |
| `TAI_ROUTER_THRESHOLD` | Minimum top probability for the decision model's choice to be used (default 0.6). Below it, the chair routes. |
| `TAI_RUNS_DIR` | Where the server writes runs (default `outputs/dev/`). |

The model catalog ([config/model_catalog.yaml](config/model_catalog.yaml)) has no fixed schema. Code reads only the ids under `models:`, which become the only models the creator can assign, their `context_tokens` (the chair's and the critic's models need at least 128K) and `max_agents_per_model`. The creator gets the whole file word for word: per-model notes, `rules`, `default_mapping` and `fallback_chain`. You can add notes or rules without changing code.

The server will not start if `AGENT_CREATOR_MODEL` is missing or the catalog cannot be read.

## API

Run the server and open `/docs` for the full OpenAPI schema.

### `PUT /pack`: load a domain pack

The server keeps one active pack in memory. Pushing a pack replaces the old one. The pack does not survive a restart, so the client has to push it again.

The request body is the pack as a flat virtual filesystem:

```json
{
  "name": "bentonite",
  "files": {
    "pack.yaml": "name: bentonite\n...",
    "prompts/expert.md": "You are ..."
  }
}
```

| Field   | Type                     | Rules |
|---------|--------------------------|-------|
| `name`  | string                   | Display name. It does not affect `pack_id`. |
| `files` | object: path -> contents | Each value is the file's full UTF-8 text. It must include `pack.yaml` at the root. |

Path rules (any violation returns `422`):

- relative, with `/` as the separator (no leading `/`, no backslashes)
- no `..` segments
- not empty

Directories are implied by the paths. Binary files are not supported.

#### Bootstrap

Before activation, `AGENT_CREATOR_MODEL` reads every pack file and designs the expert team. For each agent it picks an id, a name, a role, a model from the catalog, `max_tokens`, `reasoning_effort` (low, medium or high) and a self-contained system prompt. The request blocks until this is done, usually 30–90 s.

Code checks the result: the agent count, unique snake_case ids, required roles present, models in the catalog, `max_tokens` at most 32000, prompts that are not too short and name no verdict label, the speaking order, and at least 128K context for the chair's and the critic's models. If a check fails, the errors go back to the creator, up to 3 attempts. An empty or cut-off creator response (its output is capped at 32K tokens) is retried with a new seed. Because reasoning tokens count toward `max_tokens`, code raises any agent's `max_tokens` to a floor for its reasoning effort: 4000 for low, 8000 for medium, 12000 for high. If bootstrap still fails, the request returns `502` and the previous pack stays active. The roster is kept in memory with the pack, so every push runs bootstrap again.

Every team has two built-in agents. Code adds them to `required_roles` even when the pack doesn't list them. A pack can list either one to reword its description, but cannot remove it. Both count toward `max_agents`.

- `chair` runs the process and adds no facts of its own. It writes the structured brief, opens every phase, moderates the debate and the plan after every turn (what each agent is told, who answers a question, whom to skip, when a phase ends), writes the verdict's reasons, changes and positions (code sets the label), and writes the plan summary (code assembles the plan).
- `critic` does not judge the idea itself. It sees every turn and reviews the other agents' outputs for weak assumptions, missing data, unsourced numbers and contradictions, and gives a final opinion on the verdict.

The creator tags every other agent (an *expert*) with the phases it takes part in, and gives the order in which the experts speak in each phase (`order` in the roster). Code checks the counts and the orders and retries on a violation, like any other roster error. Code fixes the phases of `chair` and `critic`. See [Phases](#phases).

`pack.yaml` can have an optional `team:` section. An invalid section returns `422`.

```yaml
team:
  min_agents: 4          # default 4, and at least 4 (chair + critic + 2 debaters)
  max_agents: 7          # default 7, hard cap 12
  required_roles:        # agents that must exist with exactly these ids
    - id: critic
      description: Finds weak assumptions and missing data
    - id: raw_material
      description: Judges whether our clay can meet the product's properties
      phases: [screen, debate, plan]   # optional: pins its phases; chair/critic cannot be pinned
      sources: [data/02_raw_material.md, data/03_equipment/]  # optional: its primary files
  shared_sources: [data/README.md]     # optional: primary files of every agent
  instructions: |        # free-text guidance for the creator
    Prefer an agent dedicated to raw-material quality.
```

Response:

```json
{
  "pack_id": "sha256:…", "name": "bentonite", "files": 2,
  "roster": {
    "creator_model": "…", "team_rationale": "…",
    "agents": [{ "id": "critic", "name": "…", "role": "…", "model": "…", "model_rationale": "…", "max_tokens": 4000, "reasoning_effort": "medium", "system_prompt": "…", "phases": ["screen", "debate", "verdict", "plan"], "sources": [] }],
    "order": { "screen": ["raw_material"], "debate": ["raw_material", "market_pricing"], "plan": ["raw_material"] }
  }
}
```

Agents have no tools. Every agent gets every pack file except `pack.yaml`, once, in the first message of its conversation. `shared_sources` and the agent's own `sources` (exact paths, or directory prefixes ending in `/`) name its **primary files**, its own area. A pattern that matches no file returns `422`. The resolved paths appear as `sources` on each agent in the roster.

`pack_id` is the SHA-256 of `files` serialised as canonical JSON (sorted keys, no whitespace). The same files always give the same id.

Every push runs the creator, and the roster is kept in memory only (it is not saved to disk). The creator is not deterministic, so the experts' prompts and models can differ between pushes. The pack's `team:` section is what keeps the team stable: agent count, required role ids and pinned phases are enforced in code.

#### Pushing a pack

```
uv run python scripts/push_pack.py domain_packs/bentonite --data data [--server URL]
```

The script sends every file in the pack directory, plus the confidential `data/` folder under `data/`. That folder is never stored in the pack or in git.

#### Phases

Every run goes through the same phases, defined in code ([src/tai/orchestrator/phases.py](src/tai/orchestrator/phases.py)):

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

| Phase | Members | Steps | Exit / skip | Writes |
|-------|---------|-------|-------------|--------|
| `intake`  | chair | normalize the raw idea into a brief | always to screen | |
| `screen`  | chair + 1–2 tagged experts + critic | chair opens -> checks in order -> critic reviews (confirms or rejects each fail) | a confirmed fail skips the debate (code fixes not_valid) | |
| `debate`  | chair + ≥2 tagged experts + critic | chair opens -> up to `max_rounds` passes over the experts in order, the chair moderating after every turn | the chair ends it when no blocking issue is open, or a cap does | |
| `verdict` | chair + critic (+ debate experts for the final question) | critic's final opinion -> chair's final question -> experts answer -> code sets the label -> chair writes reasons, changes, positions | not_valid ends the run | `verdict.json` |
| `plan`    | chair + ≥1 tagged expert + critic | chair opens -> each planner fills its plan fields, in order (moderated) -> critic review -> revise (×`max_revisions`) -> critic re-review -> chair summary; code assembles | | `plan.json` |

Agents speak one at a time, except the screen checks and the answers to the chair's final question, which are independent and run at the same time. Experts know only the chair: they ask it questions (`ask_chair`), and it routes each question to the agent best placed to answer, with the decision model above the threshold. Verdict labels are the brief's: `valid`, `valid_with_changes` and `not_valid`. There are no votes, and the chair does not choose the label either: **code sets it from the issue list**, so the same record always gives the same verdict.

- `not_valid`: a confirmed screen fail, or a blocking issue marked `infeasible` (its cited facts show no change can fix it).
- `valid_with_changes`: a blocking issue still stands that a change, test, quote or figure could settle.
- `valid`: no blocking issue stands.

Missing data is a `data_gap`, never `infeasible`. The chair then writes the reasons, the changes needed (typed: lab test, supplier quote, ...) and every debate expert's final position. Code checks that the reasons and changes cover the standing issues, and that their texts are plain: no verdict words, ids, hedging or uncited figures. See [docs/speaking-model.md](docs/speaking-model.md) and [docs/turn-layer.md](docs/turn-layer.md#checking-a-reply).

The caps live in an optional `phases:` section of `pack.yaml`. Code has defaults and hard ceilings. An invalid section returns `422`.

```yaml
phases:
  max_turns_per_agent: 15  # per agent per phase (the chair is exempt), default 15, ceiling 30
  max_request_depth: 2     # questions to the chair: 1 = no nested question; default 2, ceiling 3
  intake:  { max_turns: 2 }                     # ceiling 10
  screen:  { max_turns: 8, parallel: true }     # ceiling 20; false runs the checks one by one
  debate:  { max_rounds: 3, max_turns: 150 }    # passes ceiling 5, turns ceiling 250
  verdict: { max_turns: 12 }                    # ceiling 20
  plan:
    max_revisions: 1                            # ceiling 2
    max_turns: 100                              # ceiling 200
    owners:                                     # plan field -> the expert that fills it
      process_steps: process_equipment
      capex: unit_economics                     # ... one entry per field you want filled
```

Phase caps count every turn, the chair's moderation turns included.

`plan.owners` gives each plan field to one expert. The fields are `process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `cost_per_unit`, `capex` and `payback_months`. An owner always takes part in the plan phase. A field without an owner is written as `missing`. When you add an expert that should plan, give it fields here. The bentonite pack's mapping is in [domain_packs/bentonite/pack.yaml](domain_packs/bentonite/pack.yaml).

### Runs: `POST /runs` and `GET /runs/{run_id}`

`POST /runs` with `{"idea": "...", "idea_source": "data/01_product_profiles/P01_face_clay_mask.md"}` (and an optional `input_id`) starts a run of the active pack and returns `202` with a `run_id` at once. A run takes several minutes. It keeps the pack it started with, so a later `PUT /pack` does not change it. `GET /runs/{run_id}` returns the status (`running`, `done` or `failed`), the current phase, the turn count, the last turn, the number of questions, events (skipped turns, unanswered questions), the verdict and its method, and, once they are written, the output files (`verdict.json`, `plan.json`, `agent_log.jsonl` as a list of lines, `brief.md` as text). A run keeps its state in memory and writes `state.json` only when it ends, so `GET` reads a running run from memory and a finished one from disk. Runs are written to `TAI_RUNS_DIR` (default `outputs/dev/`, which is gitignored). Without a pack loaded, `POST /runs` returns `404`.

The orchestrator ([src/tai/run/orchestrator.py](src/tai/run/orchestrator.py)) runs the phases in order: intake, screen, then debate or (after a confirmed screen fail) straight to verdict, then plan unless the verdict is `not_valid`. One agent speaks at a time. A chair turn that fails fails the run. An expert or critic turn that fails or hits a cap is logged and skipped. See [docs/run-lifecycle.md](docs/run-lifecycle.md).

A run writes the brief's four files, all built by code from the run state:

- **`verdict.json`**: `input_id`, `verdict`, `reasons` (each `{effect, finding, numbers}`), `blocking_issues`, `changes_needed` (each `{type, action, issue_ids, numbers}`), `agents`, `rounds`. It also has `method` (`chair` or `screen_fail`), `positions`, `minor_issues`, `missing_data`, `screen_fails`, `critic_final_opinion` and `final_question`.
- **`plan.json`** (none for `not_valid`): `process_steps`, `equipment` (with capacity), `capacity_target` (with why), `packaging` (form, pack size, allowed claims with their conditions, claims to avoid with why), `finance` (cost and price per unit, competitor prices or the gap when the data has none, CAPEX, payback months; a figure the data lacks is a labelled assumption with its basis: cited numbers, or general industry knowledge stated as such), `quality_checks`, and `fields_not_delivered`.
- **`agent_log.jsonl`**: one line per message: time, agent, to, message, cites.
- **`brief.md`**: one page for a manager (at most 500 words; the full lists stay in the JSON files).

Every number is an object `{id, label, value, unit, kind, source}`, plus `how` (inference), `why` (assumption) or `what_would_resolve_it` (missing). Before a file is written, code refuses any JSON number outside such an object. A `fact` must name the pack file it is read from. See [docs/run-lifecycle.md](docs/run-lifecycle.md#outputs).

From the command line:

```
uv run python scripts/run_idea.py domain_packs/bentonite --data data --idea sample:C                 # bootstrap, then run
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster roster.json --idea P01 # reuse a roster
uv run python scripts/run_idea.py domain_packs/bentonite --data data --deliver --idea P01           # a deliverable run: outputs/P01/
```

A dev run writes everything to `outputs/dev/<run_id>/` (gitignored). A deliverable run (`--deliver`) writes the four files to `outputs/<input_id>/`, for example `outputs/P01/` or `outputs/IDEA-B/`. It puts `state.json` and `roster.json` in `outputs/<input_id>/trace/`, which is gitignored because `state.json` quotes the confidential data. The input id is derived from `--idea` (`P01`, `IDEA-B` for `sample:B`, `IDEA` for text) unless `--input-id` sets it. `state.json` is the full record, including every agent's message pool, written once, at the end of the run or when it fails. `roster.json` is the team that ran. The script prints turns, prompt and cached tokens, cost, issues by status, how questions were routed, the reasons and their effects, and how many wording problems were accepted on a last attempt.

#### Single turns

In one turn, one agent speaks once and returns a JSON message: a summary, claims, labelled numbers, issues it opens or updates, at most one question for the chair (`ask_chair`), and a payload for the step, such as `brief`, `screen_check` or `position`. The chair's turns carry only a payload (an opening, a moderation, a decision...). Code checks the message against the run state, gives numbers ledger ids (`t003.n1`) and issues ids (`I2`), and appends the turn to the agent's message pool. To run one turn by hand (the script saves `state.json` after the turn):

```
uv run python scripts/run_turn.py domain_packs/bentonite --data data --save-roster roster.json --idea sample:C
uv run python scripts/run_turn.py domain_packs/bentonite --data data --roster roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks
```

`--idea` takes `sample:A|B|C`, a profile id (`P01`), `@file` or text. `--roster` reuses a saved roster so you don't bootstrap again; it is a dev convenience, and the server still keeps rosters in memory only. A roster saved for an older process contract is refused ("bootstrap a new roster"); see [docs/bootstrap.md](docs/bootstrap.md).

### Tests

`uv run pytest` runs offline checks of the orchestrator (order, moderation, questions and routing, skipping, caps, the verdict rule, pools), the roster checks, the wording and source checks, the four output files and `POST /runs`, with a scripted fake provider and a fake decision model (no API calls).

### `GET /pack`

Returns `pack_id`, `name`, the sorted list of `paths`, a short list of `agents` (`id`, `name`, `model`, `phases`) and the effective phase settings (`phases`) for the active pack. Returns `404` if no pack is loaded.

### `GET /pack/roster`

Returns the full roster of the active pack, including every system prompt. Returns `404` if no pack is loaded.
