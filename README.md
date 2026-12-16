# tai

How the system works, what the runs show and where to optimise it: [docs/README.md](docs/README.md). This file is the API and configuration reference.

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `OPENROUTER_TIMEOUT` | Read timeout in seconds for one HTTP response (default 600), or `none` to wait indefinitely. Connecting always times out after 10 s. Bootstrap calls rely on it. |
| `TAI_TURN_TIMEOUT` | Hard wall-clock limit in seconds for one model call in a run turn, retries included (default 180). A stalled call fails and the turn tries again. |
| `AGENT_CREATOR_MODEL` | Model that designs the expert team at the start of every run. |
| `AGENT_MODEL_PROFILE` | `prod` (default) uses `config/model_catalog.yaml`. `dev` uses `config/model_catalog.dev.yaml` (deepseek everywhere, free Meta model as Critic). `smoke` uses `config/model_catalog.smoke.yaml` (free Meta model only, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog YAML. Wins over `AGENT_MODEL_PROFILE`. Relative to the working directory. |
| `AGENT_TEAM_GUIDANCE` | Path to the team guidance the creator reads at every bootstrap (default `config/team_guidance.md`). Relative to the working directory. |
| `TAI_ROUTER_MODEL` | Decision model on OpenRouter that routes the questions agents ask the chair (default `perplexity/pplx-decider-v1.3:free`). `off`: the chair always routes. |
| `TAI_ROUTER_THRESHOLD` | Minimum top probability for the decision model's choice to be used (default 0.6). Below it, the chair routes. |
| `TAI_RUNS_DIR` | Where the server writes runs (default `outputs/dev/`). |

The model catalog ([config/model_catalog.yaml](config/model_catalog.yaml)) has no fixed schema. Code reads only the ids under `models:`, which become the only models the creator can assign, their `context_tokens` (the chair's and the critic's models need at least 128K) and `max_agents_per_model`. The creator gets the whole file word for word: per-model notes, `rules`, `default_mapping` and `fallback_chain`. You can add notes or rules without changing code. The team guidance ([config/team_guidance.md](config/team_guidance.md), markdown) tells the creator how to pick the specialists; code reads its `## Areas every team covers` bullets, and the creator must name the expert covering each area (`coverage`), checked in code. Edit it to change the areas, without changing code. See [docs/bootstrap.md](docs/bootstrap.md#2b-the-team-guidance).

The server will not start if `AGENT_CREATOR_MODEL` is missing or the catalog cannot be read.

## API

Run the server and open `/docs` for the full OpenAPI schema.

Two inputs, two endpoints. The **environment** is the company's reference documents: what every idea is judged against. It is pushed once and kept. The **prompt** is what a manager asks: the idea to judge, in prose, with optional notes on the team and optional text attachments. Every run bootstraps its own team from both. People write only text: markdown, and CSV or plain text for data. JSON is only the HTTP envelope. A guided `pack.yaml` is optional. Design and rules: [docs/environment-and-prompt.md](docs/environment-and-prompt.md).

### `PUT /environment`: load the environment

The server keeps one active environment in memory. Pushing one replaces the old one; runs already started keep theirs. It does not survive a restart, so the client pushes it again. No model is called.

```json
{
  "name": "bentonite",
  "files": {
    "data/02_raw_material.md": "# Raw material\n...",
    "data/04_market/markets.csv": "market,size,...\n...",
    "pack.yaml": "team:\n  ..."
  }
}
```

| Field   | Type                     | Rules |
|---------|--------------------------|-------|
| `name`  | string                   | Display name. It does not affect `environment_id`. |
| `files` | object: path -> contents | Each value is the file's full UTF-8 text. Documents end in `.md`, `.csv` or `.txt`. An optional `pack.yaml` at the root makes the setup **guided** (see below). At least one document. |

Path rules (any violation returns `422`): relative, with `/` as the separator (no leading `/`, no backslashes), no `..` segments, not empty, not under `attachments/` (reserved for the files attached to a prompt). Directories are implied by the paths.

Response: `{"environment_id": "sha256:…", "name": "bentonite", "files": 8, "guided": true}`. `environment_id` is the SHA-256 of `files` serialised as canonical JSON (sorted keys, no whitespace).

**The environment must not hold the inputs to be judged.** Product profiles, test ideas, and anything that says what a good answer is would reach every agent as reference data. The server refuses a run whose prompt is found in an environment document (see `POST /runs`).

`GET /environment` returns `environment_id`, `name`, the sorted `paths`, `guided`, the required role ids, the team size bounds and the plan field owners the pack fixes. `404` if none is loaded.

#### Pushing the bentonite environment

```
uv run python scripts/push_environment.py --pack domain_packs/bentonite [--server URL]
```

With no paths, the script sends the bentonite environment: `data/02_raw_material.md`, `data/03_equipment/` and `data/04_market/`, plus the folder's `pack.yaml`. It never sends `data/01_product_profiles/` or `data/05_sample_inputs.md`, which are inputs, or `data/README.md`, which describes the inputs and says that one sample is a trap. Other environments: `push_environment.py notes/clay.md notes/market/` (files or folders, relative paths, sent as given). The `data/` folder is never stored in git.

#### The guided pack (`pack.yaml`, optional)

Without `pack.yaml`, the creator designs the whole team from the documents, the prompt and the manager's notes, within code defaults (4 to 7 agents). With it, the pack author fixes what must hold for every run. An invalid section returns `422`.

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
  shared_sources: [data/02_raw_material.md]  # optional: primary files of every agent
  instructions: |        # free-text guidance for the creator
    Prefer an agent dedicated to raw-material quality.
```

A `sources` pattern (an exact path, or a prefix ending in `/`) that matches no document returns `422`. `pack.yaml` can also set the caps and fix plan field owners (see [Phases](#phases)).

#### Bootstrap (at the start of every run)

`AGENT_CREATOR_MODEL` reads every environment document, `pack.yaml`, the attachments, the prompt and the manager's notes on the team, and designs the team. For each agent it picks an id, a name, a role, a model from the catalog, `max_tokens`, `reasoning_effort` (low, medium or high), a self-contained system prompt, the phases it takes part in and its primary files (`sources`). It also gives the speaking order per phase, the owner of every plan field, and the manager's notes it did not follow, each with the reason. Bootstrap usually takes 30–90 s and is the run's first step.

Code checks the result: the agent count, unique snake_case ids, required roles present, models in the catalog, `max_tokens` at most 32000, prompts that are not too short and name no verdict label, the speaking order, at least 128K context for the chair's and the critic's models, a plan owner tagged into the plan for every field, and `sources` that match documents. If a check fails, the errors go back to the creator, up to 3 attempts. An empty or cut-off creator response (its output is capped at 32K tokens) is retried with a new seed. Because reasoning tokens count toward `max_tokens`, code raises any agent's `max_tokens` to a floor for its reasoning effort: 4000 for low, 8000 for medium, 12000 for high. If bootstrap still fails, the run fails (`status` `failed`, `phase` `bootstrap`, `error` "bootstrap failed: …").

Every team has two built-in agents, added to `required_roles` even when the pack doesn't list them. A pack can list either one to reword its description, but cannot remove it. Both count toward `max_agents`.

- `chair` runs the process and adds no facts of its own. It writes the structured brief, opens every phase, moderates the debate and the plan after every turn (what each agent is told, who answers a question, whom to skip, when a phase ends), writes the verdict's reasons, changes and positions (code sets the label), and writes the plan summary (code assembles the plan).
- `critic` does not judge the idea itself. It sees every turn and reviews the other agents' outputs for weak assumptions, missing data, unsourced numbers and contradictions, and gives a final opinion on the verdict.

The creator tags every other agent (an *expert*) with the phases it takes part in, and gives the order in which the experts speak in each phase (`order` in the roster). Code fixes the phases of `chair` and `critic`. See [Phases](#phases).

Agents have no tools. Every agent gets every document (the environment's and the attachments, not `pack.yaml`), once, in the first message of its conversation. `shared_sources` and the agent's own `sources` name its **primary files**, its own area; for a required role with `sources`, the pack's win over the creator's. The creator is not deterministic, so the team can differ between runs; a guided pack's `team:` section is what keeps it stable.

#### Phases

Every run goes through the same phases, defined in code ([src/tai/orchestrator/phases.py](src/tai/orchestrator/phases.py)):

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

| Phase | Members | Steps | Exit / skip | Writes |
|-------|---------|-------|-------------|--------|
| `intake`  | chair | normalize the raw idea into a brief | always to screen | |
| `screen`  | chair + 1–2 tagged experts + critic | chair opens -> checks in order -> critic reviews (confirms or rejects each fail that would stop the idea) | a confirmed fail skips the debate (code fixes not_valid); a fail a change can meet goes to the debate as a blocking issue | |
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

Each plan field has one expert as owner. The fields are `process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `sales_volume`, `cost_per_unit` and `capex`. There is no payback field: code works the payback out from the price, sales volume, cost and CAPEX, and the planners give those in units that fit together (see below). The creator gives every field an owner tagged into the plan (`plan_owners` in the roster). A field `plan.owners` names in `pack.yaml` keeps the pack's owner. An owner always takes part in the plan phase. A field whose owner delivers nothing is written as `missing`. The bentonite pack fixes every owner: see [domain_packs/bentonite/pack.yaml](domain_packs/bentonite/pack.yaml).

### Runs: `POST /runs` and `GET /runs/{run_id}`

`POST /runs` starts a run on the active environment and returns `202` at once with `run_id`, `status` (`running`), `environment_id` and `pack_id` (the SHA-256 of the run's documents: the environment's plus the attachments).

```json
{
  "prompt": "Can we make clumping cat litter from our clay and sell it in Armenia and Georgia? ...",
  "team_notes": "I want someone who knows pet-retail channels in the Caucasus. No separate regulatory expert.",
  "attachments": { "supplier_quote.csv": "item,price_usd\n..." },
  "source": "sample:B",
  "input_id": "IDEA-B"
}
```

| Field | Rules |
|-------|-------|
| `prompt` | Required. What the manager asks, in prose (markdown), any language: a product profile or a short note. |
| `team_notes` | Optional prose: experts the manager wants, areas to stress, roles to leave out. Only the creator reads them. It follows them within fixed limits and reports every note it did not follow, with the reason. The limits are listed in [docs/environment-and-prompt.md](docs/environment-and-prompt.md#what-the-manager-cannot-ask-for). |
| `attachments` | Optional: file name -> text (`.md`, `.csv`, `.txt`). The agents see them as `attachments/<name>` and may cite them as facts. |
| `source` | Optional label for where the prompt came from (default `api`). Recorded in the outputs; never shown to the agents. |
| `input_id` | Optional brief's input id; default derived from `source` (`P01`, `IDEA-B` for `sample:B`, `IDEA`). |

Without an environment, `POST /runs` returns `404`. A bad attachment name or type returns `422`, and so does a **prompt found inside an environment document**: whitespace, case and `>` quote markers are ignored. The run first bootstraps its team, then runs the phases. A run takes several minutes. It keeps the environment it started with, so a later `PUT /environment` does not change it.

`GET /runs/{run_id}` returns the status (`running`, `done` or `failed`), the error, the phase (`bootstrap` until the team exists), `team` (each agent's id, name, model and phases, `team_notes_not_followed` and `coverage`, the expert covering each area of the team guidance; null before bootstrap ends), the turn count, the last turn, the number of questions, events (skipped turns, unanswered questions), the verdict and its method, and, once they are written, the output files (`verdict.json`, `plan.json`, `agent_log.jsonl` as a list of lines, `brief.md` as text). `GET /runs/{run_id}/roster` returns the run's full team, with every system prompt and the plan owners (`404` before bootstrap ends). A run keeps its state in memory and writes `state.json` only when it ends, so `GET` reads a running run from memory and a finished one from disk. Runs are written to `TAI_RUNS_DIR` (default `outputs/dev/`, which is gitignored), with `roster.json` next to them.

The orchestrator ([src/tai/run/orchestrator.py](src/tai/run/orchestrator.py)) runs the phases in order: intake, screen, then debate or (after a confirmed screen fail) straight to verdict, then plan unless the verdict is `not_valid`. One agent speaks at a time. A chair turn that fails fails the run. An expert or critic turn that fails or hits a cap is logged and skipped. See [docs/run-lifecycle.md](docs/run-lifecycle.md).

A run writes the brief's four files, all built by code from the run state:

- **`verdict.json`**: `input_id`, `verdict`, `reasons` (each `{effect, finding, issue_ids, number_ids}`), `blocking_issues`, `changes_needed` (each `{type, action, issue_ids, number_ids}`), `agents`, `rounds`. It also has `method` (`chair` or `screen_fail`), `positions` (each `{agent, stance, statement, number_ids}`), `minor_issues`, `plan_blocking_issues` (what the plan left blocking), `missing_data`, `screen_fails`, `critic_final_opinion`, `final_question` and `numbers`: every number the file cites, once, as a full `{value, unit, kind, source}` object, then the numbers those name in their sources; everything else cites it by id.
- **`plan.json`** (none for `not_valid`): `process_steps`, `equipment` (with capacity), `capacity_target` (with why; an output per day, week, month or year, worked out from a line's rate rather than copied from it), `packaging` (form, pack size, allowed claims with their conditions, claims to avoid with why), `finance` (price per unit, sales volume, cost per unit, competitor prices or the gap when the data has none, CAPEX, and the payback in months, which code works out as CAPEX / ((price − cost) × sales volume) × 12 and leaves `missing`, saying why, when an input lacks or the units do not fit; a figure the data lacks is a labelled assumption with its basis: cited numbers, or general industry knowledge stated as such; the sales volume is demand, never the capacity target), `quality_checks`, `fields_not_delivered`, and `named_numbers` (the numbers the plan's numbers name in their sources and explanations but that stand nowhere else in it).
- **`agent_log.jsonl`**: one line per message: time, agent, to, message, cites.
- **`brief.md`**: one page for a manager (at most 500 words; the full lists stay in the JSON files). Under the verdict, a line says how far the company is from making the product: the new capabilities it must add (`new_capability` changes), the plan's machines that no document lists, the other work counted by type, and the plan's payback ("not settled" while the plan has an open blocking issue, "not worked out" with the reason when code could not compute it, otherwise with the assumptions it rests on).

Every number is an object `{id, label, value, unit, kind, source}`, plus `how` (inference), `why` (assumption) or `what_would_resolve_it` (missing). Before a file is written, code refuses any JSON number outside such an object. A `fact` must name the document it is read from, or `prompt` for a figure the prompt gives. See [docs/run-lifecycle.md](docs/run-lifecycle.md#outputs).

From the command line:

```
uv run python scripts/run_idea.py --pack domain_packs/bentonite --idea sample:C                 # bootstrap, then run
uv run python scripts/run_idea.py --pack domain_packs/bentonite --roster roster.json --idea P01 # reuse a roster (dev only)
uv run python scripts/run_idea.py --pack domain_packs/bentonite --deliver --idea P01           # a deliverable run: outputs/P01/
uv run python scripts/run_idea.py --pack domain_packs/bentonite --idea @idea.md \
    --team-notes @team.md --attach quote.csv                                                    # notes and an attachment
```

The environment is `--env` (default: the bentonite environment above) plus `--pack`'s `pack.yaml`. `--idea` (`sample:A|B|C`, `P01`..`P09`, `@file` or text) reads the inputs from `--data` (default `data`), never from the environment, and the script stops if the prompt is inside an environment document. Every run bootstraps its own team; `--roster` reuses one, but that team was made for another prompt, so it is for dev only.

A dev run writes everything to `outputs/dev/<run_id>/` (gitignored). A deliverable run (`--deliver`) writes the four files to `outputs/<input_id>/`, for example `outputs/P01/` or `outputs/IDEA-B/`. It puts `state.json` and `roster.json` in `outputs/<input_id>/trace/`, which is gitignored because `state.json` quotes the confidential data. The input id is derived from `--idea` (`P01`, `IDEA-B` for `sample:B`, `IDEA` for text) unless `--input-id` sets it. `state.json` is the full record, including every agent's message pool, written once, at the end of the run or when it fails. `roster.json` is the team that ran. The script prints turns, prompt and cached tokens, cost, issues by status, how questions were routed, the reasons and their effects, and how many wording or soft problems were accepted on a last attempt.

#### Single turns

In one turn, one agent speaks once and returns a JSON message: a summary, claims, labelled numbers, issues it opens or updates, at most one question for the chair (`ask_chair`), and a payload for the step, such as `brief`, `screen_check` or `position`. The chair's turns carry only a payload (an opening, a moderation, a decision...). Code checks the message against the run state, gives numbers ledger ids (`t003.n1`) and issues ids (`I2`), and appends the turn to the agent's message pool. A figure the ledger holds already (the same document row, the manager's figure, or the same value worked out from the same numbers) keeps its first id, and a number with `replaces` corrects an earlier one. An expert's turn lists the numbers and the other areas' issues recorded since its last turn. To run one turn by hand (the script saves `state.json` after the turn):

```
uv run python scripts/run_turn.py --pack domain_packs/bentonite --save-roster roster.json --idea sample:C
uv run python scripts/run_turn.py --pack domain_packs/bentonite --roster roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks
```

`--idea`, `--env`, `--data`, `--team-notes` and `--attach` work as for `run_idea.py`. `--roster` reuses a saved roster so you don't bootstrap again; it is a dev convenience. A roster saved for an older process contract is refused ("bootstrap a new roster"); see [docs/bootstrap.md](docs/bootstrap.md).

### Tests

`uv run pytest` runs offline checks of the orchestrator (order, moderation, questions and routing, skipping, caps, the verdict rule, pools), the roster checks, the wording and source checks, the four output files, the environment and its leak check, and `POST /runs` with its bootstrap, with a scripted fake provider and a fake decision model (no API calls).
