# Architecture

## Principles

The design follows a few decisions, and most of the code exists to enforce them:

1. **Code is the orchestrator.** The phase order, who speaks when, the caps, the verdict label and the output files are all decided in Python. No LLM routes the conversation or picks the verdict.
2. **LLMs fill in structured messages, and code checks them.** Every turn returns JSON against a strict schema generated from pydantic models. Code then checks the reply against the run state (unknown ids, misused number kinds, invalid votes). A reply that fails goes back to the model with the problems listed.
3. **Every number is labelled.** Agents may state a number only as a ledger entry `{label, value, unit, kind, source}`, with kind `fact`, `inference`, `assumption` or `missing`. The output writers refuse any bare JSON number (a hard rule of the brief).
4. **Generic engine, domain pack.** Nothing in `src/` mentions bentonite. The pack supplies the documents, the team hints (`team:`) and the cap overrides (`phases:`). A creator LLM designs the agents from the pack at bootstrap.
5. **One gateway.** All model calls go through OpenRouter's OpenAI-compatible API, behind a small provider interface.

## Packages

```
src/tai/
  inference/      provider-neutral chat interface + OpenRouter implementation
  orchestrator/   phases.py: the fixed phase table, transitions, tally, caps (pure, no I/O)
  bootstrap/      pack parsing, model catalog, team hints, the creator call, the roster
  run/            the turn layer and the orchestrator loop
    schema.py       steps and per-step message models / JSON schemas
    state.py        RunState: ledger, issues, requests, turns, check_message, apply_turn
    context.py      builds the user message for one turn
    turn.py         run_turn: call, check, retry, apply, save
    orchestrator.py run_idea: the phase runners
    outputs.py      verdict.json / plan.json writers + bare-number guard
  api/            FastAPI app: PUT/GET /pack, POST/GET /runs
scripts/          push_pack.py, run_idea.py, run_turn.py (CLI entry points)
config/           model catalogs per profile (prod, dev, smoke)
domain_packs/     bentonite/pack.yaml
tests/            offline orchestrator tests with a fake provider
```

Import direction (an arrow means "imports"):

```
api ──► run ──► bootstrap ──► orchestrator.phases
 │       │          │
 └───────┴──────────┴──► inference
```

`api` and `run` also import `orchestrator.phases` directly.

`run` lives outside `orchestrator` for a reason: `bootstrap` needs the phase table, and the turn layer needs the bootstrapped `Pack`. Putting both in one package would create an import cycle ([run/\_\_init\_\_.py](../src/tai/run/__init__.py)).

## Main objects

| Object | Where | Lifetime | Holds |
|--------|-------|----------|-------|
| `InferenceProvider` / `ChatModel` | [inference/base.py](../src/tai/inference/base.py) | process | HTTP pool and credentials. `chat_model(id).complete(ChatRequest)` returns a `ChatResponse` |
| `BootstrapConfig` / `ModelCatalog` | [bootstrap/config.py](../src/tai/bootstrap/config.py) | process | creator model id, and the catalog text plus its allowlist of model ids |
| `TeamHints` | [bootstrap/roster.py](../src/tai/bootstrap/roster.py) | per pack | `team:` section: agent count, required roles (with pinned phases and sources), shared sources, instructions |
| `PhaseSettings` | [orchestrator/phases.py](../src/tai/orchestrator/phases.py) | per pack | `phases:` section: caps, rounds, revisions |
| `Roster` / `AgentSpec` | [bootstrap/roster.py](../src/tai/bootstrap/roster.py) | per pack push | the team the creator designed |
| `Pack` | [bootstrap/pack.py](../src/tai/bootstrap/pack.py) | per push (in memory) | files, team, phases and roster. Immutable as far as a run is concerned |
| `RunState` | [run/state.py](../src/tai/run/state.py) | per run (`state.json`) | idea, brief, ledger, issues, requests, turns, counters, votes, verdict |
| `StepSpec` | [run/schema.py](../src/tai/run/schema.py) | static | for each (phase, step, role): the task text, the payload model, and whether `needs` is allowed |

## End-to-end flow

```
            ┌───────────── bootstrap (once per pack push) ─────────────┐
pack dir ──►│ read_tree ─► parse_pack ─► create_roster (1 LLM call,    │──► Pack (in memory)
+ data/     │   (files)    (team:, phases:,   ≤3 attempts) ─►          │    + roster.json
            │              source patterns)   attach_sources           │
            └──────────────────────────────────────────────────────────┘
                                     │
idea text ──► RunState(idea) ──► run_idea(provider, pack, state, run_dir)
                                     │
        intake ─► screen ─┬─► debate ─► verdict ─┬─► plan ─► done
                          └──(confirmed fail)──► verdict └─(not_valid)─► done
                                     │
                each phase = steps; each step = turns (experts concurrently)
                then dispatch(queued `needs` → answer turns)
                                     │
                run_turn: build prompt ─► model ─► check ─► apply ─► save state.json
                                     │
                verdict phase ─► write_verdict ─► verdict.json
                plan phase    ─► write_plan    ─► plan.json
```

There are two ways to drive it, and both use the same code path:

- **Server** ([api/](../src/tai/api/)): `PUT /pack` runs bootstrap and keeps the pack in `app.state.pack`. `POST /runs` takes a reference to the active pack, writes `roster.json` and a fresh `state.json`, and starts `run_idea` as a background `asyncio` task. `GET /runs/{id}` reads `state.json` from disk, so it works for runs from before a restart.
- **CLI** ([scripts/run_idea.py](../scripts/run_idea.py)): reads the pack and `data/` from disk, either bootstraps or loads a saved roster (`--roster`), then calls `run_idea` directly. [scripts/run_turn.py](../scripts/run_turn.py) runs a single turn against a new or existing run dir, for debugging one agent and step.

## What is deterministic and what is not

| Decided by code (deterministic) | Decided by an LLM |
|---------------------------------|-------------------|
| Phase order and transitions (`next_phase`) | Team design: ids beyond the required ones, models, prompts, budgets, phase tags (creator) |
| Who speaks in each step, and concurrency | Content of every reply |
| Caps, retries and when a turn counts as failed | Whether a screen check fails, and whether the critic confirms it |
| Ledger ids, issue ids and request ids | Which issues get opened or resolved, and their severity |
| The verdict label (screen fail, or `tally_votes`) | Each expert's vote label and the blocking issues it cites |
| Which plan sections exist (planners that produced one) | Section order and summary (chair) |
| Output file layout and the bare-number guard | The verdict explanation (reasons, conditions, open questions) |

Rosters are not reproducible: the creator runs at temperature 0.2 with a seed, but providers do not guarantee determinism. The pack's `team:` section fixes the parts that matter for comparability (agent count, required ids, pinned phases, sources). Each run dir keeps the `roster.json` it ran with.

## Configuration surface

| Setting | Where | Read by |
|---------|-------|---------|
| `OPENROUTER_API_KEY`, `OPENROUTER_TIMEOUT` | env | [inference/openrouter.py](../src/tai/inference/openrouter.py) |
| `TAI_INFERENCE_PROVIDER` | env (default `openrouter`) | [inference/factory.py](../src/tai/inference/factory.py) |
| `AGENT_CREATOR_MODEL` | env (required) | [bootstrap/config.py](../src/tai/bootstrap/config.py) |
| `AGENT_MODEL_PROFILE` / `AGENT_MODEL_CATALOG` | env, choosing `config/model_catalog[.<profile>].yaml` | same |
| `TAI_RUNS_DIR` | env (default `outputs/dev`) | [api/runs.py](../src/tai/api/runs.py) (server only; the CLI uses `--out`) |
| `team:` / `phases:` | `pack.yaml` | [bootstrap/roster.py](../src/tai/bootstrap/roster.py), [orchestrator/phases.py](../src/tai/orchestrator/phases.py) |
| Turn temperature (0.3), attempts (3), creator temperature (0.2), attempts (3), token floors, ceilings | code constants | [run/turn.py](../src/tai/run/turn.py), [bootstrap/creator.py](../src/tai/bootstrap/creator.py), [bootstrap/roster.py](../src/tai/bootstrap/roster.py) |

## Inference layer in brief

[inference/openrouter.py](../src/tai/inference/openrouter.py) is the only network code.

- **Non-streaming `POST /chat/completions`.** The read timeout defaults to 600 s and the connect timeout to 10 s.
- **HTTP retries.** Up to 3 retries with exponential backoff (2, 4, 8 s, capped at 30 s) on 408, 429, 5xx and transport errors. A 401 or 403 raises `InferenceAuthError` and is never retried.
- **Structured output.** A strict JSON schema is sent as `response_format`, together with `provider.require_parameters: true`, so OpenRouter routes only to upstreams that honour the schema.
- **Optional parameters.** `temperature`, `seed` and `reasoning` are dropped for a model whose `supported_parameters` (fetched once from `GET /models`) does not list them. Otherwise `require_parameters` would leave the request with no endpoint at all.
- **Errors inside a 200.** A response that carries an `error` key, has no choices, or has `content: null` raises `InferenceResponseError`.
- **Usage.** `prompt_tokens`, `completion_tokens` and `cost` (from OpenRouter's usage block) are kept. Cached-token counts are not recorded.

The turn layer adds its own retry loop on top of this (see [turn-layer.md](turn-layer.md#retries)). So one failing turn can cost up to 3 turn attempts × 4 HTTP tries.
