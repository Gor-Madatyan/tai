# Bootstrap: from pack to roster

Bootstrap turns a domain pack into a team of agents. It runs once per `PUT /pack`, or once per CLI run without `--roster`. Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) `build_pack` → `parse_pack` → [creator.py](../src/tai/bootstrap/creator.py) `create_roster` → `attach_sources`.

## 1. The pack

A pack is `dict[path, text]`. [scripts/push_pack.py](../scripts/push_pack.py) `read_tree` builds it from the pack directory and adds every file under `--data` with the prefix `data/`. Dotfiles are skipped, and binary files are not supported. `pack_id` is the SHA-256 of the canonical JSON of the files, so the same files always give the same id.

`parse_pack` reads two optional sections of `pack.yaml`. Any error here is a `PackError`, which the API turns into a 422:

- `team:` → [`TeamHints`](../src/tai/bootstrap/roster.py). `chair` and `critic` are always added to `required_roles`. A pack may reword their description but cannot remove them or pin their phases. Validation checks: `min_agents ≤ max_agents ≤ 12`, required ids unique and no more of them than `max_agents`, and phases pinned on required roles do not by themselves exceed a phase's upper limit (screen allows at most 2).
- `phases:` → [`PhaseSettings`](../src/tai/orchestrator/phases.py): caps with defaults and hard ceilings (see [run-lifecycle.md](run-lifecycle.md#caps)).

Every source pattern (`shared_sources`, `required_roles[].sources`) must match at least one file. A pattern is an exact path, or a prefix ending in `/`. **Sources are primary files, not a filter:** every agent gets every pack file except `pack.yaml` in the first message of its pool (see [turn-layer.md](turn-layer.md#pools-and-the-turn-message)), and its `sources` are named there as its own area.

### The bentonite pack

[domain_packs/bentonite/pack.yaml](../domain_packs/bentonite/pack.yaml) fixes the team at exactly 7 agents: chair, critic and five required experts. It pins each expert's phases and sources:

| Expert | Phases | Primary files |
|--------|--------|-------------|
| `raw_material` | screen, debate, plan | `data/02_raw_material.md` |
| `process_equipment` | debate, plan | `data/03_equipment/` |
| `regulatory_compliance` | screen, debate, plan | `data/04_market/standards.csv`, `markets.csv` |
| `market_pricing` | debate, plan | `data/04_market/` (includes the largest file, `competitor_products.csv`) |
| `unit_economics` | debate, plan | `line_composition.csv`, `markets.csv` |

`shared_sources: [data/README.md, data/02_raw_material.md]`, so both files are among every agent's primary files. With everything pinned, the creator's free choices for this pack are names, roles, models, budgets, reasoning effort, system prompts and the **speaking order** in each phase.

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

## 3. The creator call

`create_roster` makes **one structured-output call** to `AGENT_CREATOR_MODEL` (temperature 0.2, seed 7, `max_tokens` 32 000):

- **System** ([`CREATOR_SYSTEM`](../src/tai/bootstrap/creator.py)):
  - how a run works: one turn at a time; every agent gets all documents once; the chair moderates; experts know only the chair; the critic sees every turn;
  - the phase table, generated from `PHASES` so it cannot drift from the code;
  - the roles of the chair (it moderates, routes, and writes the verdict's reasons and changes around the label code sets) and the critic;
  - how to tag phases and give the speaking `order`;
  - how to pick models, including the 128K context the chair and critic need;
  - the token floors per reasoning effort;
  - the rules every system prompt must follow: state the scope explicitly and tell the agent to leave everything else alone; for an expert, **without naming other agents or saying that they exist**; name the agent's primary files; for an expert, say it works with the chair only; label every number; invent no fact or supplier (a figure the data lacks is a labelled assumption with its basis, which may be general industry knowledge stated as such, or missing); contact no one; answer in the requested structure. The prompts should be 150–400 words.
- **User** (`_user_message`): the catalog text, the team constraints (count, required roles with their pinned phases and primary files, shared primary files, the pack's `instructions`), then **every pack file in full**, `data/` included.
- **Schema** (`roster_schema`): `{team_rationale, agents[], order}`. Each agent has `id, name, role, model (enum), model_rationale, max_tokens, reasoning_effort (enum), system_prompt, phases (enum)`. `order` has one list of expert ids per taggable phase (`screen`, `debate`, `plan`).

## 4. Validation and retries

`validate_roster` returns readable errors. These checks are done in code because the schema cannot express them:

- the agent count is within `[min_agents, max_agents]`
- each agent parses as an `AgentSpec`, has a snake_case id of 2–40 characters, a model from the catalog, `max_tokens` from 256 to 32 000, and a system prompt of at least 50 words that names no verdict label (`valid_with_changes`, `not valid`, `conditional`, ...): code gives the labels and the process rules in every turn, and a prompt that restates them goes stale when the process changes
- `max_agents_per_model` holds, ids are unique, and every required id is present
- phase tags (pinned tags override the creator's): every expert has at least one phase, screen has 1–2 experts, debate at least 2, and plan at least 1
- `order`: each phase's list holds exactly the experts tagged into it (after pinning), each once
- the chair's and the critic's models state `context_tokens` of at least 128 000 in the catalog

The retry policy:

| Outcome | What happens |
|---------|--------------|
| `InferenceResponseError` (for example an empty completion) | retry the same conversation with seed + 1 |
| `finish_reason == "length"` | retry fresh with seed + 1 (truncated JSON is useless as feedback) |
| invalid JSON, or validation errors | append the reply and a "fix these problems" message, then retry |
| still failing after 3 attempts | `RosterCreationError`. The API returns 502 and the previous pack stays active |

## 5. Code fixes after acceptance

- `apply_token_floors` raises `max_tokens` to 4000, 8000 or 12000 for low, medium or high reasoning effort (the turn layer applies the same floor again at every turn, so older rosters get it too). Reasoning tokens count toward `max_tokens`, and a high-effort agent with a small budget returns cut-off JSON.
- `assign_phases`: the chair gets every phase (it opens and moderates them) and the critic gets `[screen, debate, verdict, plan]` (from `BUILTIN_PHASES`). Pinned phases override the creator's tags. Remaining tags are deduplicated and sorted into phase order. `assemble_pack` resets the built-in phases the same way; a roster without `order` falls back to roster order. `assemble_pack` also checks that every owner in `phases.plan.owners` is in the roster (else `PackError`), and adds the plan phase to an owner the creator did not tag into it: an owner of plan fields always plans.
- **Contract version.** The roster records `contract = ROSTER_CONTRACT` ([roster.py](../src/tai/bootstrap/roster.py)), the version of the process its prompts were written for. `assemble_pack` refuses a roster made for another contract (including every roster older than the field, such as the 13.12 smoke roster) with "bootstrap a new roster". Bump `ROSTER_CONTRACT` whenever a process change makes older role prompts wrong. Current value: `2026-12-13.money-estimates` (an assumption may rest on general industry knowledge); the `2026-12-13.typed-plan` roster of the typed-plan smoke run is refused.
- `attach_sources`: each agent's `sources` (its primary files) become `shared_sources` plus its required role's own sources, resolved to concrete paths. Experts the creator invented (not required roles) and the critic get only the shared ones.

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

This roster predates the speaking model (it has no `order`, and its prompts mention the other agents). The generated system prompts are short: 1.1–1.3K characters (159–200 words), at the low end of the 150–400 words asked for. The first runs of the new model used a new roster, bootstrapped on the smoke profile; it is saved as `roster.json` in each of those run directories (see the run table in [handoff.md](handoff.md#what-the-analysis-of-the-runs-found)).
