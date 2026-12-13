# Handoff: the sequential, chair-led speaking model

Status as of 13.12.2026. Deadline 16.12; we aim for 15.12.

This handoff replaces the previous one (in git history: `0ff5c39:docs/handoff.md`). It is written for whoever implements the next change. It says what exists now, what was decided, and what to build, file by file. **Nothing below is implemented yet.** The other `docs/` pages still describe the current code (as of `4db158a`) and stay true until the code changes.

Before you start, read [CLAUDE.md](../CLAUDE.md) for the hard rules and [run-lifecycle.md](run-lifecycle.md) and [turn-layer.md](turn-layer.md) for how runs work today.

## Where things stand

| Layer | State | Code |
|---|---|---|
| Phases, bootstrap, turn layer, orchestrator, output writers, API, CLI | done for the **current** model | [orchestrator/](../src/tai/orchestrator/), [bootstrap/](../src/tai/bootstrap/), [run/](../src/tai/run/), [api/](../src/tai/api/) |
| Offline tests | 7 tests, current model | [tests/test_orchestrator.py](../tests/test_orchestrator.py) |
| Smoke acceptance (12 runs, free model) | passed; measured in [current-state.md](current-state.md) | `outputs/dev/` (gitignored) |
| **New speaking model (this handoff)** | **designed** in [speaking-model.md](speaking-model.md) (step 1 done), waiting for the user's review; code not started | — |
| Deliverable runs (`outputs/<run_id>/`) | not started; do them **after** the new model | — |

How the current model decides who speaks: each phase is a fixed list of steps. In each step all tagged experts speak at once (concurrently), then the critic, then the chair. Agents can ask each other questions (`needs`), and these are answered in an extra wave after each step. The verdict label is computed by code from expert votes (`tally_votes`).

Why it changes: experts speaking at once cannot see each other, so the same gap is raised several times (34–54 issues and 76–136 numbers per run, mostly duplicate `missing` placeholders). Every expert speaks in every round whether or not anything concerns it; all 3 debate rounds ran in all 10 debated runs. Nobody moderates the debate. See [current-state.md](current-state.md) for the measurements.

## Decisions

These are agreed with the user. Do not change them without asking.

### Who speaks and when

1. **No agent speaks in parallel.** Every turn runs alone, one after another. Exception: a code switch, off by default, may run the screen checks concurrently.
2. **The creator sets the speaking order per phase.** At bootstrap the agent creator tags experts into phases (as now) **and** gives the order in which they speak in each taggable phase (`screen`, `debate`, `plan`).
3. **The chair opens every phase.** Its first turn in a phase writes a separate opening for each agent in that phase, which can differ per agent to reduce anchoring. Then it hands over to the first agent in the order.
4. **Agents know only the chair.** An expert does not know that other agents exist. It sees its own message pool only: the documents, its own earlier turns, and what the chair sends it.
5. **The chair sends every agent the summaries relevant to it**, based on what the other agents said. Code inserts the cited issues and ledger numbers into these summaries word for word (id, value, unit, kind, source), so the chair cannot alter or drop a number's source.
6. **Questions go to the chair only.** An agent can ask the chair a question. The chair picks which agent should answer and forwards the question. The answer goes back to the asker, which then **gets another turn** to continue. One nested question is allowed: an agent answering a forwarded question may itself ask the chair once.
7. **Phase-level order and turn-level questions can coexist.** The creator's order is the main sequence. The chair leaves it only to handle a question, then returns to the order.
8. **The chair decides when an agent has said enough** and skips it for the rest of the phase. Code caps stay as a hard backstop, with higher defaults than today.
9. **A phase ends** when the chair proposes it and no blocking issue is open, or when a cap is reached.

### Routing model

10. **For picking who answers a forwarded question,** use a decision model (Jev or Perplexity Decider, which return calibrated probabilities over fixed options) **if it is available through OpenRouter**. The options are the phase's member ids plus "the chair answers itself". Below a confidence threshold, or if neither model is on OpenRouter, the chair's own model decides. Code checks every choice: the target must be a member of the phase, must not be the asker, and must have turns left. Log every choice in the state.
    - Do **not** call any API outside OpenRouter without the user's approval: CLAUDE.md makes OpenRouter the only LLM gateway.
    - The routing model is used for routing only. It never touches the verdict or issue statuses.

### Critic and verdict

11. **The critic sees everything.** Its pool gets every agent's turn. It speaks when the chair calls it, and code always calls it at the end of each phase.
12. **No formal votes.** The `votes` step, `VoteIn` and `tally_votes` go away.
13. **The chair decides the verdict.** At the end of the debate:
    1. The critic gives its final opinion.
    2. The chair may ask the experts one final question; each answers in order. This is the "indirect voting".
    3. The chair decides `valid`, `conditional` or `not_valid`, and states each agent's final position with the issue ids and ledger numbers it relies on, so the verdict can be traced.
14. **The chair's verdict replaces "code decides the verdict".** That rule was our own design, not a brief requirement. It is stated in [phases.py](../src/tai/orchestrator/phases.py), [harness-optimization.md](harness-optimization.md) and other pages, which must be updated.

### Documents and pools

15. **Every agent gets all documents**, once, as the first message of its pool (after the system prompt). Nothing is re-injected per turn.
16. **Each agent has one message pool for the whole run, and it only grows.** Each turn appends one user message (the turn's input) and one assistant message (the accepted reply). The prefix never changes, so provider prompt caching stays valid. There is no per-phase reset and no trimming.
17. **Role focus comes from stricter system prompts**, not from limiting documents. The creator's instructions must make each agent's scope explicit, and say to leave other areas alone.

### State and failure

18. **The issue list stays** (a light one), because the verdict and plan need to know what is still open. Statuses: `open`, `answered`, `resolved`, `data_gap`.
19. **The number ledger stays unchanged**, with the "no bare numbers" rule and the output guard.
20. **Everything lives in memory during a run. There is no resume.** `state.json` is written once, at the end of the run or when it fails, for the audit trail.
21. **If a chair turn fails, the run fails** with a clear exception. This is an MVP, but outputs must still meet the quality bar. An expert or critic turn that fails is logged and skipped, as now.
22. **Limits go up.** The current caps were sized for the parallel model, and the chair now handles stopping.

### Included cheap fixes

23. **Plan revise reacts only to issues raised in the plan phase**, not to debate issues the plan cannot fix.
24. **The critic re-reviews revised plan sections.**

## Defaults the executor applies (not discussed with the user)

These are needed to build the design but were not settled explicitly. Apply them, and list them in your report so the user can object.

| # | Default | Why |
|---|---|---|
| D1 | A **confirmed screen fail still forces `not_valid`** in code and skips the debate. The chair only explains it. | It guarantees sample C (the trap) stays `not_valid`. I asked the user and got no answer. |
| D2 | After every expert turn the chair takes one **moderation turn**. It writes the notes for the agents that should know, assigns new issues to agents, routes a question if there is one, and picks the next action: next in order, call the critic, skip an agent, or propose ending the phase. | The chair needs a turn to write per-agent summaries. One turn per expert turn is the simplest rule that keeps every agent informed. |
| D3 | A forwarded answer goes back to the asker **word for word**, delivered by code as a message from the chair. The chair spends no extra LLM turn relaying it. | Saves one chair turn per question and avoids loss in the relay. |
| D4 | `state.json` stores each pool **without** its document message (the documents are identified by `pack_id`). | Otherwise the documents are stored once per agent. |
| D5 | New caps: `max_turns_per_agent` default 15 (ceiling 30); `debate.max_turns` 150 (ceiling 250); `plan.max_turns` 100 (ceiling 200); `debate.max_rounds` 3 passes (ceiling 5); request depth 2 (ceiling 3). | The chair's moderation turns now count too. Adjust after the first runs. |

More defaults (D6–D18), added while writing the design page, are listed at the end of [speaking-model.md](speaking-model.md#defaults-added-by-this-page).

## What to build

Work in this order. Run the offline tests after each step.

### 1. Design page (done, 13.12)

Write `docs/speaking-model.md` from the Decisions above: the per-phase sequence, what each pool contains, the chair's moderation turn, routing, and the verdict. Link it from [docs/README.md](README.md). Show it to the user before coding.

### 2. Phases and caps ([orchestrator/phases.py](../src/tai/orchestrator/phases.py))

- Remove `Vote` and `tally_votes`, and the `votes` step from `DEBATE`.
- Change the `VERDICT` phase steps to `critic_final -> final_question -> decide`. The voters field goes. Update the purpose texts, which the creator reads.
- Add a `chair` opening step to `SCREEN`, `DEBATE` and `PLAN`.
- Add the critic re-review to `PLAN`: `open -> drafts -> critic_review -> revise -> critic_rereview -> assemble`.
- Apply the new cap defaults and ceilings (D5). Add the setting `screen.parallel: false`.
- `next_phase` keeps its shape. VERDICT → PLAN unless the chair's label is `not_valid`.

### 3. Bootstrap: speaking order, documents, context check ([bootstrap/](../src/tai/bootstrap/))

- **Speaking order.** `Roster` gets `order: dict[PhaseId, list[str]]` for each taggable phase. The creator returns it, and `validate_roster` checks that each list contains exactly that phase's tagged experts, once each. Add it to `roster_schema` and to the creator prompt. Pinned phases from `required_roles` still apply, and the order is then validated against the pinned membership.
- **Documents.** Every agent now gets every pack file. Keep `sources` and `shared_sources` in the format, but they now mean "this agent's own area": they are named in the agent's first message as its primary files. Change the creator instructions accordingly, and require system prompts that state the agent's scope and tell it to leave other areas alone.
- **Context check.** Code must read `context_tokens` from [model_catalog.yaml](../config/model_catalog.yaml); today [config.py](../src/tai/bootstrap/config.py) does not. Reject a roster whose chair or critic model has less than 128K context. (Every model in the catalog now has about 1M, so this is a guard, not a filter.)
- **Catalog text.** Rewrite the `rules` lines in all three catalog files that the new model contradicts. For example, "never send the full pack to every agent; roles pull docs via tools" becomes "every agent gets all documents once".

### 4. Message pools ([run/context.py](../src/tai/run/context.py), [run/turn.py](../src/tai/run/turn.py), [run/state.py](../src/tai/run/state.py))

- Add a `Pool` per agent to the run state: a list of `Message`.
- **First message.** For every agent, the first message holds the rules, all documents, and the agent's own primary files named.
  - Expert first messages do not list the other agents.
  - The chair's and critic's first messages do list the roster: they know everyone.
  - The idea text goes in the first message too. The brief is appended when intake finishes.
- **Each turn** appends:
  - one user message: the phase and step, the task text, the chair's opening or notes for this agent, the code-inserted issues and numbers, any answer to its question, and any `extra`;
  - one assistant message: the **applied** reply, with ledger ids and issue ids, not local `n1` ids, so later turns cite correctly.
- **Retries do not touch the pool.** A rejected attempt is retried on a temporary copy (pool + bad reply + error list). Only the accepted reply is appended. Rejected replies stay in `TurnRecord.rejected`, as now.
- **Critic and chair pools** also get every other agent's applied turn, appended as a user message ("t012 from `market_pricing`: ...").
- `build_user_message` is replaced by a builder for the **per-turn** message only. The documents, ledger dump and earlier-turns sections disappear from it. Also remove the `### Agents` list for experts.
- **Caching:**
  - ~~Pin one upstream provider per model~~ Checked 13.12: OpenRouter's docs say a manual `provider.order` turns sticky routing off. Send a `session_id` per pool instead, so OpenRouter keeps the conversation on one provider (D14 in [speaking-model.md](speaking-model.md#caching)).
  - Anthropic models (Haiku in the catalog) need explicit `cache_control` breakpoints. Put one on the document message.
  - Extend `Usage` in [inference/base.py](../src/tai/inference/base.py) and the OpenRouter parser with cached prompt tokens, so the effect can be measured.
  - Check whether a different `response_format` per step breaks the cache for each provider in the catalog. Report what you find.
- **Pool invariant test.** After every turn, the agent's previous pool is an exact prefix of its new pool.

### 5. Messages and schema ([run/schema.py](../src/tai/run/schema.py))

- **Replace `needs`** with `ask_chair: str | null` (one question per turn) on expert and critic steps. Remove the `Need` model.
- **`IssueIn`.** Experts cannot set `against_agent`, because they do not know other agents. The chair sets it in its moderation turn (D2); the critic, which knows the roster, may set it. Add `phase` to `Issue`, taken from the opening turn. Add the statuses `answered` and `data_gap`.
- **New chair payloads:**
  - `PhaseOpening`: one opening per agent (`agent`, `text`, `issue_ids`, `number_ids`).
  - `Moderation`:
    - notes per agent (`agent`, `text`, `issue_ids`, `number_ids`)
    - issue assignments (`issue_id`, `against_agent`)
    - an optional route for a pending question (`to_agent`, or `self` to answer it directly)
    - `next`: `continue`, `call_critic`, `skip_agent` (with the agent id), or `end_phase`
  - `FinalQuestion`: one question to all experts, or none.
  - `Decision`:
    - the verdict `label`
    - `reasons`, `conditions` and `open_questions` (as `Explanation` today)
    - `positions`: per agent, a stance with `issue_ids` and `number_ids`
- **Critic:** a `final_opinion` payload: the recommended label, plus reasons with ids.
- **Keep** `Position` (with `leaning`): the chair reads these as the experts' stances.
- **Remove** `VoteIn` and the `votes` step. Remove the `answer` step's reliance on `needs`: an `answer` turn now answers the chair's forwarded question.
- **Check rules** ([state.py](../src/tai/run/state.py) `check_message`):
  - a chair `Moderation` must name only phase members;
  - `skip_agent` cannot skip the critic;
  - `end_phase` is rejected while a blocking issue is open, unless a cap is reached;
  - the `Decision` may cite only ledger numbers and existing issue ids.

### 6. The orchestrator ([run/orchestrator.py](../src/tai/run/orchestrator.py))

Rewrite the phase runners as one sequential loop per phase. Remove `asyncio.gather` and `dispatch`.

```
intake:  chair normalize (as now)
screen:  chair open -> screeners in creator order (or concurrently if screen.parallel)
         -> critic_confirm if any fail -> confirmed fail => verdict with D1
debate:  chair open
         for pass in 1..max_rounds:
             for agent in creator order, minus agents the chair skipped:
                 agent turn -> while ask_chair and depth allows:
                                   route (decision model or chair) -> target answers
                                   -> answer appended to asker's pool -> asker turn again
                 chair moderation turn (D2) -> maybe call critic / skip / end phase
             stop if the chair proposed end_phase and no blocking issue is open
         critic end-of-phase review
verdict: (D1 path: chair explains the forced not_valid)
         critic_final -> chair final_question (optional) -> experts answer in order -> chair decide
plan:    chair open -> planners draft in order (with moderation turns)
         -> critic_review -> revise (only agents with open plan-phase issues against them)
         -> critic_rereview of revised sections -> chair assemble
```

- A chair turn that fails raises `RunFailed` (decision 21). An expert or critic turn that fails is logged in `state.events` and skipped.
- `RunState` adds:
  - `verdict_method: "screen_fail" | "chair"`
  - `routing: list[...]` (each route: question, candidates and probabilities if from the decision model, choice, who chose)
  - `skipped_agents` per phase
- **Remove the asyncio comments and gotchas.** With no concurrency, `apply_turn` races are no longer possible, except under `screen.parallel`.

### 7. Routing model

1. List OpenRouter models and look for Jev or Perplexity Decider.
2. **If one is there:** add a small `Router` in a new module. It calls the model through the existing OpenRouter provider with the options and returns the probabilities. Below a threshold (start at 0.6), the chair's moderation turn decides instead.
3. **If neither is there:** the chair's moderation turn always routes. Do not add another gateway without asking the user (CLAUDE.md).

Record the result in this handoff.

**Result (13.12):** the user confirmed that `perplexity/pplx-decider-v1.3:free` is on OpenRouter; `typesafe/jev-router` is also listed. The Decider is called through OpenRouter's Decisions API (`POST /api/alpha/decisions`, a `choice` question returns `probabilities` and `confidence`), so step 2 of this section applies. The design is in [speaking-model.md](speaking-model.md#the-decision-model).

### 8. Persistence and API

- `run_idea` keeps the state in memory and calls `state.save` only at the end and on failure. Remove the per-turn saves in `run_turn` and the orchestrator.
- `GET /runs/{id}` ([api/runs.py](../src/tai/api/runs.py)) today reads `state.json` from disk. For a run in progress there is none, so read the live `RunState` from an in-memory registry on `app.state`, and fall back to disk for finished runs.
- `scripts/run_idea.py` reports the same way.

### 9. Outputs ([run/outputs.py](../src/tai/run/outputs.py))

- `verdict.json` gains `method: "chair" | "screen_fail"`, `positions` from the `Decision`, and the critic's final opinion.
- Conditions and open questions also include every issue with status `data_gap` or still `open` that the chair did not mention. Code adds these, so nothing open is lost.
- The bare-number guard is unchanged and must pass.

### 10. Tests ([tests/test_orchestrator.py](../tests/test_orchestrator.py))

Rewrite the fake-provider tests for the new flow. Cover at least:
- **Order:** turns follow the creator's order, and no two turns overlap.
- **Questions:** `ask_chair` is routed, the answer lands in the asker's pool, and the asker speaks again. Nested depth is capped.
- **Skipping:** `skip_agent` removes the agent for the rest of the phase. Caps still stop a chair that never ends the phase.
- **Screen fail:** forces `not_valid` and skips the debate (D1).
- **Verdict:** the chair's `Decision` drives the label and `next_phase`; `not_valid` → no plan.
- **Chair failure:** a failing chair turn fails the run, with `state.json` written.
- **Pools:** the pool prefix invariant holds, rejected attempts are never in a pool, and experts never see other agent ids.
- **Plan:** revise targets only plan-phase issues, and the critic re-review runs.
- **Bare numbers:** the guard still passes on both outputs.

### 11. Docs (part of the same change, per CLAUDE.md)

| Page | What changes |
|---|---|
| `docs/speaking-model.md` (new) | The design (step 1), updated to what was built |
| [architecture.md](architecture.md) | Data flow: pools instead of one shared transcript; routing; the chair decides the verdict |
| [bootstrap.md](bootstrap.md) | Speaking order, all documents to every agent, the context check, the new meaning of `sources` |
| [run-lifecycle.md](run-lifecycle.md) | Rewrite: the sequential loop, moderation, questions, critic calls, the verdict, persistence once at the end |
| [turn-layer.md](turn-layer.md) | Rewrite: pools, the per-turn message, `ask_chair`, the new payloads and checks |
| [current-state.md](current-state.md) | Mark it as measured on the **old** model; add new measurements after the first runs |
| [harness-optimization.md](harness-optimization.md) | Levers 1, 2, 3, 5 and 8 are now done or obsolete; the ground rule "code decides the verdict label" is replaced; update the config/doc gap table |
| [docs/README.md](README.md) | Reading order (add the new page), glossary (chair, critic, expert, request, votes, pool, moderation), the "as of commit" line |
| Root [README](../README.md) | Pack format (`phases:` settings), `roster.json` `order`, the `GET /runs/{id}` behaviour, `verdict.json` fields |
| [CLAUDE.md](../CLAUDE.md) | "The orchestrator is code (a state machine)" still holds: code runs the phases and checks every chair decision. Reword it if the user agrees. |
| This handoff | Move finished items out of "To do", record what changed, update the status date |

## To do after the new model works

1. **Measure.** Bootstrap once on the dev profile, save the roster, and run sample C, P02, P01 and two conditional ideas. Compare these with [current-state.md](current-state.md):
   - turns, tokens and cached tokens, and wall time;
   - issues;
   - the verdict spread.

   Expect about 10–15 minutes per run (estimate: about 70–80 sequential turns including the chair's moderation turns).
2. **What `conditional` means.** In the old model, 9 of 12 smoke runs were `conditional`, because agents mark missing data as blocking. With the `data_gap` status and the chair deciding, the chair's `decide` task must state when `conditional` applies (concrete, reachable conditions) and when missing data alone is not enough. Check the spread in the first runs.
3. **Deliverable runs.** Ideas A, B, C and P01–P09 with `--out outputs`; each run saves its `roster.json`. Before committing `outputs/<run_id>/`, decide what goes in: `state.json` holds the idea text, quotes from `data/` and the pools, and `data/` must never be made public. The safe default is to commit `verdict.json`, `plan.json` and `roster.json` only.

## How to run

These are the current commands. They stay the same unless the API changes in step 8.

```bash
set -a; source .env; set +a    # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE

uv run pytest                  # offline, no API calls
uv run python scripts/run_idea.py domain_packs/bentonite --data data --save-roster /tmp/roster.json --idea sample:C
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster /tmp/roster.json --idea P01

# Server: runs go to TAI_RUNS_DIR (default outputs/dev)
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_pack.py domain_packs/bentonite --data data
curl -X POST localhost:8000/runs -H 'content-type: application/json' -d '{"idea": "...", "idea_source": "note"}'
```

## Gotchas

- **Not every model enforces strict schemas.** Fill cosmetic fields in code and reject substantive ones. Rejected replies are kept in `TurnRecord.rejected`, and must never enter a pool.
- **Rosters are not reproducible.** Keep the `roster.json` of the runs you deliver; the script writes it into each run directory.
- **Pools must only grow.** Any edit to an earlier message (renaming ids, trimming, reordering) silently breaks prompt caching and makes runs much more expensive. Append only.
- **Cache lifetime.** Provider caches expire after a few minutes. In a sequential run an expert may wait longer than that between turns, so expect some cache misses. Measure them; don't guess.
- **Data rules.** `data/` is confidential and gitignored. It may be sent to the LLM API only. Never contact the companies or suppliers named in it.
- **LLM gateway.** All LLM calls go through OpenRouter, including the routing model. Do not use the Anthropic SDK.
