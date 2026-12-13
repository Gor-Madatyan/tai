# Handoff: turn layer built, phase runners next

Status as of 13.12.2026. Deadline 16.12 (target 15.12). Read [CLAUDE.md](../CLAUDE.md) first for the hard rules, and the [README](../README.md) for the API.

## Where the system stands

A client pushes a domain pack. Bootstrap then builds a fixed expert team for it and assigns each agent to phases. The team is kept in memory only and rebuilt on every push; the pack's `team:` rules keep its shape fixed. The phase structure, transition rules and verdict tally exist as pure code.

**Single turns run, but nothing drives a whole run yet.** The turn layer is built: the message schema, the run state and the turn runner, in [src/tai/run/](../src/tai/run/). You run turns one at a time with [scripts/run_turn.py](../scripts/run_turn.py). There are no phase runners and no orchestrator loop, so no `verdict.json` or `plan.json` is written yet. That is the next piece of work.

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

**There is no test suite yet** (no `tests/` directory). All of the checks were ad-hoc scripts.

## How to run

```bash
set -a; source .env; set +a        # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE=smoke
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_pack.py domain_packs/bentonite --data data

# single turns without the server; --save-roster once, then --roster to skip bootstrap
uv run python scripts/run_turn.py domain_packs/bentonite --data data --save-roster /tmp/roster.json --idea sample:C
uv run python scripts/run_turn.py domain_packs/bentonite --data data --roster /tmp/roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks
```

## Turn layer ([src/tai/run/](../src/tai/run/))

### Agreed design (do not reopen)

- **Turn:** one agent speaking once and returning a structured JSON message.
- **Phases:** they keep only the coarse structure (above). All the dynamics happen at the turn level.
- **Requests between agents:** agents never call each other. A message can include `needs: [{agent, question}]`. Code queues that agent's turn, runs it under the same caps, and writes the answer to shared state.
- **Routing:** code decides who speaks next, using the issue tracker and the number ledger. Request chains have a max depth, and there are max turns per phase and per agent.
- **Numbers:** no bare numbers in `verdict.json` or `plan.json`. Every number is `{value, unit, kind, source}`, where kind is fact, inference, assumption or missing.
- **Documents (decided 13.12):** agents have no tools. Code puts the files into the turn message (option (a)).

### Built

- **[schema.py](../src/tai/run/schema.py): the turn message.**
  - Every turn has the same envelope: `summary`, `claims` (text plus `number_ids`), `numbers` (`{id, label, value, unit, kind, source}`), `issues_opened`, `issues_resolved` and `needs`.
  - A turn can also carry one payload for its step. `STEPS` maps each (phase, step, role) to its task text and its payload: `brief`, `screen_check`, `fail_reviews`, `position`, `vote`, `explanation`, `section`, `plan` or `answer`. Critic review steps have no payload; their output is the issues they open.
  - `needs` is left out of steps where asking makes no sense (intake, votes, explain, assemble, critic_confirm).
  - Each step gets its own pydantic model. `strict_json_schema()` turns that model into the JSON schema the model is asked for.
- **[state.py](../src/tai/run/state.py): `RunState`.** It holds the idea, the brief, the number ledger, the issue tracker (with history), the requests between agents, the transcript (`TurnRecord`) and the turn counters. It is saved to `<run_dir>/state.json` after every turn.
  - `check_message` checks a reply against the state. Every number id it cites must exist. `value: null` is allowed only with kind `missing`. A resolved issue must be open. `needs` must name a real agent other than itself or the chair. A vote's blocking issues must be open and blocking. A `fail` screen result needs a failing check.
  - `apply_turn` renames the reply's local number ids `n1` to ledger ids `t<turn>.n1`, gives issues ids `I<n>` and queues requests as `R<n>`. A request deeper than `max_request_depth` is recorded as `dropped`.
  - `check_caps` raises `CapReached`. Failed turns count against the caps.
- **[context.py](../src/tai/run/context.py): the user message.** It has the task, the request being answered, the idea, the brief, the documents, the agents, the ledger, open and resolved issues, a compact view of earlier turns, and the rules.
- **[turn.py](../src/tai/run/turn.py): `run_turn`.**
  - A reply cut off at the token limit is retried with double the token budget.
  - An empty reply is retried fresh.
  - An invalid reply is sent back to the agent with the problems listed.
  - After 3 attempts the turn is recorded as failed and `TurnFailed` is raised.
  - Rejected raw replies are kept in `TurnRecord.rejected`.
- **Sources:** `team.shared_sources` and `required_roles[].sources` in pack.yaml are resolved to paths in [bootstrap/pack.py](../src/tai/bootstrap/pack.py) and stored as `AgentSpec.sources`. A pattern that matches no file gets a 422. The critic gets the sources of the experts in the phase. `Pack` and `build_pack` moved from the API to `tai.bootstrap.pack`.
- **Gap filled in code:** the free model kept leaving `title` out of issues, even under a strict schema. `IssueIn` now fills a missing title from the issue's detail.

### Verified (smoke profile, 13.12)

- Offline, with a fake provider: retries, id renaming, issue and request ids, answering a request, critic sources, a failed turn, caps, and reloading the state.
- Live, on **Idea C**: intake, then both screeners, then `critic_confirm`, each on the first attempt.
  - Both screeners returned `fail` on Fe₂O₃ ~4.5 % (grey-beige colour) against "snow-white is a must".
  - The critic confirmed both fails on that ground only. It kept missing whiteness, heavy-metal and EU data as `unknown`.
  - Every number was labelled, and later turns cited earlier ledger ids.
- An earlier live attempt failed 3 times on the missing issue `title`. That led to the fill-in described above.

## To do

1. **Phase runners and the orchestrator loop** (`src/tai/run/orchestrator.py`). Drive `PhaseSpec.steps` and call `next_phase`.
   - intake: the chair runs `normalize`.
   - screen: each screener runs `checks`. If any check is a fail, the critic runs `critic_confirm`. `screen_failed` is true when at least one fail is confirmed.
   - debate: openings, the critic, rounds until no blocking issue is open or `max_rounds` is reached, votes, then `tally_votes`.
     - Build `Vote` from `msg["vote"]`.
     - A not_valid vote has to cite open blocking issues. Decide what to do if the critic resolves them before the vote.
   - verdict: code tallies the votes. For a screen fail it is `not_valid`, with the confirmed fails as reasons. Pass the label to the chair's `explain` turn through `extra=`.
   - plan: drafts, `critic_review`, revise (`max_revisions`), assemble.
2. **Dispatching requests.** After each turn, run the requests in `state.queued_requests(phase)` as `answer` turns (`run_turn(..., step="answer", request_id=...)`). On `CapReached`, mark the request dropped. Pick a rule for requests to agents outside the phase: today any agent except the chair and the asker may be asked.
3. **Output writers:** `verdict.json` and `plan.json`.
   - Resolve every `number_ids` against the ledger into `{value, unit, kind, source}`.
   - Before writing, scan the output for any bare number and fail the run if there is one.
   - Write real runs to `outputs/<run_id>/`. Dev runs go to `outputs/dev/`, which is gitignored.
4. **Entry point:** `POST /runs`, and/or extend the CLI to run a whole idea. A run holds a reference to its `Pack`.
5. **Acceptance:** Idea C ends at screen with a `not_valid` `verdict.json`. Then Ideas A and B end to end, then all 9 profiles, then the dev or prod model profile.

### Open points

- **Prompt size:** earlier turns are shown as a summary plus claims plus payload. A long debate (up to 50 turns) will make prompts large. Consider showing only the last round and the open issues.
- **Who may resolve an issue:** today any agent can. Consider limiting it to the issue's opener and the critic.
- **System prompts:** a roster saved before 13.12 has system prompts written from the old "pull through tools" wording. Run bootstrap again for real runs.
- **No test suite:** the offline checks were ad-hoc. A `tests/` directory with a fake provider would catch regressions cheaply.

## Gotchas

- **Seed:** OpenRouter does not reliably honour `seed`. Do not count on it for reproducibility.
- **Data rules:** `data/` is confidential and gitignored. Send it only to the LLM API, and never contact the companies or suppliers it names.
- **Outputs:** never hand-edit `outputs/`. Fix the system and run it again.
- **Smoke profile:** it uses one free model for every agent. Use it to test plumbing, not to judge quality.
- **LLM gateway:** all LLM traffic goes through OpenRouter. Do not use the Anthropic SDK.
