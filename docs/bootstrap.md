# Bootstrap: from environment and prompt to roster

Bootstrap designs the team of agents for one run. It is the first step of every run (`POST /runs`, or a CLI run without `--roster`), because the team depends on the prompt.

Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) `build_environment` (at `PUT /environment`), then per run `build_pack` → [creator.py](../src/tai/bootstrap/creator.py) `create_roster` → `assemble_pack` → `attach_sources`. Why the inputs are split, and how they are kept apart: [environment-and-prompt.md](environment-and-prompt.md).

## 1. The environment and the team limits

An environment is `dict[path, text]`: text documents (`.md`, `.csv`, `.txt`) only.

- [scripts/push_environment.py](../scripts/push_environment.py) `read_environment` builds it from the paths given (default: the bentonite environment). Dotfiles and non-text files in a folder are skipped.
- `environment_id` is the SHA-256 of the canonical JSON of the files. A run's documents are the environment's plus its attachments under `attachments/`; their hash is the run's `pack_id`.
- A bad path, a non-text file (a `pack.yaml` included), no documents, or a path under `attachments/` is a `PackError`, which the API turns into a 422.

There is no team configuration file. Code fixes only what must hold for every run:

- **Team size**: 4 to 7 agents (`MIN_AGENTS`, `MAX_AGENTS` in [roster.py](../src/tai/bootstrap/roster.py)), chair and critic included.
- **Required agents**: `chair` and `critic` (`BUILTIN_ROLES`), with their phases fixed in code.
- **Caps**: [`PhaseSettings`](../src/tai/orchestrator/phases.py) defaults within hard ceilings (see [run-lifecycle.md](run-lifecycle.md#caps)).

Everything else about the team (which experts, their ids, phases and primary files, the plan owners) is the creator's choice, shaped by the team guidance and the manager's team notes.

**Sources are primary files, not a filter.** Every agent gets every document in the first message of its pool (see [turn-layer.md](turn-layer.md#pools-and-the-turn-message)), and its `sources` are named there as its own area. A pattern is an exact path, or a prefix ending in `/`, and must match at least one document.

### The general team notes

The bentonite environment is `data/02_raw_material.md`, `data/03_equipment/` and `data/04_market/`. The inputs (`data/01_product_profiles/`, `data/05_sample_inputs.md`) and `data/README.md`, which describes them, are not part of it.

[team_notes/general.md](../team_notes/general.md) is the manager's notes for picking any team, passed with `--team-notes @team_notes/general.md`. They name no expert and no idea: they tell the creator how to build a team that fits the prompt. In prose, they say to:

- size the team to the idea, add a specialist only for an area the five in the guidance do not cover, and merge close areas when the size is tight;
- give each expert one job, apart from the others, and a system prompt that says what it checks, not only its title;
- choose each expert's primary files by what the environment and attachments hold, naming only files that exist;
- order the experts so that those who build on others' figures (costs, plan, payback) speak after them;
- put in the screen only experts whose area can stop the idea outright, and everyone useful in the debate;
- give every plan field to the expert whose area it is, one owner per field;
- say in `team_rationale` why the team fits, and report any note not followed.

They also describe the data: one company with one raw material, whose properties every expert reads; data incomplete on purpose (missing machine prices, properties and market figures), which experts must say instead of guessing; and prompts in Russian or English that may contradict themselves, which experts name and answer in English.

These are notes, not constraints. The creator follows them where the rules allow and lists any it did not follow in `team_notes_not_followed`; code does not enforce them. They fix no ids, so the team can still differ between runs. Whether the creator follows them reliably has not been run with a real model yet (see [handoff.md](handoff.md)).

## 2. The model catalog

[bootstrap/config.py](../src/tai/bootstrap/config.py) picks the catalog file:

- `AGENT_MODEL_CATALOG`, if set, is used as an explicit path.
- Otherwise `AGENT_MODEL_PROFILE` picks it: `prod` (or unset) → `config/model_catalog.yaml`, and `<name>` → `config/model_catalog.<name>.yaml`.

Code reads only these keys:

- `models:` gives the allowlist. Its keys become the `enum` for `model` in the creator's JSON schema.
- `models.<id>.context_tokens` gives each model's context window. The chair's and the critic's models must state one of at least 128K tokens, because they read every turn of a run.
- `max_agents_per_model:` gives hard caps, checked in `validate_roster`.

Everything else is **text for the creator only**: the per-model notes (`good_at`, `weak_at`, `note`, prices), `assign_by_job` (the model for each kind of work: the chair, the critic, each area of the team guidance), `escalation_to_strongest` and `rules`. The creator gets the whole file word for word, so you can change model guidance without changing code. It also means those rules are not enforced: `critic_family_must_differ` and the `assign_by_job` choices are advice, not code checks. There is no fallback chain: no code switches a role to another model after a failure.

| Profile | File | Content |
|---------|------|---------|
| prod | [model_catalog.yaml](../config/model_catalog.yaml) | 6 models in three cost ranks: cheap (haiku-5.5 as the chair, deepseek, nemotron), mid (qwen4-max, gemini-4-hydrogen as the critic) and strongest (gpt-6.2-sol, capped at 2 agents). `assign_by_job` names one model per kind of work |
| dev | [model_catalog.dev.yaml](../config/model_catalog.dev.yaml) | deepseek for the experts, with the paid `meta/muse-ember-1.1` as the chair and the critic |
| smoke | [model_catalog.smoke.yaml](../config/model_catalog.smoke.yaml) | the free NVIDIA model `nvidia/nemotron-3.5-super-vl:free` for the experts, with the paid `meta/muse-ember-1.1` as the chair and the critic |

## 2b. The team guidance

[config/team_guidance.md](../config/team_guidance.md) (another path with `AGENT_TEAM_GUIDANCE`) tells the creator how to pick the specialists. It is read at every bootstrap (`BootstrapConfig.from_env` → `TeamGuidance.load`); a bootstrap without it fails.

Like the catalog, it is plain text for the creator, given word for word, with one part code reads: the bullets `- **area**: what it covers` under `## Areas every team covers` (`TeamGuidance.areas`, lower case). Today they are raw material, process and equipment, safety and regulation, market and pricing, and unit economics.

The rest of the file is advice:

- start from who uses the product and how;
- a product people or animals touch, breathe or eat needs safety and regulation most;
- never put safety and regulation in one agent with market and pricing;
- an expert the manager's notes ask for is added on top of the areas, never in place of one;
- the safety expert takes part in the debate, and in the screen when a law or a contaminant limit could stop the idea.

Why it exists: without it, a sample B team (a market-access expert plus the pet-retail expert the notes asked for) had no one examining heavy metals or dust. Edit the file to change the areas; no code change is needed.

## 3. The creator call

`create_roster` makes **one structured-output call** to `AGENT_CREATOR_MODEL` (temperature 0.2, seed 7, `max_tokens` 32 000).

**System** ([`CREATOR_SYSTEM`](../src/tai/bootstrap/creator.py)):

- how a run works: one turn at a time; every agent gets all documents once; the chair moderates; experts know only the chair; the critic sees every turn;
- the phase table, generated from `PHASES` so it cannot drift from the code;
- the roles of the chair (it moderates, routes, and writes the verdict's reasons and changes around the label code sets) and the critic;
- how to use the prompt: to decide which areas matter, without judging the idea or quoting its figures in a system prompt;
- how to treat the manager's notes on the team, and what they cannot change (see [environment-and-prompt.md](environment-and-prompt.md#what-the-manager-cannot-ask-for));
- how to tag phases and give the speaking `order`, `plan_owners` and each expert's `sources`;
- how to pick models, including the 128K context the chair and critic need;
- the token floors per reasoning effort;
- the rules every system prompt must follow: state the scope explicitly and tell the agent to leave everything else alone; for an expert, **without naming other agents or saying that they exist**, and say it works with the chair only; name the agent's primary files; for an expert, give a **method**: the three to five checks that decide its area for this idea, each with the figures or rows of its primary files it rests on, and what would settle it where the documents fall short; answer in the requested structure. The prompts should be 150–400 words.
- that the shared rules (labelled numbers, no invented facts or suppliers, no contact with any company or supplier) are given by code in every turn, so a system prompt spends its words on the role, the scope and the method instead. Earlier rosters repeated those rules and said little about how to judge the area.

**User** (`_user_message`): the team guidance (`<team_guidance>`), the catalog text, the team constraints (count, the required `chair` and `critic` with their descriptions, the plan fields), then **every document in full** (environment, attachments), then the manager's prompt and the manager's notes on the team.

**Schema** (`roster_schema`): `{team_rationale, agents[], order, plan_owners, team_notes_not_followed, coverage}`.

- Each agent has `id, name, role, model (enum), model_rationale, max_tokens, reasoning_effort (enum), system_prompt, phases (enum), sources`.
- `order` has one list of expert ids per taggable phase (`screen`, `debate`, `plan`).
- `plan_owners` has one expert id per plan field.
- `coverage` has one required key per area of the team guidance, each the id of the expert whose scope includes it.

## 4. Validation and retries

`validate_roster` ([creator.py](../src/tai/bootstrap/creator.py)) returns readable errors for what the schema cannot express:

- the agent count is within 4 to 7;
- each agent parses as an `AgentSpec`, has a snake_case id of 2–40 characters, a model from the catalog, `max_tokens` from 256 to 32 000, and a system prompt of at least 50 words that names no verdict label (`valid_with_changes`, `not valid`, `conditional`, ...): code gives the labels and the process rules in every turn, and a prompt that restates them goes stale when the process changes;
- `max_agents_per_model` holds, ids are unique, and `chair` and `critic` are present;
- phase tags: every expert has at least one phase, screen has 1–2 experts, debate at least 2, and plan at least 1;
- `order`: each phase's list holds exactly the experts tagged into it, each once;
- the chair's and the critic's models state `context_tokens` of at least 128 000 in the catalog;
- `plan_owners`: every plan field has an owner tagged into `plan`;
- `sources`: every pattern of an expert matches a document;
- `coverage` (`_coverage_errors`): every area of the team guidance names an expert (not the chair or the critic) that takes part in the screen or the debate, and whose `role` or `system_prompt` names the area (a word of it, matched on its first six letters, so "regulatory" names "regulation"). The roster records it as `Roster.coverage`; `run_idea.py` prints it, and `GET /runs/{id}` returns it as `team.coverage`.

The retry policy (up to 3 attempts, `MAX_ATTEMPTS`):

| Outcome | What happens |
|---------|--------------|
| `InferenceResponseError` (for example an empty completion that was not cut off) | retry the same conversation with seed + 1 |
| `finish_reason == "length"`, with or without text | retry fresh with seed + 1 (truncated JSON is useless as feedback) |
| invalid JSON, or validation errors | append the reply and a "fix these problems" message, then retry |
| still failing after 3 attempts | `RosterCreationError`. The run fails with "bootstrap failed: …" (`GET /runs/{id}`: `phase` `bootstrap`) |

## 5. Code fixes after acceptance

- **Token floors.** `apply_token_floors` raises `max_tokens` to 4000, 8000 or 12000 for low, medium or high reasoning effort. Reasoning tokens count toward `max_tokens`, and a high-effort agent with a small budget returns cut-off JSON. The turn layer applies the same floor again at every turn, so older rosters get it too.
- **Phases.** `assign_phases`: the chair gets every phase (it opens and moderates them) and the critic gets `[screen, debate, verdict, plan]` (from `BUILTIN_PHASES`). The experts' tags are deduplicated and sorted into phase order. `assemble_pack` resets the built-in phases the same way; a roster without `order` falls back to roster order.
- **Plan owners.** `assemble_pack` takes the roster's `plan_owners`, checks that every owner is in the roster (else `PackError`), writes them into the run's `phases.plan.owners` (the rest of `PhaseSettings` stays at the code defaults), and adds the plan phase to an owner not tagged into it: an owner of plan fields always plans.
- **Contract version.** The roster records `contract = ROSTER_CONTRACT` ([roster.py](../src/tai/bootstrap/roster.py)), the version of the process its prompts were written for. `assemble_pack` refuses a roster made for another contract with "bootstrap a new roster". Bump `ROSTER_CONTRACT` whenever a process change makes older role prompts wrong. Current value: `2026-12-15.sales-volume` (the plan has a `sales_volume` field and no `payback_months`; code works the payback out). Earlier contracts (`2026-12-13.*`) are recorded in the [history](history/).
- **Sources.** `attach_sources` resolves each expert's `sources` (the creator's patterns) to concrete paths. The chair and the critic get none.

Rosters are not reproducible: providers do not guarantee determinism even at temperature 0.2 with a seed. Each run directory keeps the `roster.json` it ran with.
