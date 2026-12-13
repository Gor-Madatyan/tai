# Handoff: phases and bootstrap done, turn layer next

Status as of 13.12.2026. Deadline 16.12 (target 15.12). Read [CLAUDE.md](../CLAUDE.md) first for the hard rules, and the [README](../README.md) for the API.

> **Note:** none of this work is committed yet. Everything below is in the working tree on `main`. Commit it before starting the turn layer.

## Where the system stands

A client pushes a domain pack. Bootstrap then builds a fixed expert team for it and assigns each agent to phases. The team is kept in memory only and rebuilt on every push; the pack's `team:` rules keep its shape fixed. The phase structure, transition rules and verdict tally exist as pure code.

**Nothing runs an idea yet.** There is no turn runner, no run state and no orchestrator loop, so no `verdict.json` or `plan.json` is written. That is the next piece of work.

## Done

### Phases ([src/tai/orchestrator/phases.py](../src/tai/orchestrator/phases.py))

The phases are hardcoded. They set only the coarse structure: who takes part, the steps, exit rules, caps and outputs.

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

| Phase | Members | Steps | Exit / skip | Writes |
|---|---|---|---|---|
| intake | chair | normalize | always to screen | |
| screen | 1–2 tagged experts + critic | checks → critic_confirm | a confirmed fail skips the debate | |
| debate | ≥2 tagged experts + critic | openings → rounds → votes | stop early when no blocking issue is open | |
| verdict | chair | tally → explain | not_valid ends the run | verdict.json |
| plan | ≥1 tagged expert + critic + chair | drafts → critic_review → revise → assemble | | plan.json |

What the module provides:

- **`PHASES`, `PHASE_BY_ID`, `PhaseSpec`:** steps, built-in members, tagging limits, voters and outputs for each phase.
- **`next_phase(current, screen_failed=, verdict=)`:** the transition function.
- **`Vote`** and **`tally_votes`:** a `not_valid` vote that cites at least one blocking issue decides the verdict. Otherwise the most common label wins, and a tie goes to the more cautious label (not_valid, then conditional, then valid).
  - Labels are `valid`, `conditional` and `not_valid`.
  - Only debate experts vote. Chair and critic never do.
  - The chair explains the label but cannot change it.
- **`PhaseSettings`:** caps, read from an optional `phases:` section of pack.yaml. Code holds the defaults and hard ceilings.

  | Cap | Default | Ceiling |
  |---|---|---|
  | turns per agent per phase | 8 | 15 |
  | request-chain depth | 2 | 3 |
  | debate rounds | 3 | 5 |
  | plan revisions | 1 | 2 |
  | turns per phase | per phase | 80 |

### Bootstrap ([src/tai/bootstrap/](../src/tai/bootstrap/))

- **Built-in agents:** every team has `chair` and `critic`. Code fixes their phases:
  - chair: intake, verdict, plan
  - critic: screen, debate, plan
- **Phase tagging:** each `AgentSpec` has `phases`. The creator tags the experts, and code checks the per-phase counts. A violation goes back to the creator, which is retried up to 3 times.
- **Pinned roles:** a pack can pin an expert's phases under `team.required_roles[].phases`. Code applies the pin over whatever the creator returns. A bad pin gets a 422 when the pack is pushed.
- **Lookups:** `Roster.members(phase)` and `Roster.get(id)` find agents.
- **No roster persistence:** every pack push runs the creator and keeps the roster in memory. The creator is not deterministic (the seed is not honoured), so prompts and models can vary between pushes; the pack's `team:` rules (count, required roles, pinned phases) keep the team's shape fixed.
- **Model profiles:** `AGENT_MODEL_PROFILE` selects `config/model_catalog.<profile>.yaml` (prod, dev or smoke). It is set to `smoke` for now, which puts every agent on one free model.

### Pack ([domain_packs/bentonite/pack.yaml](../domain_packs/bentonite/pack.yaml))

The pack has 7 agents. These five experts are pinned; chair and critic are added by code.

| Expert | Phases |
|---|---|
| raw_material | screen, debate, plan |
| regulatory_compliance | screen, debate, plan |
| process_equipment | debate, plan |
| market_pricing | debate, plan |
| unit_economics | debate, plan |

The confidential data folder is not in the pack. [scripts/push_pack.py](../scripts/push_pack.py) attaches it under `data/` at push time.

### Verified

Everything here was checked with live smoke runs against OpenRouter and offline checks:

- bootstrap succeeds on the first attempt in 35–48 s
- the pinned phases are applied

**There is no test suite yet** (no `tests/` directory). All of the checks above were ad-hoc scripts.

## How to run

```bash
set -a; source .env; set +a        # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE=smoke
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_pack.py domain_packs/bentonite --data data
```

## To do: the turn layer

### Agreed design (do not reopen)

- **Turn:** one agent speaking once and returning a structured JSON message.
- **Phases:** they keep only the coarse structure (above). All the dynamics happen at the turn level.
- **Requests between agents:** agents never call each other. A message can include `needs: [{agent, question}]`. Code queues that agent's turn, runs it under the same caps, and writes the answer to shared state.
- **Routing:** code decides who speaks next, using the issue tracker and the number ledger. Request chains have a max depth, and there are max turns per phase and per agent.
- **Numbers:** no bare numbers in `verdict.json` or `plan.json`. Every number is `{value, unit, kind, source}`, where kind is fact, inference, assumption or missing.

### Components to build

1. **Turn message schema** (pydantic model, plus the JSON schema sent as `ChatRequest.json_schema`). Proposed fields:
   - `claims`: statements, each with its supporting numbers
   - `numbers`: `[{id, value, unit, kind, source}]`
   - `issues_opened`: `[{title, severity (blocking or minor), against_agent?}]`
   - `issues_resolved`: `[issue_id]`
   - `needs`: `[{agent, question}]`
   - `vote`: `{label, blocking_issues, reason}`, required only in the debate `votes` step
   - step-specific payloads: the brief at intake, pass/fail at screen, a section at plan

   Either use one schema with a different `required` set per step, or a small family of schemas, one per step. Decide when building it.
2. **Run state:** the idea brief, the issue tracker (id, opener, severity, status, history), the number ledger (each id resolves to `{value, unit, kind, source, by_agent, turn}`), the transcript, and turn counters per phase and per agent. It should serialise to disk under `outputs/<run_id>/` for audit.
3. **Turn runner:** builds the user message (phase, step, brief, relevant state, the answer structure). It calls `provider.chat_model(spec.model).complete(...)` with the agent's `max_tokens` and `reasoning_effort`, then parses and validates the reply.
   - Retry on bad JSON or a cut-off answer (`finish_reason == "length"`) the same way [creator.py](../src/tai/bootstrap/creator.py) does.
   - Enforce the caps before every call.
4. **Request routing:** after each turn, queue each item in `needs`, but only if the target agent is a member of the current phase (or decide another rule), the chain depth is below `max_request_depth`, and the caps allow it. Answers go into state, not back into the caller's context directly.
5. **Phase runners:** one per phase, driven by `PhaseSpec.steps`, with the orchestrator loop calling `next_phase`.
   - screen: each screener checks the idea, then the critic confirms or rejects each fail.
   - debate: openings, then rounds until no blocking issue is open or `max_rounds` is reached, then votes and `tally_votes`.
   - plan: drafts, critic review, revisions, then the chair assembles the plan.
6. **Output writers:** `verdict.json` (the label from the tally, the chair's reasons, conditions, open questions and votes) and `plan.json`. Check that no number in them is bare before writing, and fail the run if one is.
7. **Entry point:** an API route (for example `POST /runs` with a profile path or free text) and/or a CLI. A run must hold a reference to the pack it started with, as the comment in [app.py](../src/tai/api/app.py) says.

### Decided: document access

**Option (a), inject documents** (decided 13.12). Agents have no tools. For each turn, the turn runner puts the pack files that the agent's role description in pack.yaml names as sources into the user message, along with the relevant run state. `CREATOR_SYSTEM` in [creator.py](../src/tai/bootstrap/creator.py) already says this. Push the pack again so the prompts pick up the new wording.

- The `Sources:` paths are free text in each role's `description`. The turn runner has to parse them, or add a structured `sources:` field to `required_roles` (better).
- `unit_economics` has no `Sources:`. It works from the other experts' numbers in the ledger.
- Chair and critic get the brief and the state, not raw documents. The chair may need the product profile at intake.
- Watch the context size. The free smoke model may not fit all of `data/03_equipment/` or `data/04_market/`.

### Suggested order and acceptance

1. Build components 1 to 3, and run one intake turn by hand.
2. Run intake → screen → verdict on **Idea C** (the trap in `data/05_sample_inputs.md`). It must stop at screen with a confirmed fail and write a `not_valid` `verdict.json` with sourced reasons. This exercises the whole skeleton without debate or plan.
3. Add debate, then plan, then routing of `needs`.
4. Run Ideas A and B end to end, then all 9 product profiles.
5. Switch from the smoke profile to dev or prod for real-quality runs.

## Gotchas

- **Seed:** OpenRouter does not reliably honour `seed`. Do not count on it for reproducibility.
- **Data rules:** `data/` is confidential and gitignored. Send it only to the LLM API, and never contact the companies or suppliers it names.
- **Outputs:** never hand-edit `outputs/`. Fix the system and run it again.
- **Smoke profile:** it uses one free model for every agent. Use it to test plumbing, not to judge quality.
- **LLM gateway:** all LLM traffic goes through OpenRouter. Do not use the Anthropic SDK.
