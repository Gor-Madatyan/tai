# Handoff: the sequential, chair-led speaking model

Status as of 13.12.2026. Deadline 16.12; we aim for 15.12.

This handoff replaces the previous one (in git history: `0ff5c39:docs/handoff.md`). It is written for whoever works on the system next. **The new speaking model is built** on branch `speaking-model` and passes the offline tests. The **first smoke runs** (sample C, P02, P01, with the user's approval) worked end to end; they showed long wall times, stalled calls and avoidable retries, which were fixed the same day. A smoke rerun of P01, sample A and sample B after the fixes had no retries and no stalled calls, and P01 took 24% less time (see [First smoke runs](#first-smoke-runs-1312)). The analysis of those runs showed that the outputs did not match the brief's format and that the chair's free wording contradicted its own label, so on the same day the **output format, the verdict rule and the wording checks** were rebuilt (see [Output format and the verdict rule](#output-format-and-the-verdict-rule-1312)); committed with the P0 fixes as `9637a2f`. A smoke run of the new format (P01, P02, samples A, B, C) gave consistent labels: P01 and P02 now agree (see [Smoke run of the new format](#smoke-run-of-the-new-format-1312)). It also showed 4–6 retries per debated run and plans with no money figures. The screen-fail reason effects were corrected. The user then judged that most of the remaining problems come from an under-engineered harness, not from missing post-processing, and asked for a proposal: see [Harness contract proposal](#harness-contract-proposal-1312). After the typed plan fields, a new roster and a smoke run of the same five ideas, retries fell from 20 to 4 and the labels held, but the plans still had no money figures (see [Smoke run of the typed plan fields](#smoke-run-of-the-typed-plan-fields-1312)). With money estimates allowed to rest on general industry knowledge, every plan now has price, cost, CAPEX and payback, with consistent arithmetic (see [Smoke run of the money estimates](#smoke-run-of-the-money-estimates-1312)).

**Latest review, 13.12.2026.** [Making the harness deterministic and removing retries](harness-determinism.md) reviews A–G and the older optimization list. It verifies the 20 extra attempts and reproduces timing, status and output failures offline. The new target is zero automatic retries. **Its P0 fixes are done** (see [P0 fixes from the determinism review](#p0-fixes-from-the-determinism-review-1312)); its build steps are not. The user also approved labelled financial assumptions (proposal E). They are built together with typed plan fields (proposals A, C, D; see [Typed plan fields and labelled assumptions](#typed-plan-fields-and-labelled-assumptions-1312)), but take full effect only with a new roster (to-do 2).

**Start here (next session).**
- 13.12's work is on `main` (branch `speaking-model` was merged and deleted): the output format and P0 fixes (`9637a2f`), typed plan fields and labelled assumptions, the one-page brief, the roster contract, the typed-plan smoke run and its fixes (`65c174b`), the money estimates (`db6c915`) and the public-field validation (see [the last section](#public-field-validation-decisions-and-merge-1312)). `uv run pytest` gives 43 passing tests. Ask the user before each commit.
- The latest runs are in `outputs/dev/money-1312/<input_id>/` (before them: `outputs/dev/typed-1312/`) (gitignored; `trace/state.json` has every turn, rejected replies in `TurnRecord.rejected`, and per-run logs `log-<id>.txt` sit one level up). See [Smoke run of the money estimates](#smoke-run-of-the-money-estimates-1312).
- The current roster is `outputs/dev/money-1312/roster.json` (contract `2026-12-13.money-estimates`, smoke profile); the typed-plan roster and every older one are refused.
- Money figures: the user decided (13.12) that an assumption may rest on general industry knowledge, labelled as such; built and smoke-run, see [Smoke run of the money estimates](#smoke-run-of-the-money-estimates-1312).
- Do not run the harness without the user's approval: every run makes API calls.

Read [CLAUDE.md](../CLAUDE.md) for the hard rules, then [speaking-model.md](speaking-model.md) for the design, and [run-lifecycle.md](run-lifecycle.md) and [turn-layer.md](turn-layer.md) for the code.

## Where things stand

| Layer | State | Code |
|---|---|---|
| Phases, bootstrap, turn layer, orchestrator, output writers, API, CLI | **rebuilt for the new model** (sequential, chair-led) | [orchestrator/](../src/tai/orchestrator/), [bootstrap/](../src/tai/bootstrap/), [run/](../src/tai/run/), [api/](../src/tai/api/) |
| Routing model | built: Perplexity Decider through OpenRouter's Decisions API; the chair routes below 0.6 or on failure | [run/router.py](../src/tai/run/router.py), [inference/openrouter.py](../src/tai/inference/openrouter.py) |
| Offline tests | 42 tests, new model, all pass | [tests/test_orchestrator.py](../tests/test_orchestrator.py) |
| Docs | updated to the new model; [current-state.md](current-state.md) is kept as the **old-model baseline** | [docs/](.) |
| Runs with real models (new model) | smoke profile: sample C, P02, P01 (first runs), then P01, A, B after the fixes, then P01, P02, A, B, C in the new format, then the same five with typed plan fields, then with money estimates (a new roster each time); dev profile not yet run | `outputs/dev/20261213-14*`, `-15*`, `outputs/dev/newfmt-1312/`, `typed-1312/`, `money-1312/` (gitignored) |
| Smoke acceptance of the old model (12 runs) | passed; measured in [current-state.md](current-state.md) | `outputs/dev/` (gitignored; old state format, `GET /runs/{id}` answers 409) |
| Output format, verdict rule, wording checks | built 13.12 (brief's files and fields, code sets the label, lint); smoke-run on 5 ideas; committed (`9637a2f`) |
| Harness contract and retry removal | Reviewed 13.12. P0 fixes, typed plan fields and labelled assumptions done; the rest of build steps 1–6 pending. | [Implementation plan](harness-determinism.md) |
| Deliverable runs (`outputs/<input_id>/`, `--deliver`) | not started; after a smoke rerun of the new format | — |

How the new model decides who speaks: agents speak one at a time, in the order the creator set per phase. The chair opens every phase and moderates after every expert or critic turn: it tells each agent what concerns it, assigns issues, routes questions and picks what happens next. Experts know only the chair. Each agent has one message pool that only grows. At the end of the debate code sets the label from the issue list, and the chair writes the reasons and the changes needed; there are no votes. Details: [speaking-model.md](speaking-model.md).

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

> **Superseded on 13.12 (agreed with the user, items 1–3 of the output proposal).** The label is again set by code, now from the issue list: a confirmed screen fail or an `infeasible` blocking issue gives `not_valid`, a standing blocking issue gives `valid_with_changes`, otherwise `valid`. `conditional` is renamed `valid_with_changes`. The chair keeps the final question and writes the reasons, the changes needed and the positions, which code checks for coverage and wording. See [Output format and the verdict rule](#output-format-and-the-verdict-rule-1312).

### Documents and pools

15. **Every agent gets all documents**, once, as the first message of its pool (after the system prompt). Nothing is re-injected per turn.
16. **Each agent has one message pool for the whole run, and it only grows.** Each turn appends one user message (the turn's input) and one assistant message (the accepted reply). The prefix never changes, so provider prompt caching stays valid. There is no per-phase reset and no trimming.
17. **Role focus comes from stricter system prompts**, not from limiting documents. The creator's instructions must make each agent's scope explicit, and say to leave other areas alone.

### State and failure

18. **The issue list stays** (a light one), because the verdict and plan need to know what is still open. Statuses: `open`, `answered`, `resolved`, `data_gap`, and since 13.12 `infeasible` (no change can fix it, backed by a `fact` number). Since 13.12 every issue is also `about` the `idea` or the `record` (a miscitation, a duplicate number); record issues are always minor and should stay out of the verdict. See the [remaining citation gap](harness-determinism.md#what-the-handoff-understates).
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
9. **Outputs (replaced on 13.12, see [below](#output-format-and-the-verdict-rule-1312)):** `verdict.json` had `method` (`chair` or `screen_fail`), `positions`, `critic_final_opinion`, `final_question` and `issues`. Uncited open issues are added to the conditions and uncited `data_gap` issues to the open questions.
10. **Tests:** 15 offline tests (27 after the output-format work, 37 after the P0 fixes, 40 after the typed plan fields, 41 with the one-page brief, 42 with the roster contract):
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

**Caching result (13.12):** OpenRouter's docs say a manual `provider.order` turns sticky routing off. So instead of pinning a provider, every request carries `session_id = <run_id>:<agent>`. Anthropic models get the top-level `cache_control`, and `Usage` records `cached_tokens` and `cache_write_tokens`. Whether a different `response_format` per step breaks the cache could not be checked offline; it is to-do item 6.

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
- the **final answers** run at the same time, and **`screen.parallel`** is on by default (turned off again by the [P0 fixes](#p0-fixes-from-the-determinism-review-1312));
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
- **All three are `conditional`**, as in the old model; most missing data now ends as `data_gap` rather than as an open blocking issue. The analysis below explains why.
- In sample A the chair skipped `raw_material` for the rest of the debate.

## Output format and the verdict rule (13.12)

### What the analysis of the runs found

The runs analysed are in `outputs/dev/` (gitignored; each has `state.json`, `verdict.json`, `roster.json`, and `plan.json` when there is a plan). They were written in the old output format, before this change.

| Run dir | What it is |
|---|---|
| `20261213-141602-sample-c` | first smoke run, screen fail (the trap) |
| `20261213-141755-p02-hair-scalp-clay-md` | first smoke run, `not_valid` by the chair; the critic did not confirm the screen fail |
| `20261213-142618-p01-face-clay-mask-md` | first smoke run, before the fixes (7 retries) |
| `20261213-144023-sample-a` | stopped by the user; only `roster.json`, no state |
| `20261213-151802-p01-face-clay-mask-md` | P01 after the fixes |
| `20261213-152846-sample-a` | sample A after the fixes |
| `20261213-153812-sample-b` | sample B after the fixes |

All of them use the same roster (smoke profile). To reuse it, pass `--roster outputs/dev/20261213-151802-p01-face-clay-mask-md/roster.json`. The old-model baseline runs (`20261213-08*`, `-09*`) are in the same folder; [current-state.md](current-state.md) measures them.

- **Why P01, A and B were all `conditional`.** The data pack has no lab data on whiteness, heavy metals, microbiology or swelling, no equipment prices and no cat-litter prices, and the agents cannot search the web. Every idea hits the same gaps and nothing is proven impossible, so the label mostly measured how thin the data is. For these three ideas `valid_with_changes` is a fair answer, and it matches the brief's own example (heavy metals missing → valid with changes).
- **P02 was inconsistent.** It is almost the same case as P01, with the same gaps, but the chair chose `not_valid` with no conditions. The chair could pick either label for the same facts.
- **The substance was good, the wording was not.** The reasons cited numbers and the conditions were concrete, and the critic overturned passes that were too generous. But P01's reasons began "Not valid on current evidence because…" under a `conditional` label; bookkeeping ("miscited ledger number", "duplicated ledger entries") appeared as conditions; 19 of the 99 `fact` numbers gave their source as just `input`; no number was an `assumption`, so the plans had no capacity target, price or payback.
- **The outputs did not match the brief.** The label was `conditional`, verdict.json lacked `input_id`, `agents` and `rounds`, plan.json was free-form sections, `agent_log.jsonl` and `brief.md` were not written, and the runs went to `outputs/dev/<timestamp>-<slug>/`.

### What changed

The user agreed to items 1–3 of the proposal; item 4 (code computes and checks numbers) was declined for now, and item 5 (seed and a stability script) is waiting for the user. The principle: the model fills small typed slots, and code sets the label, picks what goes in each file and writes the frame of every sentence.

1. **Output format matches the brief** ([run-lifecycle.md](run-lifecycle.md#outputs)).
   - Code writes four files: `verdict.json` (`input_id`, `verdict`, `reasons`, `blocking_issues`, `changes_needed`, `agents`, `rounds`, plus our extras), `plan.json` (`process_steps`, `equipment`, `capacity_target`, `packaging`, `finance`), `agent_log.jsonl` (`time`, `agent`, `to`, `message`, `cites`) and the one-page `brief.md`.
   - Every plan field has one owner, set in `pack.yaml` under `phases.plan.owners`; each planner's section schema has its own fields only, and code assembles plan.json. The chair's `assemble` writes only a summary.
   - Number objects carry `how` (inference), `why` (assumption) or `what_would_resolve_it` (missing). A `fact` source must name a pack file; code turns `input` into the idea's source (`data/05_sample_inputs.md, Idea B`, a profile path, or `idea text`).
   - `--deliver` writes `outputs/<input_id>/` (`P01`, `IDEA-B`, …) with the four files; `state.json` and `roster.json` go to its `trace/` folder, which is gitignored. That settles what to commit: the four files, never `trace/`.
2. **Code sets the label from the issue list** ([speaking-model.md](speaking-model.md#the-verdict)). A confirmed screen fail or an `infeasible` blocking idea issue → `not_valid`; a standing (`open`, `answered`, `data_gap`) blocking idea issue → `valid_with_changes`; otherwise `valid`. `infeasible` needs a `fact` number and cannot be set after the critic's final review; the critic can reopen it. Issues about the record are minor and do not affect the label. The chair's decision must cite, together, every issue behind the label, and its changes (typed: `lab_test`, `supplier_quote`, …) must cover every standing blocking issue.
3. **Clean wording** ([turn-layer.md](turn-layer.md#checking-a-reply), [lint.py](../src/tai/run/lint.py)). The checks cover selected decision and plan fields with some exceptions for names and claims. The intended rules are no verdict words, no internal or agent ids, no hedges, no Cyrillic, a word cap per field, and every quantity must be the value of a number the text cites. A failure is retried with feedback; on the last attempt a reply whose only problems are wording problems is accepted, and the problems are kept in `TurnRecord.warnings`. Code writes the frame for the label and changes. The wording checks cannot establish semantic agreement.

### Checked offline against the real runs

The new checks were replayed on the states of P01, A and B (no API calls):
- no `fact` number would be rejected for its source; the 19 sourced `input` are now completed by code;
- the wording check flags the contradicting verdict words in 5 of 5 P01 reasons, 2 of 3 for A and 1 of 6 for B, plus one reason over the length cap.

### Smoke run of the new format (13.12)

The user approved it. Same roster and profile as the runs above (`--roster outputs/dev/20261213-151802-p01-face-clay-mask-md/roster.json`), with `--deliver --out outputs/dev/newfmt-1312`, so each idea has its own folder (`P01/`, `P02/`, `IDEA-A/`, `IDEA-B/`, `IDEA-C/`) with the four files and `trace/`. Three runs ran at the same time (C then P01, A then B, and P02); no call stalled.

| Idea | Label before (method) | Label now (method) | Turns (chair) | Wall time | Cached prompt | Issues by status | Retries | Brief words |
|---|---|---|---|---|---|---|---|---|
| sample C | not_valid (screen_fail) | **not_valid** (screen_fail) | 6 (3) | 75 s | 35% | 3 open, 2 data_gap | 1 | 436 |
| P02 | not_valid (chair) | **valid_with_changes** | 56 (29) | 653 s | 75% | 18 data_gap, 7 resolved, 2 open, 1 answered | 4 | 1078 |
| P01 | conditional (chair) | **valid_with_changes** | 60 (31) | 733 s | 79% | 24 data_gap, 10 resolved, 4 open, 1 answered | 6 | 1111 |
| sample A | conditional (chair) | **valid_with_changes** | 63 (30) | 634 s | 60% | 15 data_gap, 10 resolved, 3 open | 5 | 1279 |
| sample B | conditional (chair) | **valid_with_changes** | 58 (30) | 620 s | 85% | 16 data_gap, 14 resolved, 1 open | 4 | 1328 |

"Before" is the last earlier run of each idea (P02 and C: the first smoke runs; P01, A, B: the rerun after the fixes).

What it showed:

- **The labels are consistent.** P01 and P02, almost the same case with the same gaps, now both get `valid_with_changes`; before, the chair gave P02 `not_valid` with no conditions. No issue ended `infeasible`; every blocking issue still standing is a data gap with a typed change (7–8 changes per debated idea). Sample C is still the trap, with no plan and no changes.
- **The reasons passed the wording checks.** A later audit found record issue references in the critic’s opinion in P01 and P02, and ledger IDs in issue details in A, B and P01. No reply needed the last-attempt acceptance: `TurnRecord.warnings` is empty in all five runs.
- **The cost is more retries.** 4–6 per debated run (0 in the rerun before), almost all in plan sections: `claims` items over 20 words or naming ledger ids (the `regulatory_compliance` planner in every run), the word "conditional" in a process step or capacity reason, and competitor prices cited from numbers that are not facts. Wall time rose 10–17% (P01 644 → 733 s, A 565 → 634 s, B 528 → 620 s); part of it is the three runs sharing the free endpoint.
- **A bug in the screen-fail reasons.** After a screen fail every reason is shown as "Rules it out", including sample C's reasons that only say lab data and the EU route are missing (`_effect` in [outputs.py](../src/tai/run/outputs.py) returns `rules_out` for every reason when the method is `screen_fail`). **Fixed the same day:** after a screen fail a reason is `rules_out` only if it cites a `fact` or `inference` number, otherwise `also_unknown` ("Also unknown" in the brief); replayed on sample C, its two missing-data reasons become `also_unknown`.
- **`brief.md` is not one page.** The debated runs give 1078–1328 words; the reasons list, the blocking issues, the unknowns and the plan summary are each long. (Fixed later on 13.12: at most 500 words.)
- **The plans still lack money figures.** In all four plans `price_per_unit`, `cost_per_unit`, `capex` and `payback_months` are `missing`; each run has exactly one `assumption` (the capacity target in P01, P02 and B). Competitor prices: 3 facts in P01, 2 in A, none in P02 and B. In P02 the critic challenged the comparability of seven draft references and accepted their removal. The brief expects labelled assumptions here; item 4 of the proposal (code computes numbers) and the task text decide this.
- **The free model reports no cost** ($0.0000), so the brief's cost per run still needs a paid profile.


## Harness contract proposal (13.12)

**Original proposal, retained for context.** The [later review](harness-determinism.md#disposition-of-the-existing-proposals) replaces G and the smoke targets below. Financial assumptions and new API calls still need approval.

### Where the retries of the new-format run came from

20 retries in the five runs (C 1, P02 4, P01 6, A 5, B 4):

| Cause | Retries | Where |
|---|---|---|
| over the word cap only | 5 | `claims` (P02 t043, A t046, A t056, B t043), `quality_checks` (A t042) |
| over the cap plus ids in the text, a verdict word or non-fact competitor prices | 4 | `claims` (P01 t041, t045, t057), `packaging_format.form` (A t058) |
| competitor prices that are not facts | 5 | P02 t045, t053; A t048; B t045, t053 |
| ids or "conditional" in the text, no length problem | 3 | P01 t039 (twice), B t051 |
| other slips | 3 | C t003 (issue ids), P01 t002 (chair number refs), P02 t019 (null value) |

8 of the 9 length cases are in fields whose schema description states **no** word cap (`Claims` and `PackagingFormat` in [schema.py](../src/tai/run/schema.py)), although `MAX_WORDS` in [state.py](../src/tai/run/state.py) enforces one. When an agent retried, its own rewrite kept the conditions that mattered ("remove unless reclassified", "unproven until lab and conformity evidence exist").

### Rejected: shortening with a summarization model

The user asked whether `scaledown/summarize` (OpenRouter; $0.04 per 1M input tokens, $0 output) could shorten over-long texts instead of a retry. Rejected, with the user's agreement:
- its OpenRouter page documents no target length, no instructions and no JSON mode, only `max_tokens`, which truncates;
- it is built to condense long documents, while here 22–35 words must become at most 20 while keeping the conditions;
- an outside model's rewrite would sit in `agent_log.jsonl` under the agent's name;
- at most 5 of the 20 retries would go, and the shortened text still has to pass the wording check.

The user also judged that **post-processing model text in code is not a real solution**. The earlier idea of letting code strip ids from the prose is dropped. Code keeps the label rule and the rendering of the files, and does not rewrite model text.

### Diagnosis: the model learns the rules from rejections

1. **A rule lives in several places, and some never reach the model.** Word caps are in `MAX_WORDS` ([state.py](../src/tai/run/state.py)) and copied by hand into some field descriptions ([schema.py](../src/tai/run/schema.py)), not into `Claims` or `PackagingFormat`. "Competitor prices are facts" is checked in `_section_errors`, and the current `PLAN_FIELD_MODELS` description says “each a fact with its row.” The schema still accepts arbitrary ID strings and lacks an explicit reason for an empty list.
2. **Role prompts carry process rules, and they go stale.** The creator wrote labels and rules into the system prompts. The reused roster's chair prompt still says "decide valid, conditional or not_valid" and "Conditional only for concrete conditions … not for missing data alone". Nothing detects a roster made for older rules, and the new-format smoke run used that roster.
3. **Rules conflict.** `RULES` in [context.py](../src/tai/run/context.py) says "Do not invent facts, suppliers, prices or figures"; every role prompt repeats it, and `unit_economics` adds "never fill a gap with an invented figure: mark it missing". The `drafts` task explicitly prohibits assumed prices and costs. Each observed plan has price, cost, capex and payback `missing`. `RULES` also says "Refer to issues by id (I1, I2, ...)", while output fields reject ids in the text.
4. **A rejected reply is regenerated whole,** so fixing one field can break another (P01 t039: the retry fixed a verdict word and added an id).

### The proposed changes

- **A. One specification per output field.** Its word cap, the plain-wording rules, the number kinds it takes and what to write when there is no data are written once. Code generates from it the schema description, a "rules for this step" block in the task text, and the checks (`MAX_WORDS` and the hand-written caps go). A test asserts that every rule the checker enforces for a step appears in what the model sees for that step. This is the user-agreed item: "the limits should have been said earlier".
- **B. Role prompts hold the role only.** The creator ([creator.py](../src/tai/bootstrap/creator.py)) writes area, expertise and focus. All process rules (labels, statuses, number kinds, wording, citing) come from code-owned text (`RULES`, `HOW_*` in [context.py](../src/tai/run/context.py)). Bootstrap rejects a role prompt that states process rules (label names, verdict words). Each roster records the contract version it was made for, and an older roster is refused. Needs a new roster.
- **C. One way to cite.** Ids only in `issue_ids` and `number_ids`, in the debate too; prose speaks of findings. `RULES` changes accordingly.
- **D. Every field has an honest empty answer.** `competitor_prices`: fact rows, or "none in the data" with what would give them. `claims`: each item `{claim, why}`. Money fields: a fact, an inference (how), an assumption (why and its basis) or `missing` (what would resolve it), with the expected kinds named in the field description.
- **E. An assumptions rule.** "Do not invent figures" becomes: a fact comes only from a file; an assumption is allowed where a plan field needs a value, labelled, with why and the numbers it rests on (e.g. a price from cited competitor prices), and never presented as a fact. Changes `RULES`, the planners' task texts and the creator's prompt. Item 4 (code computes numbers) stays separate and not started.
- **F. One short worked example per output step,** generated from the field specifications and run through the same checks in a test, so it cannot drift.
- **G. Retries repair instead of regenerating.** The feedback names each failing field and restates its rule, and asks to change only those fields; code checks that the other fields came back unchanged. Retries stay as the safety net.

The core is A, B, D and E; C, F and G are refinements. Estimated work: A, C, D, F and G about half a day (no API calls); B and E about 2 hours plus one bootstrap call; then a smoke run of P01, P02, A, B and C (about 15 minutes). Both calls need the user's approval.

**Targets for that smoke run:**
- at most 1 retry per run, none for length or ids;
- no `TurnRecord.warnings`;
- every plan has a fact or an assumption for price and capex;
- the same labels as the new-format run (C `not_valid`; P01, P02, A, B `valid_with_changes`).

With a new roster, the comparison with earlier runs rests on these targets and the labels.

### Decisions still open after the audit

1. The new goal rules out G. The [failure policy](harness-determinism.md#6-switch-off-every-retry-together) proposes withholding delivery if a required expert or reviewer fails. This tightens the existing skip policy and needs agreement. **Partly agreed on 13.12:** a planner that owns plan fields and delivers nothing fails the run. Other lost experts and reviewers are still skipped.
2. ~~Financial assumptions (E).~~ **Approved by the user on 13.12 and built:** a plan field that needs a value may be a labelled `assumption`, with why and the facts it rests on, never presented as a fact. The old roster's prompts still say the opposite (to-do 2).
3. A new roster and live comparisons still need approval (to-do 2). The code side of B is built.

## P0 fixes from the determinism review (13.12)

The six P0 reproductions and the P1 lint case of the [review](harness-determinism.md#risks-reproduced-offline) are fixed, each with a regression test (27 → 37 offline tests). No API calls were made.

| Bug | Fix | Code |
|---|---|---|
| Concurrent screeners checked against a state the other changes | `screen.parallel` is off by default (decision 1 again); screeners run in creator order | [phases.py](../src/tai/orchestrator/phases.py) |
| A screener's `result: pass` hid a failed check | The reply has no `result`; code fails a screener on any `fail` check, and a `fail` check must cite a `fact` or `inference` | [schema.py](../src/tai/run/schema.py), [state.py](../src/tai/run/state.py), [orchestrator.py](../src/tai/run/orchestrator.py) |
| The chair could mark an `infeasible` or `resolved` issue a data gap | Only an `open` or `answered` issue, and in the plan only a plan issue | [state.py](../src/tai/run/state.py) |
| The answers to the final question changed issues after the critic's final review (sample A: I19, I20, I21 `open` → `answered`) | Their envelope (`no_issues`) has no issues | [schema.py](../src/tai/run/schema.py) |
| The plan changed debate issues, so the verdict and the final state disagreed (18 changes in A, P01, P02) | Issues from before the plan are settled: a status change becomes a note, the plan's step texts say so, and nobody sets `infeasible` in the plan. `check_label` fails the run if the label recomputed at the end differs from the published one | [state.py](../src/tai/run/state.py), [orchestrator.py](../src/tai/run/orchestrator.py) |
| A failed economics draft still ended the run `done` | A planner with no section fails the run (no `plan.json`); the chair cannot skip an expert or end drafting before it has spoken; `brief.md` reads only a plan this run wrote | [orchestrator.py](../src/tai/run/orchestrator.py), [outputs.py](../src/tai/run/outputs.py) |
| Local ids `n1` and `t001.n1` in turn 1 collided in the ledger | Rejected | [state.py](../src/tai/run/state.py) |
| `7 USD` and `25kg` passed the quantity check | A figure with a money or physical unit is never an exempt count | [lint.py](../src/tai/run/lint.py) |

**Replayed on the five saved runs** (`outputs/dev/newfmt-1312/`): no reply would have been rejected and no run would have failed under the new rules. The lint change flags no accepted decision or plan text, both screen fails cite facts, and every chair data gap was on an `open` issue. So the fixes should add no retries. They change only the 18 plan-phase status changes and the three final-answer updates above. Still open from the review: evidence type of competitor prices, and record ids in the critic's opinion and issue details (to-do 1).

## Typed plan fields and labelled assumptions (13.12)

Proposals A, C, D and E, built after the P0 fixes. The 20 retries of the new-format run were mostly here: 9 over-long or id-carrying claims, 5 competitor prices that were `missing` numbers, and one pack form stuffed with an explanation. Every rejected price was a `missing` number used to say "there is no comparable price", because the schema had no other way to say it.

- **A. One rule per output text.** A text that reaches the outputs is declared with `text(what, Prose(max_words, hedges, quantities))` in [schema.py](../src/tai/run/schema.py). The description the model sees and the check are both built from it; `prose_fields` finds every such text in a reply and `check_message` lints each against the numbers cited next to it. `MAX_WORDS` and the hand-written lint calls are gone. A step name is 8 words, as its description always said (the check allowed 12). A test asserts that every cap the checker enforces is in the schema the model gets. Caps: [turn-layer.md](turn-layer.md#checking-a-reply).
- **C. One way to cite.** `RULES` no longer says "refer to issues by id": ids go in `issue_ids` and `number_ids`, and output texts never write one.
- **D. Typed claims and an honest empty case.** `allowed_claims[{claim, condition, number_ids}]` and `claims_to_avoid[{claim, why, number_ids}]`: the claim is at most 15 words, its condition or why at most 20. `competitor_prices {number_ids, gap}`: fact ids, or an empty list and a `gap` (which comparable price the data lacks and what would give it). plan.json keeps `finance.competitor_prices` as a list and adds `competitor_prices_gap`; the brief shows it.
- **E. Labelled assumptions.** `RULES`, the `drafts` task, the economics role in [pack.yaml](../domain_packs/bentonite/pack.yaml) and the creator prompt now say: a fact comes only from a document or the idea; a figure the data lacks may be an `assumption` with why and, in `source`, the numbers it rests on; an assumption never stands in for a test result and never settles an issue; with no basis, the figure is `missing`. An assumed price, cost, CAPEX or payback whose `source` is empty or `none` is rejected.

Measured in the [smoke run of the typed plan fields](#smoke-run-of-the-typed-plan-fields-1312): retries fell from 20 to 4, but the plans still carry no money figures.

## Smoke run of the typed plan fields (13.12)

The user approved one bootstrap and runs of C, P01, P02, A and B on the smoke profile. The bootstrap ran with sample C and saved `outputs/dev/typed-1312/roster.json` (contract `2026-12-13.typed-plan`); its role prompts name no verdict label, and the economics prompt allows labelled assumptions. Then P01, P02 and A followed by B ran at the same time, with `--roster outputs/dev/typed-1312/roster.json --deliver --out outputs/dev/typed-1312`. No call stalled and no reply needed the last-attempt acceptance (`TurnRecord.warnings` empty in all five).

| Idea | Label (method) | Turns (chair) | Wall time | Cached prompt | Issues by status | Retries (new format before) | Brief words | Changes |
|---|---|---|---|---|---|---|---|---|
| sample C | **not_valid** (screen_fail) | 6 (3) | 92 s | 0% | 5 open, 1 data_gap | 0 (1) | 246 | 0 |
| P02 | **valid_with_changes** | 53 (25) | 625 s | 73% | 22 data_gap, 6 resolved, 4 open | 2 (4) | 498 | 10 |
| P01 | **valid_with_changes** | 60 (31) | 697 s | 75% | 25 data_gap, 5 resolved, 7 open | 0 (6) | 492 | 9 |
| sample A | **valid_with_changes** | 57 (27) | 585 s | 55% | 16 data_gap, 7 resolved, 7 open | 1 (5) | 489 | 6 |
| sample B | **valid_with_changes** | 58 (30) | 608 s | 79% | 16 data_gap, 8 resolved, 4 open | 1 (4) | 499 | 7 |

What it showed:

- **Retries fell from 20 to 4.** No retry for claims, ids or pack forms. The four left: P02 t009 (two numbers with no value but kind not `missing`), P02 t050 (a competitor price that is not a fact; fixed on the next attempt), A t036 (the chair's reasons over 40 words) and B t043 (quality checks over 25 words). Two are length retries, so the target "none for length" is not met yet.
- **The labels are as expected** and the same as the new-format run. Wall time fell 3–8% for the debated ideas (P01 733 → 697 s, A 634 → 585 s, B 620 → 608 s, P02 653 → 625 s).
- **`brief.md` fits one page:** 246–499 words.
- **The money figures are still `missing`** in all four plans (price, cost, CAPEX, payback). The assumptions are capacity targets (all four), A's 25 kg pack size and P02's drying-trial temperatures. The economics planner was not stopped by a check: it never tried. The chair's plan note told it "do not calculate cost per bag or payback from missing inputs", and the critic praised drafts that "correctly keep price, cost, CAPEX, payback … as missing". The pack has no machine prices, clay cost or tariffs, so under the rule "an assumption rests on numbers in the record" CAPEX and cost have no basis; only a price anchored on competitor prices does. Whether an assumption may rest on general industry knowledge is the user's decision (to-do 2).
- **A regression in P01's competitor prices.** The market planner drafted four competitor price facts with `gap: null`. The critic read the null gap as "no gap" while the own price was missing, raised an issue, and the planner dropped all four prices to write the own-price gap there. **Fixed after the run:** the critic's review, `revise` and `critic_rereview` now say that `competitor_prices` lists other products' prices, the own price is `price_per_unit`, and a null gap says nothing about the own price ([schema.py](../src/tai/run/schema.py), `_PRICE_FIELDS`).
- **A mislabelled screen-fail reason in C.** The third reason ("EU placement is unknown from missing data, not proven impossible") was shown as "Rules it out" because it cited an inference (zero EU cosmetics standards counted in the data). The [determinism review](harness-determinism.md#evidence-from-the-five-runs) had flagged this rule. **Fixed after the run:** after a screen fail, a reason is `rules_out` only if it cites a fact or inference that a confirmed failed check rests on; anything else is `also_unknown`.
- **C's brief named `plan.json`,** which a screen-fail run does not write. Fixed: the footer names it only when there is a plan.
- **The free model reports no cost** ($0.0000), and C's prompt was not cached (a new roster, so the first run had no cache yet).

## Money estimates (13.12)

The user's decision after the typed-plan smoke run: where the data has nothing to build on, a money figure may be an assumption resting on general industry knowledge, labelled as such.

- **One text, everywhere in the plan.** `MONEY_ESTIMATES` in [phases.py](../src/tai/orchestrator/phases.py): price, cost per unit, CAPEX and payback are estimated, not left missing; each is an `assumption` on cited numbers where the data has them, else on general industry knowledge (`source` "general industry knowledge, not in the data", `explanation` the reference used); payback is an `inference` from them; an estimate is challenged for a weak basis or an implausible size, never for being an assumption, and it never settles an issue. It is part of the plan phase's purpose (the chair and the critic read it every plan turn) and of the `drafts`, `revise`, `critic_review` and `critic_rereview` tasks. In the typed-plan run the chair's notes and the critic's review had pushed "keep it missing"; this gives them the same rule as the planners.
- **`RULES`, the creator prompt and the economics role** in [pack.yaml](../domain_packs/bentonite/pack.yaml) allow the general-knowledge basis. `ROSTER_CONTRACT` is `2026-12-13.money-estimates`.
- **The brief** shows such an estimate as "assumption (general knowledge)" in the plan table. The existing check still rejects an assumed money figure whose `source` is empty or `none`.

## Smoke run of the money estimates (13.12)

Approved by the user. A new bootstrap with sample C saved `outputs/dev/money-1312/roster.json` (contract `2026-12-13.money-estimates`; the economics prompt allows a general-knowledge basis, no prompt names a label). Then P01, P02 and A followed by B ran at the same time, with `--roster outputs/dev/money-1312/roster.json --deliver --out outputs/dev/money-1312`. No call stalled; `TurnRecord.warnings` is empty in all five.

| Idea | Label (method) | Turns (chair) | Wall time | Cached prompt | Retries (typed-plan run) | Brief words | Price | Cost | CAPEX | Payback |
|---|---|---|---|---|---|---|---|---|---|---|
| sample C | **not_valid** (screen_fail) | 6 (3) | 73 s | 14% | 1 (0) | 124 | — | — | — | — |
| P02 | **valid_with_changes** | 58 (30) | 668 s | 75% | 1 (2) | 495 | 12.5 USD per 500 g (assumption, competitor retail) | 3.96 USD/pack (inference) | 250 000 USD (inference from itemised assumptions) | 29.3 months |
| P01 | **valid_with_changes** | 64 (33) | 777 s | 81% | 2 (0) | 497 | 1.25 USD per 100 g (assumption, half the lowest competitor retail price) | 0.28 USD/pack (inference) | 180 000 USD (assumption, general knowledge) | 14.9 months |
| sample A | **valid_with_changes** | 62 (32) | 618 s | 58% | 1 (1) | 490 | 75 RUB/kg (assumption, between the competitor's two prices) | 480 USD/t (inference) | 650 000 USD (assumption, general knowledge) | 18.4 months |
| sample B | **valid_with_changes** | 56 (29) | 613 s | 59% | 0 (1) | 500 | 6 USD per 5 kg bag (assumption, general knowledge) | 2.44 USD/bag (inference) | 350 000 USD (inference from itemised assumptions) | 22.6 months |

What it showed:

- **Every plan has all four money figures**, each labelled, and the costs are built from itemised components (clay, energy, packaging, labour, freight). The four paybacks recompute exactly from their cited inputs (e.g. B: 350 000 / 185 600 × 12 = 22.6; A converts 75 RUB/kg to 833 USD/t at a labelled exchange rate, margin 353 USD/t × 1 200 t/year). Not yet consistent across ideas: P01's price is a producer price, B's and P02's are retail prices (P02 puts a 20% channel fee into its cost).
- **The estimates surface a real problem in sample A.** The idea's CAPEX limit is 130 000 USD (fact); the general-knowledge estimate for an acid-activation line is 650 000 USD. The critic raised it as a blocking plan issue (I24, open). Because the estimate is an assumption it settles nothing, so the label stays `valid_with_changes`; A's experts were split (3 lean `not_valid`, 2 `valid_with_changes`). **Fixed after the run:** the brief's plan block now names the blocking issues the plan left open ("Open in the plan: …"); before, they were only in plan.json.
- **P01 kept its competitor prices** (2 facts), so the `_PRICE_FIELDS` note worked; C's reasons got the right effects (one `rules_out`, one `also_unknown`).
- **Retries: 5** (4 in the typed-plan run). Three were numbers with no value and a kind other than `missing` (C t003, P01 t004, A t015): a colour, a product form or a text field put into `numbers`. **Fixed after the run** (not yet run): the `value` description and the rejection message say a quality that is not a quantity is not a number and belongs in the text. The other two: P01 t007 cut off at `max_tokens` 10 000 (the budget doubled and the retry passed) and P02 t041 a figure ("500") in the competitor-price gap text that no cited number has.
- **Wall time rose 1–12%** (P01 697 → 777 s), with a few more turns in the plan phase spent on the estimates.

## To do

1. **Implement the [retry-free harness plan](harness-determinism.md#implementation-order).** The P0 fixes are done. Next, in this order (agreed with the user, deadline-sized):
   - ~~Typed plan fields with one place for each cap (A, C, D).~~ Done: see [above](#typed-plan-fields-and-labelled-assumptions-1312).
   - ~~**Public-field validation:** no record ids in the critic's opinion or issue details.~~ Done: see [below](#public-field-validation-decisions-and-merge-1312).
   - ~~`brief.md` on one page.~~ Done: at most 500 words, whole entries added round-robin, no "missing (missing)"; the five 13.12 runs re-render at 266–497 words (see [run-lifecycle.md](run-lifecycle.md#outputs)). A print-layout check is not done.
   - Drop the turn-level retry only once a smoke run shows about 0–1 retries per run. The typed-plan run gave 0–2 (4 in all, 2 of them length retries) and the money-estimates run 0–2 (5 in all, 3 of them null values, now addressed), so not yet. Keep a bounded HTTP retry for 429/503/timeouts on the free endpoint. Agree on the rest of the stricter delivery failure policy first.
2. **Money estimates: follow-ups.** _Decided 13.12: producer (ex-works) price, now in the field; a plan blocker does not affect the label. See [below](#public-field-validation-decisions-and-merge-1312)._ Built and smoke-run ([results](#smoke-run-of-the-money-estimates-1312)). Open: whether `price_per_unit` is a producer or a retail price should be stated in the field (P01 differs from B and P02); whether a plan-phase blocker such as A's CAPEX over the idea's limit should affect the label (today it cannot, because an estimate settles nothing; the brief shows it). Both are the user's decisions. The null-value hint is tested offline only.
3. ~~**Repeatability (item 5 of the proposal; waiting for the user).**~~ _The user decided on 13.12 that no seed is needed._ Pass a fixed `seed` where the provider supports it, and add a script that runs one input twice and lists what differs (label, blocking issues, change types). The brief asks the report to explain the difference.
4. **Code computes and checks numbers (item 4 of the proposal; not started, at the user's request).** Payback, price per kg and currency conversion by code; competitor prices read from the cited CSV rows; for each `fact`, a check that the value appears in the cited file.
5. **README: how to add a new agent.** The brief requires it in the README; it is not written yet.
6. **Cache check on the dev profile (needs the user's approval: paid API calls).**
   - On the dev profile (paid DeepSeek): check whether a step change (a new `response_format`) drops the cached tokens, per provider, and report it.
   - Optional, if wall time is still too long: let code skip the chair's moderation after a turn that asked nothing, opened no blocking issue and changed no status. This changes the design (the chair would no longer see every turn as it happens), so it needs the user's decision.
7. **Tune after the runs.** Revisit the caps (D5), the router threshold, the moderation prompt (length of the extra text), the word caps (the `Prose` rules in [schema.py](../src/tai/run/schema.py)) and the cache TTL. Check that the chair's notes name no agents to experts: rejected attempts show up in `TurnRecord.errors`.
8. **Deliverable runs (another session).** Ideas A, B, C and P01–P09 with `--deliver`. Commit the four files in each `outputs/<input_id>/` (`agent_log.jsonl` is required by the brief); `trace/` is gitignored because `state.json` quotes the confidential `data/`. Which model profile to use is the user's decision.
9. ~~**CLAUDE.md wording.**~~ _Decided 13.12: no rewording._ "The orchestrator is code (a state machine)" holds again: code runs the phases, checks every chair decision and sets the label. Reword only if the user wants to mention the chair. **Waiting for the user's answer.**
10. ~~**Merge** branch `speaking-model` into `main` once the smoke run after to-do 1 looks right.~~ _Merged on 13.12 at the user's request, before that smoke run._

## How to run

These are the current commands. `TAI_ROUTER_MODEL` (default `perplexity/pplx-decider-v1.3:free`, `off` to disable) and `TAI_ROUTER_THRESHOLD` (default 0.6) control question routing.

```bash
set -a; source .env; set +a    # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE

uv run pytest                  # offline, no API calls
uv run python scripts/run_idea.py domain_packs/bentonite --data data --save-roster /tmp/roster.json --idea sample:C
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster /tmp/roster.json --idea P01
# Deliverable layout: outputs/<input_id>/ (verdict.json, plan.json, agent_log.jsonl, brief.md) + trace/ (gitignored)
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster /tmp/roster.json --idea P01 --deliver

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
- **Old states do not load.** `state.json` files written before 13.12 use the label `conditional` and no longer validate; read them as plain JSON.
- **Wording problems do not fail a turn on the last attempt.** They are accepted and kept in `TurnRecord.warnings`, so check the warnings after each run: they mean an output text broke a wording rule.
- **Rosters go stale.** A roster keeps whatever its creator wrote at bootstrap. Code now refuses a roster made for another `ROSTER_CONTRACT`, and rejects role prompts that name verdict labels; bump `ROSTER_CONTRACT` in [roster.py](../src/tai/bootstrap/roster.py) whenever a process change makes older prompts wrong. Paraphrased process rules can still slip through, so read a new roster's prompts once.
- **Data rules.** `data/` is confidential and gitignored. It may be sent to the LLM API only. Never contact the companies or suppliers named in it.
- **LLM gateway.** All LLM calls go through OpenRouter, including the routing model. Do not use the Anthropic SDK.

## Session close (13.12): what is done, what is left

Appended at the end of the 13.12 session; the sections above are unchanged. Last code commit: `db6c915` on `speaking-model`; `uv run pytest` gives 42 passing tests.

**Done on 13.12:**
- The speaking model is rebuilt (sequential, chair-led); smoke runs on the free profile work end to end.
- The output format follows the brief (four files, its fields). Code sets the label from the issue list, and the wording checks run on every output text.
- P0 fixes from the [determinism review](harness-determinism.md):
  - the screen result is derived from the checks;
  - plan-phase status changes to settled issues become notes;
  - chair data-gap rules;
  - a planner with no section fails the run;
  - the label is cross-checked at the end of the run.
- Typed plan fields (A, C, D). There is one word-cap rule per output text, typed claims, and competitor prices as facts or a stated gap. Retries fell from 20 to 4.
- `brief.md` is one page (at most 500 words). It now names the blocking issues the plan left open and marks general-knowledge estimates.
- Roster contract (B). Rosters carry `ROSTER_CONTRACT`, older ones are refused, and a role prompt that names a verdict label is rejected. The current value is `2026-12-13.money-estimates`, and the current roster is `outputs/dev/money-1312/roster.json`.
- Labelled assumptions (E) and money estimates on a general-knowledge basis (user decision). All four plans now have price, cost, CAPEX and payback, and the paybacks recompute from their inputs.
- Fixes made after the smoke runs:
  - after a screen fail, only the confirmed fail's evidence rules the idea out;
  - the critic is told what a null competitor-price `gap` means;
  - the brief footer names `plan.json` only when a plan exists;
  - the `value` field and its rejection message say that a quality is not a number.

**Left to do, in order:**
1. **Decisions for the user.**
   - Is `price_per_unit` a producer (ex-works) or a retail price? The suggestion is producer.
   - Should a plan-phase blocker, such as A's CAPEX estimate of 650 000 USD against its limit of 130 000 USD, affect the label? The suggestion is no; the brief shows it.
   - Repeatability with a seed (to-do 3).
   - The CLAUDE.md wording (to-do 9).
2. **Public-field validation:** no record ids in the critic's opinion or in issue details (to-do 1).
3. **One more smoke run.** It confirms the null-value hint and the price decision, and measures retries (target 0–1 per run; the last run gave 0–2). Then decide on dropping the turn-level retry (to-do 1). This needs the user's approval.
4. **README: how to add a new agent** (to-do 5). The brief requires it.
5. **Deliverable runs** of A, B, C and P01–P09 with `--deliver`, on a profile the user chooses (to-do 8). This needs approval.
6. **Merge** `speaking-model` into `main` (to-do 10).
7. **Optional, if time allows:**
   - code computes and checks numbers (to-do 4);
   - the dev-profile cache check (to-do 6, paid);
   - tuning (to-do 7);
   - a print-layout check of `brief.md`.

## Public-field validation, decisions and merge (13.12)

Appended after the session close above; the sections above are unchanged except for strike-throughs in the to-do list and the first "Start here" line.

**User decisions (13.12):**
- `price_per_unit` is a **producer (ex-works) price**, not a shelf price. The field description says so, and the critic's review, `revise` and `critic_rereview` repeat it (`_PRICE_FIELDS` in [schema.py](../src/tai/run/schema.py)). Set against shelf prices, the planner allows for the trade margin and says so in the explanation.
- A plan-phase blocker (such as A's CAPEX estimate over the idea's limit) **does not affect the label**. No change: the brief already shows it under "Open in the plan".
- **No seed** for repeatability (to-do 3 closed).
- **No CLAUDE.md rewording** (to-do 9 closed).

**Public-field validation (to-do 1, built, no harness run):** text that reaches `verdict.json` names no internal ids, and the critic's opinion cites no record issue.
- The title and detail of an idea issue, a screen check's `evidence` and the texts of the critic's final opinion get the internal-id check (`lint.id_problems`: ledger, issue, question and expert ids). Problems are `wording:` problems, so on the last attempt they are accepted and kept in `TurnRecord.warnings`.
- A record issue's text may still name the number it is about, because record issues stay in the agent log.
- The critic's final opinion citing a record issue is rejected, as the chair's decision already was.
- The schema descriptions of `detail`, `evidence` and `final_opinion.reasons` tell the model this up front. No roster change is needed (`ROSTER_CONTRACT` unchanged).
- Test: `test_public_fields_name_no_record_ids`; `uv run pytest` gives 43 passing tests.
- **Replayed on the saved money-estimates runs** (`outputs/dev/money-1312/`): 22 of 93 idea issues name ids in their title or detail (A 9, B 5, P01 7, P02 1, C 0; 41 ledger ids, 18 expert ids, 3 issue ids), and the critic's opinion cited record issues in B (6) and P02 (1). No opinion text named an id. So the next run will likely show new first-attempt rejections until the model follows the descriptions; watch the retry count.

**Merge:** `speaking-model` was merged into `main` (fast-forward), the branch was deleted, and `main` was pushed.

**Left to do, in order:**
1. **One more smoke run (needs the user's approval).** It checks the null-value hint, the producer price and the new id checks, and measures retries. Drop the turn-level retry only if it shows about 0–1 per run (to-do 1).
2. **README: how to add a new agent** (to-do 5).
3. **Deliverable runs** of A, B, C and P01–P09 with `--deliver`, on a profile the user chooses (to-do 8; needs approval).
4. **Optional:** code computes and checks numbers (to-do 4), the dev-profile cache check (to-do 6, paid), tuning (to-do 7), a print-layout check of `brief.md`.
