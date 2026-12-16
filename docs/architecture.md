# Architecture

## Principles

The design follows a few decisions, and most of the code exists to enforce them:

1. **Code runs the process; the chair moderates inside it.** The phase order, the speaking order (fixed by the creator at bootstrap), the caps, a forced `not_valid` after a confirmed screen fail, and the output files are decided in Python. Inside a phase the chair (an LLM) chooses what each agent is told, who answers a question, whom to skip and when the phase has done its job. Code checks every one of those choices before it takes effect. Code sets the verdict label from the issue list; the chair writes the reasons and changes around it. See [speaking-model.md](speaking-model.md).
2. **LLMs fill in structured messages, and code checks them.** Every turn returns JSON against a strict schema generated from pydantic models. Code then checks the reply against the run state and the rules of the turn (unknown ids, misused number kinds, a premature `end_phase`, a note that names another agent to an expert). Slips whose intent is clear are fixed in code; any other failing reply goes back to the model with the problems listed (see [checks.md](checks.md)).
3. **Every number is labelled.** Agents may state a number only as a ledger entry `{label, value, unit, kind, source}`, with kind `fact`, `inference`, `assumption` or `missing`. The output writers refuse any bare JSON number (a hard rule of the brief).
4. **Generic engine; environment and prompt kept apart.** Nothing in `src/` mentions bentonite. The environment supplies the reference documents only. The manager's prompt (prose, with optional notes on the team and text attachments) comes with each run, and a creator LLM designs the agents for that run at its start; the team notes are the only way to shape the team (there is no team configuration file). The inputs to be judged never sit in the environment. See [environment-and-prompt.md](environment-and-prompt.md).
5. **One gateway.** All model calls go through OpenRouter's OpenAI-compatible API, behind a small provider interface.

## Packages

```
src/tai/
  inference/      provider-neutral chat and decision-model interface + OpenRouter implementation
  orchestrator/   phases.py: the fixed phase table, transitions, caps (pure, no I/O)
  bootstrap/      environment and run documents, the leak check, model catalog, team guidance, the creator call, the roster
  run/            the turn layer and the orchestrator loop
    schema.py       steps and per-step message models / JSON schemas
    state.py        RunState: ledger, issues, questions, pools, inboxes, turns, check_message, apply_turn, computed_label
    lint.py         wording checks on the texts that reach the outputs
    money.py        the plan's money chain: unit checks, and the payback worked out by code
    context.py      an agent's pool as chat messages, and the message for its next turn
    turn.py         run_turn: call, check, retry (on a copy), apply, append to the pool
    router.py       routes a question with a decision model (Perplexity Decider on OpenRouter)
    orchestrator.py run_idea: the sequential phase runners, moderation, questions, the verdict
    outputs.py      verdict.json, plan.json, agent_log.jsonl, brief.md writers + bare-number guard
  api/            FastAPI app: PUT/GET /environment, POST /runs, GET /runs, GET /runs/{id}, GET /runs/{id}/roster; serves web/ at /ui/
web/              the web interface: index.html, app.js, style.css (static, no build step)
scripts/          push_environment.py, run_idea.py, run_turn.py (CLI entry points)
config/           model catalogs per profile (prod, dev, smoke), team guidance
team_notes/       bentonite.md: optional manager's notes asking for the usual bentonite team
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
| `InferenceProvider` / `ChatModel` / `DecisionModel` | [inference/base.py](../src/tai/inference/base.py) | process | HTTP pool and credentials. `chat_model(id).complete(ChatRequest)` returns a `ChatResponse`; `decision_model(id).choose(ChoiceRequest)` returns probabilities over options |
| `BootstrapConfig` / `ModelCatalog` | [bootstrap/config.py](../src/tai/bootstrap/config.py) | process | creator model id, and the catalog text plus its allowlist of model ids and their context sizes |
| `Environment` | [bootstrap/pack.py](../src/tai/bootstrap/pack.py) | per `PUT /environment` (in memory) | the reference documents; `environment_id` |
| `PhaseSettings` | [orchestrator/phases.py](../src/tai/orchestrator/phases.py) | per run | caps, passes, revisions, `screen.parallel` (code defaults within hard ceilings), and every plan owner (`plan.owners`, from the roster) |
| `Roster` / `AgentSpec` | [bootstrap/roster.py](../src/tai/bootstrap/roster.py) | per run (`roster.json`) | the team the creator designed for this prompt: agents with primary files, the speaking order per phase (`order`), `plan_owners`, `team_notes_not_followed` |
| `Pack` | [bootstrap/pack.py](../src/tai/bootstrap/pack.py) | per run (in memory) | the run's documents (environment plus `attachments/`), phase settings and roster. Immutable as far as the run is concerned |
| `RunState` | [run/state.py](../src/tai/run/state.py) | per run (in memory; `state.json` at the end) | the prompt (`idea`), where it came from (`idea_source`, never shown to agents), the team notes and attachment names, input id, brief, ledger, issues, questions, one message pool and inbox per agent, turns, counters, the critic's final opinion, verdict |
| `StepSpec` | [run/schema.py](../src/tai/run/schema.py) | static | for each (phase, step, role): the task text, the payload model and the envelope kind |
| `TurnRules` | [run/state.py](../src/tai/run/state.py) | per turn | what the orchestrator lets this reply do (members, route targets, whether `end_phase` is allowed, ...) |
| `Router` | [run/router.py](../src/tai/run/router.py) | per run | the decision model and its threshold, or none |

## End-to-end flow

```
environment docs ──► build_environment ──► Environment (in memory; no LLM call)
                      (text only, safe paths)
                                     │
prompt + team notes ──► find_leak (refuse a prompt found in the environment)
+ attachments                        │
            ┌───────────── bootstrap (once per run) ───────────────────┐
            │ create_roster (1 LLM call, ≤3 attempts: environment,      │──► Pack (in memory)
            │ attachments, prompt, notes) ─► assemble_pack ─►           │    + roster.json
            │ attach_sources                                            │
            └───────────────────────────────────────────────────────────┘
                                     │
prompt ──► RunState(idea) ──► run_idea(provider, pack, state, run_dir, router)
                                     │
        intake ─► screen ─┬─► debate ─► verdict ─┬─► plan ─► done
                          └──(confirmed fail)──► verdict └─(not_valid)─► done
                                     │
                one turn at a time (except the final answers, which change no issue),
                in the creator's order; the chair opens each phase
                and moderates after every expert or critic turn; questions go to the
                chair and are routed (decision model, else the chair)
                                     │
                run_turn: pool + turn message ─► model ─► check ─► apply ─► append to pool
                                     │
                verdict phase ─► computed_label ─► write_verdict ─► verdict.json
                plan phase    ─► write_plan (the planners' fields) ─► plan.json
                every turn    ─► turns.jsonl (appended, in trace_dir)
                end of run    ─► agent_log.jsonl, brief.md, state.json (once, in trace_dir)
```

There are two ways to drive it, and both use the same code path:

- **Server** ([api/](../src/tai/api/)): `PUT /environment` checks the documents and keeps them in `app.state.environment`. `POST /runs` takes a reference to the active environment, checks the attachments and the prompt (`find_leak`), registers the fresh state in `app.state.live_runs` and starts a background `asyncio` task that bootstraps the team (`build_pack`), writes `roster.json` and runs `run_idea`. `GET /runs/{id}` reads a running run from that registry and a finished one from `state.json`, so it also works for runs from before a restart. `GET /runs` lists every run in `TAI_RUNS_DIR` and in memory. The app serves the static web interface in `web/` at `/ui/` (see [web.md](web.md)).
- **CLI** ([scripts/run_idea.py](../scripts/run_idea.py)): reads the environment (`--env`, default the bentonite one), the prompt (`--idea`, from `--data`), the team notes (`--team-notes`) and attachments (`--attach`) from disk, refuses a prompt found in the environment, either bootstraps or loads a saved roster (`--roster`), then calls `run_idea` directly. [scripts/run_turn.py](../scripts/run_turn.py) runs a single turn against a new or existing run dir, for debugging one agent and step.

## What is deterministic and what is not

| Decided by code (deterministic) | Decided by an LLM |
|---------------------------------|-------------------|
| Phase order and transitions (`next_phase`) | Team design for each prompt: ids beyond `chair` and `critic`, models, prompts, budgets, phase tags, plan owners, primary files; which team notes to follow (creator) |
| One turn at a time (final answers concurrently; screen checks only with `screen.parallel`); the creator's order applied; moderation after every expert or critic turn | Content of every reply; the speaking order (creator) |
| Caps, retries, the 180 s call deadline and when a turn counts as failed; slips with a clear intent fixed instead of retried; a failed chair turn fails the run | Whether a screen check fails, and whether the critic confirms it |
| Ledger ids, issue ids and question ids; issues and numbers inserted word for word into notes | What the chair tells each agent; which issues get opened, answered, resolved or marked as data gaps |
| Checks on every chair choice: members only, no agent ids to experts, `end_phase` only with no open blocking issue | Whom the chair skips, when it calls the critic, when it ends a phase |
| Question routing above the threshold (decision model), and the allowed targets | Question routing below it (chair) |
| The verdict label, from the issue list (`computed_label`); the coverage and wording checks on the chair's reasons and changes | Which issues stand and which are infeasible (experts and the critic); each expert's position |
| Which planner fills which plan field (`plan.owners`); which planners revise (open plan-phase issues); plan.json assembled from the fields | The fields' content; the plan summary (chair) |
| The four output files: layout, order, the effect of each reason, the brief's page, the agent log, the bare-number guard | The texts: findings, changes, statements, plan fields (short, checked for wording) |

Rosters are not reproducible: the creator runs at temperature 0.2 with a seed, but providers do not guarantee determinism. Code fixes only the team size and the two built-in agents; team notes that name the experts, their ids, phases and sources (such as [team_notes/bentonite.md](../team_notes/bentonite.md)) are what keep teams comparable, and the creator follows them by instruction, not by a code check. Each run dir keeps the `roster.json` it ran with.

## Configuration surface

| Setting | Where | Read by |
|---------|-------|---------|
| `OPENROUTER_API_KEY`, `OPENROUTER_TIMEOUT` | env | [inference/openrouter.py](../src/tai/inference/openrouter.py) |
| `TAI_TURN_TIMEOUT` | env (default 180 s per model call in a turn) | [run/turn.py](../src/tai/run/turn.py) |
| `TAI_INFERENCE_PROVIDER` | env (default `openrouter`) | [inference/factory.py](../src/tai/inference/factory.py) |
| `AGENT_CREATOR_MODEL` | env (required) | [bootstrap/config.py](../src/tai/bootstrap/config.py) |
| `AGENT_MODEL_PROFILE` / `AGENT_MODEL_CATALOG` | env, choosing `config/model_catalog[.<profile>].yaml` | same |
| `TAI_RUNS_DIR` | env (default `outputs/dev`) | [api/runs.py](../src/tai/api/runs.py) (server only; the CLI uses `--out`) |
| `TAI_WEB_DIR` | env (default `web`) | [api/app.py](../src/tai/api/app.py) (served at `/ui/` when the folder exists) |
| `TAI_ROUTER_MODEL`, `TAI_ROUTER_THRESHOLD` | env (default `perplexity/pplx-decider-v1.3:free`, 0.6; `off` disables) | [run/router.py](../src/tai/run/router.py) |
| Team guidance | [config/team_guidance.md](../config/team_guidance.md) (`AGENT_TEAM_GUIDANCE` for another path) | [bootstrap/config.py](../src/tai/bootstrap/config.py) |
| Team notes, attachments | per run: `POST /runs` body, or `--team-notes` / `--attach` | [bootstrap/creator.py](../src/tai/bootstrap/creator.py) |
| Caps, team size (4–7) | code constants (nothing in a run's input changes them) | [orchestrator/phases.py](../src/tai/orchestrator/phases.py), [bootstrap/roster.py](../src/tai/bootstrap/roster.py) |
| Turn temperature (0.3), attempts (3), creator temperature (0.2), attempts (3), token floors, ceilings | code constants | [run/turn.py](../src/tai/run/turn.py), [bootstrap/creator.py](../src/tai/bootstrap/creator.py), [bootstrap/roster.py](../src/tai/bootstrap/roster.py) |

## Inference layer in brief

[inference/openrouter.py](../src/tai/inference/openrouter.py) is the only network code.

- **Non-streaming `POST /chat/completions`.** The read timeout defaults to 600 s and the connect timeout to 10 s. A request may also carry a hard deadline for the whole call (`ChatRequest.timeout`); run turns set it to 180 s, because OpenRouter can keep a connection open for minutes while an upstream stalls and then return a 504 inside a `200`. Decision models use `POST /api/alpha/decisions` (one `choice` question; the answer carries `probabilities` and `confidence`).
- **HTTP retries.** Up to 3 retries with exponential backoff (2, 4, 8 s, capped at 30 s) on 408, 429, 5xx and transport errors. A 401 or 403 raises `InferenceAuthError` and is never retried.
- **Structured output.** A strict JSON schema is sent as `response_format`, together with `provider.require_parameters: true`, so OpenRouter routes only to upstreams that honour the schema.
- **Reasoning.** `reasoning` carries the effort, or `max_tokens` instead when the request caps the reasoning (`ChatRequest.reasoning_max_tokens`, used on a retry after a no-text cut-off). The reasoning text the model returns is kept in `ChatResponse.reasoning`.
- **Optional parameters.** `temperature`, `seed` and `reasoning` are dropped for a model whose `supported_parameters` (fetched once from `GET /models`) does not list them. Otherwise `require_parameters` would leave the request with no endpoint at all.
- **Errors inside a 200.** A response that carries an `error` key, has no choices, or has `content: null` raises `InferenceResponseError`.
- **Caching.** Every turn sends `session_id = <run_id>:<agent>` so OpenRouter's sticky routing keeps an agent's conversation on one provider; no `provider.order` is set, because that turns sticky routing off. Anthropic models get the top-level `cache_control`.
- **Usage.** `prompt_tokens`, `completion_tokens`, `cost`, and `cached_tokens` and `cache_write_tokens` from `usage.prompt_tokens_details` are kept.

The turn layer adds its own retry loop on top of this (see [turn-layer.md](turn-layer.md#retries)). So one failing turn can cost up to 3 turn attempts × 4 HTTP tries.
