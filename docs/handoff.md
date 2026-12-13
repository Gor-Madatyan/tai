# Handoff: the sequential, chair-led speaking model

Status as of 13.12.2026. Deadline 16.12; we aim for 15.12.

This handoff replaces the previous one (in git history: `0ff5c39:docs/handoff.md`). It is written for whoever works on the system next. **The new speaking model is built** on branch `speaking-model` and passes the offline tests. The **first smoke runs** (sample C, P02, P01, with the user's approval) worked end to end; they showed long wall times, stalled calls and avoidable retries, which were fixed the same day. A smoke rerun of P01, sample A and sample B after the fixes had no retries and no stalled calls, and P01 took 24% less time (see [First smoke runs](#first-smoke-runs-1312)). Next: the cache check on the dev profile, then the deliverable runs.

Read [CLAUDE.md](../CLAUDE.md) for the hard rules, then [speaking-model.md](speaking-model.md) for the design, and [run-lifecycle.md](run-lifecycle.md) and [turn-layer.md](turn-layer.md) for the code.

## Where things stand

| Layer | State | Code |
|---|---|---|
| Phases, bootstrap, turn layer, orchestrator, output writers, API, CLI | **rebuilt for the new model** (sequential, chair-led) | [orchestrator/](../src/tai/orchestrator/), [bootstrap/](../src/tai/bootstrap/), [run/](../src/tai/run/), [api/](../src/tai/api/) |
| Routing model | built: Perplexity Decider through OpenRouter's Decisions API; the chair routes below 0.6 or on failure | [run/router.py](../src/tai/run/router.py), [inference/openrouter.py](../src/tai/inference/openrouter.py) |
| Offline tests | 20 tests, new model, all pass | [tests/test_orchestrator.py](../tests/test_orchestrator.py) |
| Docs | updated to the new model; [current-state.md](current-state.md) is kept as the **old-model baseline** | [docs/](.) |
| Runs with real models (new model) | smoke profile: sample C, P02, P01 (first runs), then P01, A, B after the fixes; dev profile not yet run | `outputs/dev/20261213-14*`, `-15*` (gitignored) |
| Smoke acceptance of the old model (12 runs) | passed; measured in [current-state.md](current-state.md) | `outputs/dev/` (gitignored; old state format, `GET /runs/{id}` answers 409) |
| Deliverable runs (`outputs/<run_id>/`) | not started; after the first runs of the new model | — |

How the new model decides who speaks: agents speak one at a time, in the order the creator set per phase. The chair opens every phase and moderates after every expert or critic turn: it tells each agent what concerns it, assigns issues, routes questions and picks what happens next. Experts know only the chair. Each agent has one message pool that only grows. At the end of the debate the chair decides the verdict; there are no votes. Details: [speaking-model.md](speaking-model.md).

Why it changed: in the old model experts spoke at once and could not see each other, so the same gap was raised several times (34–54 issues and 76–136 numbers per run). Every expert spoke in every round, all 3 debate rounds ran in all 10 debated runs, and nobody moderated. See [current-state.md](current-state.md).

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

## Defaults the executor applied (not discussed with the user)

These were needed to build the design but were not settled explicitly. They are applied; the user may object to any of them.

| # | Default | Why |
|---|---|---|
| D1 | A **confirmed screen fail still forces `not_valid`** in code and skips the debate. The chair only explains it. | It guarantees sample C (the trap) stays `not_valid`. |
| D2 | After every expert or critic turn in the debate and the plan, the chair takes one **moderation turn**: notes for the agents that should know, issue assignments, a route for a pending question, and the next action (continue, call the critic, skip an expert, end the phase). | The chair needs a turn to write per-agent notes. |
| D3 | A forwarded answer goes back to the asker **word for word**, delivered by code as a message from the chair. | Saves one chair turn per question and avoids loss in the relay. |
| D4 | `state.json` stores each pool **without** its system prompt and first message (the documents are identified by `pack_id`). | Otherwise the documents are stored once per agent. |
| D5 | New caps: `max_turns_per_agent` 15 (ceiling 30); `debate.max_turns` 150 (ceiling 250); `plan.max_turns` 100 (ceiling 200); `debate.max_rounds` 3 passes (ceiling 5); question depth 2 (ceiling 3). | The chair's moderation turns now count too. Adjust after the first runs. |

D6–D18 (the inbox, the critic's final opinion as its end-of-debate review, the chair's exemption from the per-agent cap, who may set each issue status, one question per agent per pass, removing agent ids from what experts see, no moderation in the screen, the checks on the decision, sticky routing by `session_id`, the router's settings, no `pack.yaml` among the documents, no `end_phase` before every debater has spoken, the verdict cap) are listed at the end of [speaking-model.md](speaking-model.md#defaults-added-by-this-page). The places where the build differs from that page's first draft are listed under [Changed while building](speaking-model.md#changed-while-building).

## What was done (13.12)

The handoff's build steps 1–11 are done:

1. **Design page.** [speaking-model.md](speaking-model.md).
2. **Phases and caps** ([phases.py](../src/tai/orchestrator/phases.py)):
   - `Vote`, `tally_votes` and the `votes` step are gone;
   - the chair opens screen, debate and plan, and the critic is a member of the verdict phase;
   - the verdict phase is `critic_final → final_question → final_answer → decide`;
   - the plan phase has `critic_rereview`;
   - the caps were raised (D5), with per-phase ceilings, and `screen.parallel` was added.
3. **Bootstrap:**
   - `Roster.order` per taggable phase, which the creator returns and `validate_roster` checks;
   - every agent gets every document, and `sources` now means primary files;
   - the creator prompt was rewritten: experts' prompts must not name other agents;
   - `context_tokens` is read from the catalog, and the chair's and critic's models need at least 128K;
   - the catalog rule about tools was rewritten;
   - `assemble_pack` resets the built-in phases, so old `roster.json` files still load.
4. **Message pools** ([context.py](../src/tai/run/context.py), [turn.py](../src/tai/run/turn.py), [state.py](../src/tai/run/state.py)):
   - one pool and one inbox per agent;
   - the first message holds all documents (`pack.yaml` excluded), the rules, the primary files, the team (chair and critic only), the idea and the brief;
   - retries run on a temporary copy;
   - the pool stores the applied reply;
   - other agents' ids are removed from text inserted for experts.
5. **Schema** ([schema.py](../src/tai/run/schema.py)):
   - `ask_chair` replaces `needs`;
   - `issue_updates` with `answered`, `resolved`, `data_gap` and `open` replaces `issues_resolved`;
   - experts' issues have no `against_agent`;
   - new payloads: `PhaseOpening`, `Moderation`, `FinalOpinion`, `FinalQuestion`, `FinalAnswer`, `Decision`;
   - the chair's envelope has no claims, numbers or issues;
   - `check_message` takes per-turn `TurnRules`.
6. **Orchestrator** ([orchestrator.py](../src/tai/run/orchestrator.py)):
   - one sequential loop per phase;
   - questions are routed, answered, delivered, and the asker continues, with one nested question allowed;
   - `next` is applied after each turn;
   - a failed chair turn raises `RunFailed`;
   - `asyncio.gather` remained only for `screen.parallel` (since the first smoke runs, also for the answers to the final question).
7. **Routing model:** see the result below.
8. **Persistence and API:**
   - `state.json` is written once, at the end or on failure;
   - `GET /runs/{id}` reads running runs from `app.state.live_runs`, and answers 409 for state files in the old format;
   - `scripts/run_idea.py` reports cached tokens, issues by status and routing.
9. **Outputs:** `verdict.json` has `method` (`chair` or `screen_fail`), `positions`, `critic_final_opinion`, `final_question` and `issues`. Uncited open issues are added to the conditions and uncited `data_gap` issues to the open questions.
10. **Tests:** 15 offline tests:
    - order and no overlapping turns;
    - moderation after every turn;
    - decision-model routing, chair routing, the router down or off;
    - nested questions and the depth cap;
    - skipping, an early `end_phase` rejected, the phase cap;
    - a chair failure fails the run;
    - an expert failure is skipped;
    - the verdict, positions and the code-added conditions;
    - the plan revises on plan-phase issues only, and the re-review runs;
    - the pool prefix invariant, and rejected replies never in a pool;
    - experts never see another agent's id;
    - the roster order and context checks;
    - bare numbers;
    - the API with the live registry.
11. **Docs:** every page in the old step 11 table was updated. [current-state.md](current-state.md) is marked as the old-model baseline.

**Routing model result (13.12):** the user confirmed that `perplexity/pplx-decider-v1.3:free` is on OpenRouter; `typesafe/jev-router` is also listed. It is called through OpenRouter's Decisions API (`POST /api/alpha/decisions`; a `choice` question returns `probabilities` and `confidence`). `TAI_ROUTER_MODEL` sets the model and `off` disables it; `TAI_ROUTER_THRESHOLD` defaults to 0.6.

**Caching result (13.12):** OpenRouter's docs say a manual `provider.order` turns sticky routing off. So instead of pinning a provider, every request carries `session_id = <run_id>:<agent>`. Anthropic models get the top-level `cache_control`, and `Usage` records `cached_tokens` and `cache_write_tokens`. Whether a different `response_format` per step breaks the cache could not be checked offline; it is to-do item 2.

## First smoke runs (13.12)

The user approved runs on the **smoke profile** (every agent on `meta/muse-ember-1.1:free`, the creator on `deepseek/deepseek-v4.1-flash-1017`). One roster was bootstrapped and reused. Runs are in `outputs/dev/` (gitignored).

| Idea | Verdict (method) | Turns (chair) | Wall time | Prompt tokens (cached) | Completion | Issues by status | Questions (routed by) | Retries |
|---|---|---|---|---|---|---|---|---|
| sample C | not_valid (screen_fail) | 6 (3) | 97 s | 234K (0) | 10K | 7 open | 0 | 0 |
| P02 | not_valid (chair) | 25 (13) | 503 s | 1.58M (739K) | 68K | 27 data_gap, 4 resolved | 2 (chair 2) | 4 |
| P01 | conditional (chair) | 59 (28) | 844 s | 4.35M (2.65M) | 118K | 24 data_gap, 6 resolved, 4 open, 3 answered | 5 (decider 1, chair 4) | 7 |
| sample A | stopped by the user mid-debate | — | — | — | — | — | — | — |

What they showed:

- **The model works end to end.** Sample C is still the trap (`raw_material` fails on colour; the critic confirmed). P02 was a screen fail in the old model; this time the critic did not confirm it, and the chair decided `not_valid` after the debate. P01 was a tally `not_valid` in the old model; the chair now decided `conditional`, with a plan. Most missing data ends as `data_gap`, not as open blocking issues.
- **Caching works on the free Meta endpoint:** 61% of P01's prompt tokens and 47% of P02's were cached. Sample C shows 0 because no agent spoke often enough to reuse a prefix.
- **Wall time is about 4× the old model's** (P01: 844 s against 223 s). There are no gaps between turns; it is all model time, about 14 s per turn. The chair's moderation is 23% of it (21 turns, 189 s in P01).
- **Stalled calls.** Sample A's intake call waited 10 minutes and returned a reply cut off after 12 characters; its screen critic got three upstream 504s in a row (about 3.5 minutes each) and was skipped. OpenRouter answers `200` at once and holds the connection while the free upstream stalls, so the 600 s read timeout did not help.
- **Retries cost about 18% of P01's time.** 7 of 59 turns needed a second attempt: experts or the critic "updating" an issue to the status it already had (4 in P01 and P02), cut-offs at `max_tokens` 4000 (2), the critic aiming an issue at the chair (2), the critic marking an issue `answered` (1), an expert resolving an issue it did not open (1), the chair calling the critic when it could not (1).
- **A bug:** P02's verdict cites `t011.t011.n1`: an agent wrote its local number id with its own turn prefix, and code added the prefix again.

**Fixed after the runs (13.12):**

- a **180 s deadline per model call** (`TAI_TURN_TIMEOUT`); a stalled call fails and the turn tries again;
- a **broken (non-JSON) reply** is asked again from the clean messages, without "fix this";
- **slips with a clear intent are fixed by code**, not retried (`normalize_message`, listed in `TurnRecord.adjusted`); an update that keeps an issue's status is applied as a note;
- the **critic's `against_agent`** is an enum of the roster's experts and the critic;
- the **status rules** are spelled out in the experts' and the critic's instructions;
- **token floors** raised to 4000, 8000 and 12000 (low, medium, high effort), also applied at turn time;
- the **final answers** run at the same time, and **`screen.parallel`** is on by default;
- **local number ids** that already carry the turn's prefix are not renamed again; a local id that copies an existing ledger id is rejected;
- 5 new offline tests (20 in all).

**Smoke rerun after the fixes (13.12),** same roster:

| Idea | Verdict (method) | Turns (chair) | Wall time | Prompt tokens (cached) | Completion | Issues by status | Questions (routed by) | Retries | Slips fixed by code |
|---|---|---|---|---|---|---|---|---|---|
| P01 | conditional (chair) | 62 (32) | 644 s | 4.08M (2.92M, 72%) | 109K | 23 data_gap, 12 resolved, 4 open | 2 (decider 1, chair 1) | 0 | 1 |
| sample A | conditional (chair) | 48 (25) | 565 s | 2.83M (2.02M, 71%) | 84K | 15 data_gap, 9 resolved | 2 (decider 2) | 0 | 0 |
| sample B | conditional (chair) | 43 (23) | 528 s | 2.32M (1.72M, 74%) | 71K | 28 data_gap, 4 resolved | 4 (chair 4) | 0 | 0 |

- **P01: 844 s → 644 s** (−24%), with 3 more turns: no retries (7 before), the verdict phase took 30 s (the final answers ran at the same time), and 72% of the prompt tokens were cached (61% before).
- **No stalled call.** The longest turn in the three runs took 28 s. No turn failed and no event was logged.
- **The chair's moderation is now the largest share of the time:** 145–183 s per run (about 30%).
- **The old model was faster on wall time** (A 295 s, B 257 s) because its experts spoke at the same time. The new model makes a similar number of calls (43–62 turns against 39–55 for these ideas; about half of them are now the chair's), opens fewer issues (24–39 against 35–41) and has no open blocking issue at the end of any run (12–14 before).
- **All three are `conditional`**, as in the old model; most missing data now ends as `data_gap` rather than as an open blocking issue. To-do 3 still applies.
- In sample A the chair skipped `raw_material` for the rest of the debate.

## To do

1. **Analyze the new-model runs (next; no API calls).** The runs are in `outputs/dev/` (gitignored; each has `state.json`, `verdict.json`, `roster.json`, and `plan.json` when there is a plan):

   | Run dir | What it is |
   |---|---|
   | `20261213-141602-sample-c` | first smoke run, screen fail (the trap) |
   | `20261213-141755-p02-hair-scalp-clay-md` | first smoke run, `not_valid` by the chair; the critic did not confirm the screen fail |
   | `20261213-142618-p01-face-clay-mask-md` | first smoke run, before the fixes (7 retries) |
   | `20261213-144023-sample-a` | stopped by the user; only `roster.json`, no state |
   | `20261213-151802-p01-face-clay-mask-md` | P01 after the fixes |
   | `20261213-152846-sample-a` | sample A after the fixes |
   | `20261213-153812-sample-b` | sample B after the fixes |

   All of them use the same roster (smoke profile). To reuse it, pass `--roster outputs/dev/20261213-151802-p01-face-clay-mask-md/roster.json`. The old-model baseline runs (`20261213-08*`, `-09*`) are in the same folder; [current-state.md](current-state.md) measures them. `RunState.load(run_dir)` and `report()` in [scripts/run_idea.py](../scripts/run_idea.py) give the summary.

   What to look at:
   - **Verdicts.** Are the reasons, conditions and positions sound, and do they cite the right issues and numbers? Why did P01 move from `not_valid` (old tally) to `conditional`, and why did the critic not confirm P02's screen fail? See to-do 3 on the spread.
   - **The chair.** Are its notes useful and free of agent names to experts? When did it skip an expert (`raw_material` in sample A) or end a phase, and was that right? Its moderation is about 30% of the wall time.
   - **Questions.** 8 questions after the fixes; the decision model routed 3. Check the probabilities in `state.questions` against the threshold of 0.6, and whether the answers helped the asker.
   - **Issues.** Most end as `data_gap`. Check that these are real data gaps and not problems closed too easily, and that `resolved` issues were really resolved by the critic.
   - **Plans.** Quality of the sections, the revisions, and the `open_points`.
   - **Cost drivers.** Prompt size per agent over a run (the chair's and the critic's pools pass 100K), and cached tokens per agent.

2. **Cache check on the dev profile (needs the user's approval: paid API calls).**
   - The smoke rerun after the fixes is done (table above).
   - On the dev profile (paid DeepSeek): check whether a step change (a new `response_format`) drops the cached tokens, per provider, and report it.
   - Optional, if wall time is still too long: let code skip the chair's moderation after a turn that asked nothing, opened no blocking issue and changed no status. This changes the design (the chair would no longer see every turn as it happens), so it needs the user's decision.
3. **What `conditional` means.** In the old model, 9 of 12 smoke runs were `conditional`, because agents marked missing data as blocking. The `decide` task now says that missing data alone is a data gap, not a condition. So far every debated run but P02 is `conditional` (P01, A and B, twice for P01). Check the spread across more ideas and tune the task text if needed.
4. **Tune after the first runs.** Revisit the caps (D5), the router threshold, the moderation prompt (length of the extra text) and the cache TTL. Check that the chair's notes name no agents to experts: rejected attempts show up in `TurnRecord.errors`.
5. **Deliverable runs.** Ideas A, B, C and P01–P09 with `--out outputs`; each run saves its `roster.json`. Before committing `outputs/<run_id>/`, decide what goes in. `state.json` holds the idea text, quotes from `data/` and every pool, and `data/` must never be made public. The safe default is to commit `verdict.json`, `plan.json` and `roster.json` only. **Waiting for the user's answer.**
6. **CLAUDE.md wording.** "The orchestrator is code (a state machine)" still holds: code runs the phases and checks every chair decision. But the chair now decides the verdict. Reword it if the user agrees. **Waiting for the user's answer.**
7. **Merge** branch `speaking-model` into `main` once the first runs look right.

## How to run

These are the current commands. `TAI_ROUTER_MODEL` (default `perplexity/pplx-decider-v1.3:free`, `off` to disable) and `TAI_ROUTER_THRESHOLD` (default 0.6) control question routing.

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

- **Not every model enforces strict schemas.** Fill cosmetic fields in code and reject substantive ones. Rejected replies are kept in `TurnRecord.rejected`, and never enter a pool (retries run on a temporary copy).
- **A failing chair turn fails the run.** Watch the chair's rejected attempts in the first runs (`TurnRecord.errors` on `moderate` turns): a model that keeps naming agents to experts, or proposing `end_phase` too early, will burn its retries.
- **Rosters are not reproducible.** Keep the `roster.json` of the runs you deliver; the script writes it into each run directory.
- **Pools must only grow.** Any edit to an earlier message (renaming ids, trimming, reordering) silently breaks prompt caching and makes runs much more expensive. Append only.
- **Free models stall.** The free Meta endpoint sometimes holds a call for minutes and then returns a 504 inside a `200`, or a reply cut off after a few characters. The 180 s deadline bounds this; on the free profile expect some skipped expert or critic turns when the upstream is busy.
- **Keep `response_format` stable within an agent's pool.** Per-turn enums (for example the chair's allowed `next` actions) would change the schema from turn to turn and may break the prompt cache; normalize or check in code instead.
- **Cache lifetime.** Provider caches expire after a few minutes. In a sequential run an expert may wait longer than that between turns, so expect some cache misses. Measure them; don't guess.
- **Data rules.** `data/` is confidential and gitignored. It may be sent to the LLM API only. Never contact the companies or suppliers named in it.
- **LLM gateway.** All LLM calls go through OpenRouter, including the routing model. Do not use the Anthropic SDK.
