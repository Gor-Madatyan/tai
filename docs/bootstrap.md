# Bootstrap: from environment and prompt to roster

Bootstrap designs the team of agents for one run. It is the first step of every run (`POST /runs`, or a CLI run without `--roster`), because the team depends on the prompt. Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) `build_environment` (at `PUT /environment`), then per run `build_pack` → [creator.py](../src/tai/bootstrap/creator.py) `create_roster` → `assemble_pack` → `attach_sources`. Why the inputs are split, and how they are kept apart: [environment-and-prompt.md](environment-and-prompt.md).

## 1. The environment and the team limits

An environment is `dict[path, text]`: text documents (`.md`, `.csv`, `.txt`) only. [scripts/push_environment.py](../scripts/push_environment.py) `read_environment` builds it from the paths given (default: the bentonite environment). Dotfiles and non-text files in a folder are skipped. `environment_id` is the SHA-256 of the canonical JSON of the files. A run's documents are the environment's plus its attachments under `attachments/`; their hash is the run's `pack_id`. A bad path, a non-text file (a `pack.yaml` included), no documents, or a path under `attachments/` is a `PackError`, which the API turns into a 422.

There is no team configuration file. Until 16.12 an optional guided `pack.yaml` at the environment's root could fix the team size, required experts with pinned phases and primary files, shared primary files, the caps and the plan owners; it was removed (see [handoff.md](handoff.md#domain-packs-removed-1612)). Code now fixes only what must hold for every run:

- **Team size**: 4 to 7 agents (`MIN_AGENTS`, `MAX_AGENTS` in [roster.py](../src/tai/bootstrap/roster.py)), chair and critic included.
- **Required agents**: `chair` and `critic` (`BUILTIN_ROLES`), with their phases fixed in code.
- **Caps**: [`PhaseSettings`](../src/tai/orchestrator/phases.py) defaults within hard ceilings (see [run-lifecycle.md](run-lifecycle.md#caps)).

Everything else about the team (which experts, their ids, phases and primary files, the plan owners) is the creator's choice, shaped by the team guidance and the manager's team notes.

**Sources are primary files, not a filter:** every agent gets every document in the first message of its pool (see [turn-layer.md](turn-layer.md#pools-and-the-turn-message)), and its `sources` are named there as its own area. A pattern is an exact path, or a prefix ending in `/`, and must match at least one document.

### The bentonite team notes

The bentonite environment is `data/02_raw_material.md`, `data/03_equipment/` and `data/04_market/`. The inputs (`data/01_product_profiles/`, `data/05_sample_inputs.md`) and `data/README.md`, which describes them, are not part of it. [team_notes/bentonite.md](../team_notes/bentonite.md) is the manager's notes for the bentonite runs, passed with `--team-notes @team_notes/bentonite.md`. In prose, it asks for exactly 7 agents: the chair, the critic and five experts with these ids, phases and primary files, and an owner for every plan field:

| Expert | Phases | Primary files |
|--------|--------|-------------|
| `raw_material` | screen, debate, plan | `data/02_raw_material.md` |
| `process_equipment` | debate, plan | `data/03_equipment/` |
| `regulatory_compliance` | screen, debate, plan | `data/04_market/standards.csv`, `markets.csv` |
| `market_pricing` | debate, plan | `data/04_market/` (includes the largest file, `competitor_products.csv`) |
| `unit_economics` | debate, plan | `line_composition.csv`, `markets.csv` |

It also asks every expert to treat `data/02_raw_material.md` as its own reading, and says what the old pack's `instructions` said: the prompt may be Russian, the agents answer in English, and the data is incomplete on purpose. These are notes, not constraints: the creator follows them where the rules allow and lists any it did not follow in `team_notes_not_followed`, and code no longer enforces the ids, phases, sources or owners. Whether the creator follows them reliably has not been run with real models yet (see [handoff.md](handoff.md)).

## 2. The model catalog

[bootstrap/config.py](../src/tai/bootstrap/config.py) picks the catalog file:

- `AGENT_MODEL_CATALOG`, if set, is used as an explicit path.
- Otherwise `AGENT_MODEL_PROFILE` picks it: `prod` (or unset) → `config/model_catalog.yaml`, and `<name>` → `config/model_catalog.<name>.yaml`.

Code reads only these keys:

- `models:` gives the allowlist. Its keys become the `enum` for `model` in the creator's JSON schema.
- `models.<id>.context_tokens` gives each model's context window. The chair's and the critic's models must state one of at least 128K tokens, because they read every turn of a run.
- `max_agents_per_model:` gives hard caps, which are checked in `validate_roster`.

Everything else (per-model notes, `work_types`, `escalation_to_strongest`, `rules`, `default_mapping`, `fallback_chain`) is **text for the creator only**. The creator gets the whole file word for word, so you can change model guidance without changing code. It also means that rules written there are not enforced unless code enforces them. See [harness-optimization.md](harness-optimization.md#gaps-between-config-docs-and-code).

| Profile | File | Content |
|---------|------|---------|
| prod | [model_catalog.yaml](../config/model_catalog.yaml) | 6 models from deepseek (cheapest) to gpt-6.2-sol (strongest, capped at 2 agents) and gemini-4-hydrogen as the critic |
| dev | [model_catalog.dev.yaml](../config/model_catalog.dev.yaml) | deepseek for everyone, with the free Meta model as the critic |
| smoke | [model_catalog.smoke.yaml](../config/model_catalog.smoke.yaml) | the free Meta model for everyone |

## 2b. The team guidance

[config/team_guidance.md](../config/team_guidance.md) (since 15.12; another path with `AGENT_TEAM_GUIDANCE`) tells the creator how to pick the specialists. It is read at every bootstrap (`BootstrapConfig.from_env` → `TeamGuidance.load`); a bootstrap without it fails. Like the catalog, it is plain text for the creator, given word for word, with one part code reads: the bullets `- **area**: what it covers` under `## Areas every team covers` (`TeamGuidance.areas`, lower case). Today they are raw material, process and equipment, safety and regulation, market and pricing, and unit economics. The rest of the file is advice: start from who uses the product and how; a product people or animals touch, breathe or eat needs safety and regulation most; never put safety and regulation in one agent with market and pricing; an expert the manager's notes ask for is added on top of the areas, never in place of one; the safety expert takes part in the debate, and in the screen when a law or a contaminant limit could stop the idea.

It was added after bench-1512e: for sample B the creator chose a market-access expert and the pet-retail channel expert the notes asked for, and no one examined heavy metals or dust. Edit the file to change the areas; no code change is needed.

## 3. The creator call

`create_roster` makes **one structured-output call** to `AGENT_CREATOR_MODEL` (temperature 0.2, seed 7, `max_tokens` 32 000):

- **System** ([`CREATOR_SYSTEM`](../src/tai/bootstrap/creator.py)):
  - how a run works: one turn at a time; every agent gets all documents once; the chair moderates; experts know only the chair; the critic sees every turn;
  - the phase table, generated from `PHASES` so it cannot drift from the code;
  - the roles of the chair (it moderates, routes, and writes the verdict's reasons and changes around the label code sets) and the critic;
  - how to use the prompt (to decide which areas matter, without judging the idea or quoting its figures in a system prompt);
  - how to treat the manager's notes on the team, and what they cannot change (see [environment-and-prompt.md](environment-and-prompt.md#what-the-manager-cannot-ask-for));
  - how to tag phases and give the speaking `order`, `plan_owners` and each expert's `sources`;
  - how to pick models, including the 128K context the chair and critic need;
  - the token floors per reasoning effort;
  - the rules every system prompt must follow: state the scope explicitly and tell the agent to leave everything else alone; for an expert, **without naming other agents or saying that they exist**; name the agent's primary files; for an expert, say it works with the chair only; label every number; invent no fact or supplier (a figure the data lacks is a labelled assumption with its basis, which may be general industry knowledge stated as such, or missing); contact no one; answer in the requested structure. The prompts should be 150–400 words.
- **User** (`_user_message`): the team guidance (`<team_guidance>`), the catalog text, the team constraints (count, the required `chair` and `critic` with their descriptions, the plan fields), then **every document in full** (environment, attachments), then the manager's prompt and the manager's notes on the team.
- **Schema** (`roster_schema`): `{team_rationale, agents[], order, plan_owners, team_notes_not_followed, coverage}`. `coverage` has one required key per area of the team guidance, each the id of the expert whose scope includes it. Each agent has `id, name, role, model (enum), model_rationale, max_tokens, reasoning_effort (enum), system_prompt, phases (enum), sources`. `order` has one list of expert ids per taggable phase (`screen`, `debate`, `plan`). `plan_owners` has one expert id per plan field.

## 4. Validation and retries

`validate_roster` returns readable errors. These checks are done in code because the schema cannot express them:

- the agent count is within 4 to 7 (`MIN_AGENTS`, `MAX_AGENTS`)
- each agent parses as an `AgentSpec`, has a snake_case id of 2–40 characters, a model from the catalog, `max_tokens` from 256 to 32 000, and a system prompt of at least 50 words that names no verdict label (`valid_with_changes`, `not valid`, `conditional`, ...): code gives the labels and the process rules in every turn, and a prompt that restates them goes stale when the process changes
- `max_agents_per_model` holds, ids are unique, and `chair` and `critic` are present
- phase tags: every expert has at least one phase, screen has 1–2 experts, debate at least 2, and plan at least 1
- `order`: each phase's list holds exactly the experts tagged into it, each once
- the chair's and the critic's models state `context_tokens` of at least 128 000 in the catalog
- `plan_owners`: every plan field has an owner tagged into `plan`
- `sources`: every pattern of an expert matches a document
- `coverage` (`_coverage_errors`): every area of the team guidance names an expert (not the chair or the critic) that takes part in the screen or the debate, and whose `role` or `system_prompt` names the area (a word of it, matched on its first six letters, so "regulatory" names "regulation"). The roster records it as `Roster.coverage`; `run_idea.py` prints it, and `GET /runs/{id}` returns it as `team.coverage`

The retry policy:

| Outcome | What happens |
|---------|--------------|
| `InferenceResponseError` (for example an empty completion) | retry the same conversation with seed + 1 |
| `finish_reason == "length"` | retry fresh with seed + 1 (truncated JSON is useless as feedback) |
| invalid JSON, or validation errors | append the reply and a "fix these problems" message, then retry |
| still failing after 3 attempts | `RosterCreationError`. The run fails with "bootstrap failed: …" (`GET /runs/{id}`: `phase` `bootstrap`) |

## 5. Code fixes after acceptance

- `apply_token_floors` raises `max_tokens` to 4000, 8000 or 12000 for low, medium or high reasoning effort (the turn layer applies the same floor again at every turn, so older rosters get it too). Reasoning tokens count toward `max_tokens`, and a high-effort agent with a small budget returns cut-off JSON.
- `assign_phases`: the chair gets every phase (it opens and moderates them) and the critic gets `[screen, debate, verdict, plan]` (from `BUILTIN_PHASES`). The experts' tags are deduplicated and sorted into phase order. `assemble_pack` resets the built-in phases the same way; a roster without `order` falls back to roster order. `assemble_pack` takes the roster's `plan_owners`, checks that every owner is in the roster (else `PackError`), writes them into the run's `phases.plan.owners` (the rest of `PhaseSettings` stays at the code defaults), and adds the plan phase to an owner not tagged into it: an owner of plan fields always plans.
- **Contract version.** The roster records `contract = ROSTER_CONTRACT` ([roster.py](../src/tai/bootstrap/roster.py)), the version of the process its prompts were written for. `assemble_pack` refuses a roster made for another contract (including every roster older than the field, such as the 13.12 smoke roster) with "bootstrap a new roster". Bump `ROSTER_CONTRACT` whenever a process change makes older role prompts wrong. Current value: `2026-12-15.sales-volume` (the plan has a `sales_volume` field and no `payback_months`: every roster names an owner for the new field, and code works the payback out). Before it: `2026-12-13.merge-duplicates` (the screen critic names issues that state one finding from two screeners, and code merges them). Before it: `2026-12-13.one-record-per-finding` (screen experts report checks only and code opens one issue per failed or unknown check; each issue belongs to one verdict reason). Before it: `2026-12-13.prompt-and-environment` (the creator sees the prompt and returns plan owners and sources; facts from the prompt cite `prompt`), the contract of the `split-1312` runs, which are now refused like the `2026-12-13.money-estimates` roster.
- `attach_sources`: each expert's `sources` (its primary files, the creator's patterns) are resolved to concrete paths. The chair and the critic get none.

## Observed roster (smoke runs)

Every run in `outputs/dev/` used the same roster (`roster.json` has the same hash in every run dir). The creator was `deepseek/deepseek-v4.1-flash-1017`, and every agent ran on `meta/muse-ember-1.1:free`:

| Agent | max_tokens / effort |
|-------|---------------------|
| chair | 6000 / medium |
| critic | 10000 / high |
| raw_material | 8000 / high |
| process_equipment | 6000 / medium |
| regulatory_compliance | 8000 / high |
| market_pricing | 6000 / medium |
| unit_economics | 8000 / high |

This roster predates the speaking model (it has no `order`, and its prompts mention the other agents). The generated system prompts are short: 1.1–1.3K characters (159–200 words), at the low end of the 150–400 words asked for. The first runs of the new model used a new roster, bootstrapped on the smoke profile; it is saved as `roster.json` in each of those run directories (see the run table in [handoff.md](handoff-history.md#what-the-analysis-of-the-runs-found)).
