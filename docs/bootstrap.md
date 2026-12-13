# Bootstrap: from pack to roster

Bootstrap turns a domain pack into a team of agents. It runs once per `PUT /pack`, or once per CLI run without `--roster`. Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) `build_pack` → `parse_pack` → [creator.py](../src/tai/bootstrap/creator.py) `create_roster` → `attach_sources`.

## 1. The pack

A pack is `dict[path, text]`. [scripts/push_pack.py](../scripts/push_pack.py) `read_tree` builds it from the pack directory and adds every file under `--data` with the prefix `data/`. Dotfiles are skipped, and binary files are not supported. `pack_id` is the SHA-256 of the canonical JSON of the files, so the same files always give the same id.

`parse_pack` reads two optional sections of `pack.yaml`. Any error here is a `PackError`, which the API turns into a 422:

- `team:` → [`TeamHints`](../src/tai/bootstrap/roster.py). `chair` and `critic` are always added to `required_roles`. A pack may reword their description but cannot remove them or pin their phases. Validation checks: `min_agents ≤ max_agents ≤ 12`, required ids unique and no more of them than `max_agents`, and phases pinned on required roles do not by themselves exceed a phase's upper limit (screen allows at most 2).
- `phases:` → [`PhaseSettings`](../src/tai/orchestrator/phases.py): caps with defaults and hard ceilings (see [run-lifecycle.md](run-lifecycle.md#caps)).

Every source pattern (`shared_sources`, `required_roles[].sources`) must match at least one file. A pattern is an exact path, or a prefix ending in `/`.

### The bentonite pack

[domain_packs/bentonite/pack.yaml](../domain_packs/bentonite/pack.yaml) fixes the team at exactly 7 agents: chair, critic and five required experts. It pins each expert's phases and sources:

| Expert | Phases | Own sources |
|--------|--------|-------------|
| `raw_material` | screen, debate, plan | `data/02_raw_material.md` |
| `process_equipment` | debate, plan | `data/03_equipment/` |
| `regulatory_compliance` | screen, debate, plan | `data/04_market/standards.csv`, `markets.csv` |
| `market_pricing` | debate, plan | `data/04_market/` (includes the largest file, `competitor_products.csv`) |
| `unit_economics` | debate, plan | `line_composition.csv`, `markets.csv` |

`shared_sources: [data/README.md, data/02_raw_material.md]`, so every agent gets both files in every turn. With everything pinned, the creator's only free choices for this pack are names, roles, models, budgets, reasoning effort and system prompts.

## 2. The model catalog

[bootstrap/config.py](../src/tai/bootstrap/config.py) picks the catalog file:

- `AGENT_MODEL_CATALOG`, if set, is used as an explicit path.
- Otherwise `AGENT_MODEL_PROFILE` picks it: `prod` (or unset) → `config/model_catalog.yaml`, and `<name>` → `config/model_catalog.<name>.yaml`.

Code reads only two keys:

- `models:` gives the allowlist. Its keys become the `enum` for `model` in the creator's JSON schema.
- `max_agents_per_model:` gives hard caps, which are checked in `validate_roster`.

Everything else (per-model notes, `work_types`, `escalation_to_strongest`, `rules`, `default_mapping`, `fallback_chain`) is **text for the creator only**. The creator gets the whole file word for word, so you can change model guidance without changing code. It also means that rules written there are not enforced unless code enforces them. See [harness-optimization.md](harness-optimization.md#gaps-between-config-docs-and-code).

| Profile | File | Content |
|---------|------|---------|
| prod | [model_catalog.yaml](../config/model_catalog.yaml) | 6 models from deepseek (cheapest) to gpt-6.2-sol (strongest, capped at 2 agents) and gemini-4-hydrogen as the critic |
| dev | [model_catalog.dev.yaml](../config/model_catalog.dev.yaml) | deepseek for everyone, with the free Meta model as the critic |
| smoke | [model_catalog.smoke.yaml](../config/model_catalog.smoke.yaml) | the free Meta model for everyone |

## 3. The creator call

`create_roster` makes **one structured-output call** to `AGENT_CREATOR_MODEL` (temperature 0.2, seed 7, `max_tokens` 32 000):

- **System** ([`CREATOR_SYSTEM`](../src/tai/bootstrap/creator.py#L49)): what the orchestrator does, the phase table generated from `PHASES` (so it cannot drift from the code), the roles of chair and critic, how to tag phases, how to pick models, the token floors per reasoning effort, and the rules every system prompt must follow. Those rules: set scope and out-of-scope, name the pack facts to rely on, label every number, invent nothing, contact no one, and answer in the requested structure. The prompts should be 150–400 words.
- **User** (`_user_message`): the catalog text, the team constraints (count, required roles with their pinned phases and documents, shared sources, the pack's `instructions`), then **every pack file in full**, `data/` included.
- **Schema** (`roster_schema`): `{team_rationale, agents[]}`. Each agent has `id, name, role, model (enum), model_rationale, max_tokens, reasoning_effort (enum), system_prompt, phases (enum)`.

## 4. Validation and retries

`validate_roster` returns readable errors. These checks are done in code because the schema cannot express them:

- the agent count is within `[min_agents, max_agents]`
- each agent parses as an `AgentSpec`, has a snake_case id of 2–40 characters, a model from the catalog, `max_tokens` from 256 to 32 000, and a system prompt of at least 50 words
- `max_agents_per_model` holds, ids are unique, and every required id is present
- phase tags (pinned tags override the creator's): every expert has at least one phase, screen has 1–2 experts, debate at least 2, and plan at least 1

The retry policy:

| Outcome | What happens |
|---------|--------------|
| `InferenceResponseError` (for example an empty completion) | retry the same conversation with seed + 1 |
| `finish_reason == "length"` | retry fresh with seed + 1 (truncated JSON is useless as feedback) |
| invalid JSON, or validation errors | append the reply and a "fix these problems" message, then retry |
| still failing after 3 attempts | `RosterCreationError`. The API returns 502 and the previous pack stays active |

## 5. Code fixes after acceptance

- `apply_token_floors` raises `max_tokens` to 1000, 2000 or 4000 for low, medium or high reasoning effort. Reasoning tokens count toward `max_tokens`, and a high-effort agent with a small budget returns cut-off JSON.
- `assign_phases`: chair gets `[intake, verdict, plan]` and critic gets `[screen, debate, plan]` (from `BUILTIN_PHASES`). Pinned phases override the creator's tags. Remaining tags are deduplicated and sorted into phase order.
- `attach_sources`: each agent's `sources` become `shared_sources` plus its required role's own sources, resolved to concrete paths. Experts the creator invented (not required roles) get only the shared sources. The critic gets the union of the phase's experts' sources at turn time, not here.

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

The generated system prompts are short: 1.1–1.3K characters (159–200 words), at the low end of the 150–400 words asked for. Everything else an agent knows comes from the turn message.
