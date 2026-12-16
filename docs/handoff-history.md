# Handoff history: the sequential, chair-led speaking model

_This is the running log of 12.–14.12.2026, kept for its detail: every run, finding and fix, with the reasons. The current status, checks and to-do list are in [handoff.md](handoff.md); its to-do list replaces the one below._

Status as of 14.12.2026. Deadline 16.12; we aim for 15.12.

This handoff replaces the previous one (in git history: `0ff5c39:docs/handoff.md`). It is written for whoever works on the system next. **The new speaking model is built** on branch `speaking-model` and passes the offline tests. The **first smoke runs** (sample C, P02, P01, with the user's approval) worked end to end; they showed long wall times, stalled calls and avoidable retries, which were fixed the same day. A smoke rerun of P01, sample A and sample B after the fixes had no retries and no stalled calls, and P01 took 24% less time (see [First smoke runs](#first-smoke-runs-1312)). The analysis of those runs showed that the outputs did not match the brief's format and that the chair's free wording contradicted its own label, so on the same day the **output format, the verdict rule and the wording checks** were rebuilt (see [Output format and the verdict rule](#output-format-and-the-verdict-rule-1312)); committed with the P0 fixes as `9637a2f`. A smoke run of the new format (P01, P02, samples A, B, C) gave consistent labels: P01 and P02 now agree (see [Smoke run of the new format](#smoke-run-of-the-new-format-1312)). It also showed 4–6 retries per debated run and plans with no money figures. The screen-fail reason effects were corrected. The user then judged that most of the remaining problems come from an under-engineered harness, not from missing post-processing, and asked for a proposal: see [Harness contract proposal](#harness-contract-proposal-1312). After the typed plan fields, a new roster and a smoke run of the same five ideas, retries fell from 20 to 4 and the labels held, but the plans still had no money figures (see [Smoke run of the typed plan fields](#smoke-run-of-the-typed-plan-fields-1312)). With money estimates allowed to rest on general industry knowledge, every plan now has price, cost, CAPEX and payback, with consistent arithmetic (see [Smoke run of the money estimates](#smoke-run-of-the-money-estimates-1312)).

**Latest review, 13.12.2026.** [Making the harness deterministic and removing retries](harness-determinism.md) reviews A–G and the older optimization list. It verifies the 20 extra attempts and reproduces timing, status and output failures offline. The new target is zero automatic retries. **Its P0 fixes are done** (see [P0 fixes from the determinism review](#p0-fixes-from-the-determinism-review-1312)); its build steps are not. The user also approved labelled financial assumptions (proposal E). They are built together with typed plan fields (proposals A, C, D; see [Typed plan fields and labelled assumptions](#typed-plan-fields-and-labelled-assumptions-1312)), but take full effect only with a new roster (to-do 2).

**Latest change, 13.12.2026: the environment and the prompt are separate inputs** (user requirement; see [Environment and prompt split](#environment-and-prompt-split-1312) and [environment-and-prompt.md](environment-and-prompt.md)). `PUT /environment` takes the reference documents (text only, optional guided `pack.yaml`) and calls no model. `POST /runs` takes the manager's prompt, optional team notes in prose and text attachments, and **bootstraps a team per run**. Managers write markdown or CSV only. This also fixed a **leak**: every earlier run gave every agent the whole `data/` folder, including `05_sample_inputs.md`, which says that Idea C is a trap. So no result so far counts until it is rerun. First check with real models (user-approved, sample C only, through the server): still `not_valid` without the answer key in view; see [First run of the split](#first-run-of-the-split-sample-c-1312).

**Start here (next session).**
- 13.12's work is on `main` (branch `speaking-model` was merged and deleted): the output format and P0 fixes (`9637a2f`), typed plan fields and labelled assumptions, the one-page brief, the roster contract, the typed-plan smoke run and its fixes (`65c174b`), the money estimates (`db6c915`) and the public-field validation (see [the last section](#public-field-validation-decisions-and-merge-1312)). `uv run pytest` gives 55 passing tests on the working tree (the environment and prompt split and its fixes are not committed yet). Ask the user before each commit.
- The latest benchmark is `outputs/dev/bench-1412/` (P04, P06, P07, never run before; see [Benchmark of untested profiles](#benchmark-of-untested-profiles-1412)). The latest screen-fail run is `outputs/dev/split-1312/20261213-235935-sample-c/` (one record per finding, severities set by the screeners, the same finding merged across screeners; the first split run was `20261213-221336-sample-c`) (sample C through `POST /runs`, see [First run of the split](#first-run-of-the-split-sample-c-1312)). The latest full set is in `outputs/dev/money-1312/<input_id>/` (before them: `outputs/dev/typed-1312/`) (gitignored; `trace/state.json` has every turn, rejected replies in `TurnRecord.rejected`, and per-run logs `log-<id>.txt` sit one level up). See [Smoke run of the money estimates](#smoke-run-of-the-money-estimates-1312).
- Every run now bootstraps its own roster (contract `2026-12-13.merge-duplicates`), saved as `roster.json` in its run directory. The `money-1312` roster and every older one are refused. Those runs also saw the inputs (see the leak above), so their results are a baseline only.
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
| Runs with real models (new model) | smoke profile: sample C, P02, P01 (first runs), then P01, A, B after the fixes, then P01, P02, A, B, C in the new format, then the same five with typed plan fields, then with money estimates (a new roster each time), then sample C through the split interface; dev profile not yet run | `outputs/dev/20261213-14*`, `-15*`, `outputs/dev/newfmt-1312/`, `typed-1312/`, `money-1312/`, `split-1312/` (gitignored) |
| Smoke acceptance of the old model (12 runs) | passed; measured in [current-state.md](current-state.md) | `outputs/dev/` (gitignored; old state format, `GET /runs/{id}` answers 409) |
| Output format, verdict rule, wording checks | built 13.12 (brief's files and fields, code sets the label, lint); smoke-run on 5 ideas; committed (`9637a2f`) |
| Harness contract and retry removal | Reviewed 13.12. P0 fixes, typed plan fields and labelled assumptions done; the rest of build steps 1–6 pending. | [Implementation plan](harness-determinism.md) |
| Environment and prompt split (`PUT /environment`, `POST /runs` with prompt, team notes, attachments; bootstrap per run; leak guard) | built 13.12, 47 offline tests pass; **not run with real models** | [environment-and-prompt.md](environment-and-prompt.md), [bootstrap/pack.py](../src/tai/bootstrap/pack.py), [api/](../src/tai/api/) |
| Deliverable runs (`outputs/<input_id>/`, `--deliver`) | not started; after a smoke run of the new interface | — |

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

### Inputs (13.12)

25. **Two inputs.** The environment (reference documents) is pushed on its own and calls no model. The prompt (what a manager asks, in prose) comes with each run. People write only markdown, and CSV or plain text for data; JSON is only the HTTP envelope. A guided `pack.yaml` stays optional.
26. **Bootstrap runs per run, after the prompt arrives.** The creator sees the prompt and the manager's team notes.
27. **Team notes are prose** and are read by the creator only. The manager cannot override the fixed limits (listed in [environment-and-prompt.md](environment-and-prompt.md#what-the-manager-cannot-ask-for)); notes not followed are reported with the reason.
28. **Attachments are text only** (`.md`, `.csv`, `.txt`) for now.
29. **No input may leak into the environment**, so the evaluation stays fair: no profiles, no sample inputs, no `data/README.md`.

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
11. **Smoke run of the environment and prompt split (needs the user's approval).** Sample C is done (`not_valid` without the answer key, see [First run of the split](#first-run-of-the-split-sample-c-1312)). Still to run: A, B, P01 and P02, at least one of them with team notes (for example sample B with "I want a pet-retail channel expert"). Check that: the team is bootstrapped per run; the bentonite team stays the pinned 7; `team_notes_not_followed` is sensible; facts from the prompt cite `prompt`; **sample C is still `not_valid` without the answer key in view**. Then one run without `--pack` (unguided), to see that the creator's `plan_owners` and `sources` give a full plan. Every earlier result saw the inputs, so compare with the `money-1312` runs as a baseline only.
12. **Follow-ups of the split (optional).** The leak check finds only the prompt itself, not a paraphrase or another input (the environment list prevents those). brief.md and verdict.json do not show the manager's team notes; they are in `GET /runs/{id}` and `roster.json`. Binary attachments (PDF, xlsx) are not supported.
13. ~~**Merge the same finding across screeners.**~~ _Built 13.12 (the user chose the critic merge) and run on sample C (`20261213-235935`, both repeats merged): see [One record per finding](#one-record-per-finding-1312). A sharper split of areas in the pack was not done; revisit only if the critic misses duplicates._

14. **Verdict that can say "not for this company" (the user to decide).** Code says `not_valid` only when a fact rules the idea out, and almost every finding is a data gap, so every debated run ends `valid_with_changes` (3 of 3 in the 14.12 benchmark). P07 (pillared-clay catalyst: wet chemistry and calcination the company lacks, automotive qualification, 74-month payback on assumptions only) would likely be "not for this company" to a human. Options need the user's decision; nothing is built.
15. ~~**Rerun after the 14.12 benchmark fixes.**~~ _Done 14.12 on P06 without `pack.yaml`: see [Benchmark of untested profiles](#benchmark-of-untested-profiles-1412)._

## How to run

These are the current commands. `TAI_ROUTER_MODEL` (default `perplexity/pplx-decider-v1.3:free`, `off` to disable) and `TAI_ROUTER_THRESHOLD` (default 0.6) control question routing.

```bash
set -a; source .env; set +a    # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE

uv run pytest                  # offline, no API calls
# Each run bootstraps its own team. Environment: --env (default: data/02_raw_material.md,
# data/03_equipment, data/04_market) + --pack's pack.yaml; the prompt is read from --data (default data).
uv run python scripts/run_idea.py --pack domain_packs/bentonite --idea sample:C
uv run python scripts/run_idea.py --pack domain_packs/bentonite --idea sample:B --team-notes "I want a pet-retail channel expert"
# Deliverable layout: outputs/<input_id>/ (verdict.json, plan.json, agent_log.jsonl, brief.md) + trace/ (gitignored)
uv run python scripts/run_idea.py --pack domain_packs/bentonite --idea P01 --deliver

# Server: runs go to TAI_RUNS_DIR (default outputs/dev)
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_environment.py --pack domain_packs/bentonite
curl -X POST localhost:8000/runs -H 'content-type: application/json' \
  -d '{"prompt": "...", "team_notes": "...", "source": "note"}'
```

## Gotchas

- **Not every model enforces strict schemas.** Fill cosmetic fields in code and reject substantive ones. Rejected replies are kept in `TurnRecord.rejected`, and never enter a pool (retries run on a temporary copy).
- **A failing chair turn fails the run.** Watch the chair's rejected attempts in the first runs (`TurnRecord.errors` on `moderate` turns): a model that keeps naming agents to experts, or proposing `end_phase` too early, will burn its retries.
- **Rosters are not reproducible, and each run has its own.** Keep the `roster.json` of the runs you deliver; the script and the server write it into each run directory. `--roster` reuses a team made for another prompt: dev only.
- **Keep the inputs out of the environment.** Never push `data/01_product_profiles/`, `data/05_sample_inputs.md` or `data/README.md`. A run whose prompt is inside an environment document is refused, but another input next to it is not caught.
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
- Roster contract (B). Rosters carry `ROSTER_CONTRACT`, older ones are refused, and a role prompt that names a verdict label is rejected. The value was then `2026-12-13.money-estimates` (roster `outputs/dev/money-1312/roster.json`); it is now `2026-12-13.prompt-and-environment` and every run bootstraps its own roster (see [Environment and prompt split](#environment-and-prompt-split-1312)).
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

## Environment and prompt split (13.12)

Built at the user's request: the inputs are a requirement, not a design choice. Design, rules and fairness: [environment-and-prompt.md](environment-and-prompt.md). First run with real models: sample C only, see [First run of the split](#first-run-of-the-split-sample-c-1312).

**What changed:**
- **API.** `PUT /environment` replaces `PUT /pack`. It takes text documents (`.md`, `.csv`, `.txt`) plus an optional guided `pack.yaml`, checks them and calls no model. `GET /environment` replaces `GET /pack`. `POST /runs` takes `prompt`, `team_notes`, `attachments`, `source` and `input_id` (formerly `idea` and `idea_source`). It bootstraps a team per run, in the background. `GET /runs/{id}` shows `phase` `bootstrap` until the team exists and returns `team` (agents and the notes not followed). `GET /runs/{id}/roster` replaces `GET /pack/roster`.
- **Bootstrap** ([creator.py](../src/tai/bootstrap/creator.py)). The creator reads the prompt and the manager's notes, and is told what the notes cannot change. It returns `plan_owners` (every plan field; a pack-fixed owner wins), each expert's `sources` (the pack's win for required roles) and `team_notes_not_followed`. Code checks the owners and sources. `ROSTER_CONTRACT` is now `2026-12-13.prompt-and-environment`.
- **Pack assembly** ([pack.py](../src/tai/bootstrap/pack.py)): `Environment`, `build_environment`, `check_attachments`, `run_files`, `find_leak`, and `build_pack`/`assemble_pack` per run. `pack.yaml` is optional; without it, the defaults apply and the creator sets every plan owner.
- **What agents see.** The first message shows `# The prompt` with no source; the team notes go to the creator only. Facts from the prompt cite `prompt` (`input_ref` is gone). A document named without its folder is completed only when exactly one document has that name (no longer tied to `data/`). An equipment `data_id` may appear in any document.
- **Scripts.** `push_pack.py` became [push_environment.py](../scripts/push_environment.py), which sends the bentonite environment by default. `run_idea.py` and `run_turn.py` take `--pack`, `--env`, `--data` (where inputs are read from), `--team-notes` and `--attach`, and stop when the prompt is inside the environment.
- **Bentonite pack.** `data/README.md` left `shared_sources`. Its neutral notes (one clay, equipment gaps, contradicting profile fields) moved into `instructions`. The regulatory role's sources say "the prompt", not "the product profiles". The file names no input, because the creator reads it.
- **Leak found and fixed.** The `money-1312` runs' `pack_id` (`sha256:b08acda4…`) equals the hash of `pack.yaml` plus the whole `data/` folder, so every agent saw `05_sample_inputs.md` (which says that "Idea C is a trap" and what a good answer is), all nine profiles and `data/README.md`. Checked offline: the new default environment holds 7 documents plus `pack.yaml`, none of A, B, C or P01–P09 is in it, and pushing the whole `data/` folder would be refused for every one of them.
- **Tests.** 47 pass (43 before): the environment's file rules and optional pack, the leak check, owners and sources merged with the pack winning, `POST /runs` with bootstrap, notes and attachments, and a failed bootstrap.
- **Docs.** New [environment-and-prompt.md](environment-and-prompt.md). Also updated: the root README (API, commands), [bootstrap.md](bootstrap.md), [architecture.md](architecture.md), [turn-layer.md](turn-layer.md), [run-lifecycle.md](run-lifecycle.md), [speaking-model.md](speaking-model.md), [docs/README.md](README.md), CLAUDE.md (the agreed core: bootstrap per run).

**Left to do:** the rest of to-do 11 (A, B, P01, P02, team notes, unguided; with approval), then to-do 8 (deliverable runs); to-do 12 is optional.

### First run of the split: sample C (13.12)

Approved by the user as a quick check of what the leak could have affected, and of the new endpoint. Only sample C was rerun: it is the only input whose expected answer was in the leaked files (`05_sample_inputs.md` says that Idea C is a trap and should be answered "not valid"). A and B had no expected answer written down, and the profiles, though visible to each other, carried no verdict. Smoke profile (every agent on `meta/muse-ember-1.1:free`), creator `deepseek/deepseek-v4.1-flash-1017`, server with `TAI_RUNS_DIR=outputs/dev/split-1312`.

- **Endpoint checks (no model call):** `GET /environment` and `POST /runs` before a push → 404; a `.pdf` file and a file under `attachments/` → 422; an environment holding `05_sample_inputs.md` was accepted, but `POST /runs` with sample C was then refused with 422 naming that document; the real environment (7 documents + `pack.yaml`, `environment_id` `sha256:b37278c8…`) → 200; a `.pdf` attachment and an empty prompt → 422.
- **The run** (`20261213-221336-sample-c`): `POST /runs` → 202; `GET /runs/{id}` went `bootstrap` → `intake` → `screen` → done. The roster has contract `2026-12-13.prompt-and-environment`, the pinned 7 agents, the pack's plan owners and sources, and no team notes. `pack_id` equals `environment_id` (no attachments).
- **Verdict: `not_valid` by `screen_fail`, 6 turns, every turn on its first attempt, $0 (free models).** Reason: the clay's 4.5 % iron oxide gives a grey-beige colour, against the brief's must-have snow-white colour (fact, `data/02_raw_material.md`); also unknown: no measured whiteness. The same label as `money-1312`, now reached without the answer key.
- **No trace of the inputs:** the agents' pools contain neither `05_sample_inputs.md`, nor `01_product_profiles`, nor `data/README.md`, and no turn mentions a trap or `sample:C`. `sample:C` appears only as `idea_source` in state.json and verdict.json. Every number cites `data/02_raw_material.md` or `data/04_market/standards.csv` (sample C states no figure, so none cites `prompt`).
- Not checked by this run: team notes, attachments and the unguided mode with real models (the rest of to-do 11).

**Fixed after the user read its verdict.json** (not rerun; the run's files are kept as they were):
- **The same figure cited twice.** The first reason cited `t003.n1` and `t004.n1`, both 4.5 % Fe2O3 from `data/02_raw_material.md`: the raw-material and regulatory experts screen without seeing each other, so each recorded it under its own id; the also-unknown reason did the same with two whiteness gaps (`t003.n7`, `t004.n5`). Now a reason or change cites a repeated figure (same kind, value, unit and documents) once, under the earliest id (`distinct_numbers` in [outputs.py](../src/tai/run/outputs.py)); the reason's effect is still worked out from everything the chair cited. Figures are not merged in the ledger: two different figures in one file can share a value and a unit. Missing values have no value to compare, so the chair is told (in `Reason.number_ids`) to cite each figure or gap once; replayed on this run, the 4.5 % is cited once and the two whiteness gaps remain until the chair follows that.
- **Unit `"1"`.** The schema told agents to write `1` for a plain count or ratio, and all seven `missing` numbers of the run had unit `1`. Now the unit must be words (a count or ratio names what it counts; a missing value gives the unit it would have), and `1`, blank, `-`, `none` and `n/a` are rejected. The next run may show a few first-attempt rejections for this until the models follow the description.
- **Checked all four output files after that** (user request). Also fixed:
  - claims named local ids in the agent log ("the clay contains iron oxide at the level stated in n1", "CEC above n6"): the schema's `Claim.text` said "refer to numbers by id". It now says to give the value or name the figure, and a claim text naming an id is a `wording:` problem;
  - the intake line ran fields together ("…not stated in the input Markets: EU."): now "Brief: …. For: …. Markets: …. Scale: …";
  - the chair's verdict line said "set by code from the issue list" after a screen fail; it now says "from a hard constraint fail the critic confirmed";
  - "Screen fail of raw_material: confirmed. Confirmed. The record…": a reason that starts with the word alone no longer repeats it.
- **Then fixed (user approved):** after a screen fail, verdict.json's `blocking_issues` are the confirmed checks (`screen:raw_material:1`), but the reasons cite issues `I1` and `I3`, which appear nowhere in verdict.json; and the standing blocking idea issues `I4` (no EU cosmetic compliance basis in the data) and `I5` (no heavy-metal or microbiology data) are in neither verdict.json nor brief.md, so "What we don't know" lists only whiteness (twice). The footer's "5 issues raised" counts them. Now `blocking_issues` lists the confirmed checks, then the standing blocking idea issues with their status (in brief.md as "(open)"); the colour conflict can then appear more than once (the check, and each expert's issue).
- Tests: 48 pass (one new).

**Rerun after the fixes** (user approved; `outputs/dev/split-1312/20261213-224236-sample-c/`): `not_valid` by `screen_fail`, 6 turns, all on the first attempt, $0. The fixes hold: the 4.5 % is cited once; every unit is words (`%`, `mg/kg`, `CFU/g`, `mL`, `µm`, `index points`, `whiteness index points`, `certificates`); no claim names an id; the intake line reads properly; every issue id a reason cites is listed; "What we don't know" now has whiteness, heavy metals, microbiology, swelling index and the EU compliance evidence. **New problem:** the colour conflict is listed four times under Blocking issues in brief.md (two confirmed checks, because the regulatory expert also failed the colour check and the critic confirmed both, plus issues I1 and I2, each still `open`), and the same conflict reads both "cannot be fixed" and "open". **Fixed (user approved):** each screener reports findings in its own area only (the screen task, `ConstraintCheck.constraint`, `ScreenCheck.checks`) and opens no issue outside it, and the critic rejects a fail outside the screener's area; brief.md leaves out, after a screen fail, the standing issues that a `rules_out` reason cites (verdict.json keeps them). Replayed on this run, the brief's list falls from five lines to three (the two checks and the EU compliance gap); the second check is what the area rule removes. Tests: 49.

**Second rerun** (`outputs/dev/split-1312/20261213-225409-sample-c/`): `not_valid` by `screen_fail`, 6 turns. The area rule held: the regulatory expert checked only EU heavy metals, microbiology and duties (all `unknown`), and the brief's Blocking issues is one line. The critic's first attempt was cut off at `max_tokens` 24000 (the free model) and its retry passed. Two new defects, fixed: the explanation cited record issues I2 and I4, which verdict.json does not list (the decision already refused record issues; the explanation now does too), and the chair's intake gave three missing numbers the unit `missing` (now refused with `1`, blank and the rest). Also seen, not changed: the intake recorded three missing numbers from `data/02_raw_material.md`, although intake numbers are meant to be the prompt's figures.

**Third rerun, after those fixes** (`outputs/dev/split-1312/20261213-225822-sample-c/`, the one to check): `not_valid` by `screen_fail`, 6 turns, one retry (the chair's screen opening cited `n1` without recording it). Every issue id a reason cites is listed; units are words or symbols (`%`, `mg/kg`, `CFU/g`, `mL/2 g`, `µm`, `microns`, `meq/100 g`, `standards`, `whiteness index / CIE L*`); no id in a log text; both screeners kept to their areas (the regulatory expert's four checks are all EU rules, `unknown`); brief.md has one blocking line and one unknown. Not shown in brief.md: the minor idea issue I2 (no EU regulatory pathway in the data), which is in verdict.json's `minor_issues`; brief.md has no section for minor issues. One finding says "in the pack", an internal word.

### One record per finding (13.12)

The user read the third rerun's verdict.json and found the colour conflict twice in `blocking_issues` (the confirmed check `screen:raw_material:1` and the expert's own issue I1) and four times in the file; an "also unknown" reason citing the ruling-out issue; and the unknown checks (heavy metals, microbiology, EU rules) nowhere in verdict.json. The cause was conceptual: one finding was stored as several unlinked objects (a screen check, an issue the same expert opened in the same reply, each expert's copy of a number, the chair's reason), and verdict.json copied each into its own section. Agreed with the user and built:
- **Screen checks become issues, opened by code** (`RunState.open_check_issues`): a `fail` check is a blocking `open` issue, an `unknown` check a minor `data_gap` issue (title = constraint, detail = evidence, `number_ids` = the check's numbers, `against_agent` = the screener). The screen experts' envelope has no issues any more; the critic is told which issues exist. A confirmed fail sets its issue to `infeasible` (`confirm_fail`); `screen_fails` entries are `{agent, critic_reason, issue_ids}`.
- **verdict.json lists each issue once.** `blocking_issues` comes from the issues alone (no more `screen:<agent>:<k>` entries), and every issue entry carries `area` and `numbers`. A screen-fail reason is `rules_out` when it cites an `infeasible` issue, else `also_unknown`.
- **Each issue belongs to one reason**, in the decision and in the explanation, and a reason citing an `infeasible` issue cites a `fact` or `inference` number. The explanation must cite every `infeasible` issue (the chair is told which).
- **brief.md:** the screen-fail filter of the earlier fix is gone (no longer needed). What we don't know lists the minor data gaps, then the missing numbers no listed issue carries.
- **Internal words:** "in the pack", "data pack" (not packaging) are refused in every public text, a screen check's constraint, the critic's reason for a fail and a missing number's explanation.
- `ROSTER_CONTRACT` is now `2026-12-13.one-record-per-finding`. Tests: 49 (the brief-filter test replaced by assertions in the screen-fail run test; a new test for the reason rules and the internal words).
- **Run** (user approved; `outputs/dev/split-1312/20261213-232605-sample-c/`, contract `2026-12-13.one-record-per-finding`): `not_valid` by `screen_fail`, 6 turns, one retry (the regulatory expert named `raw_material` in a check's evidence). The colour conflict is now in verdict.json once (I1, infeasible, with its 4.5 % fact, area `raw_material`) and in brief.md once; one reason (`rules_out`, citing I1); `screen_fails` points to I1. The unknown checks are six minor data gaps (whiteness, EU safety documentation, heavy metals, microbiology, EU labelling and claims, moisture and particle size), all in brief.md's What we don't know. No id or "pack" in any prose. Still seen: `missing_data` is empty (the missing numbers sit inside the data-gap issues; it lists only the ones reasons cite); two labels say "cosmetic bentonite P01" because `standards.csv` names its row that way (environment data, not an input); one issue detail says "or the brief"; the critic's reason ends with process talk ("within the raw-material screener's area").
- **Then, after the user read the minor issues:** all six unknown checks had become *minor* data gaps by a fixed code rule, though EU safety documentation, heavy metals and microbiology are legal musts (the critic had said "safety-data gap understated as minor" in the second rerun), and minor I2 "whiteness verified by lab data" was the blocking colour conflict again (one screener ran two checks on one constraint). Fixed: each check now says `would_stop_idea` (the screener's judgement), and an unknown check becomes a blocking data gap when true, a minor one when false; the screen task says one check per constraint, with no second check for measuring a property that already fails on stated facts. Consequence for runs that pass the screen: blocking data gaps go into the debate, so a mandatory unknown makes the label `valid_with_changes` with a change to settle it (A, B, P01, P02 not yet run with this). Tests: 49.
- **Run** (`outputs/dev/split-1312/20261213-234557-sample-c/`, user approved): `not_valid` by `screen_fail`, 6 turns, one retry (the regulatory expert wrote "from the pack" in a claim; the new word check sent it back). The severities now follow the screeners: EU cosmetics regulation, heavy metals and microbiology are blocking data gaps; swelling index, particle size, EU labelling and the moisture/particle-size limits are minor. No whiteness check beside the colour fail. **Still repeated, across experts:** the raw-material expert's I2 "heavy metals and microbiology safety limits" and the regulatory expert's I6 (heavy-metal test data) and I7 (microbiology test data) are the same two gaps, and raw material's I4 (particle size) overlaps regulatory's I9 (moisture and particle size against the listed limits). Each screener checked the clay's missing lab values from its own side; nothing merges findings across screeners (to-do 13).
- **Merge across screeners** (the user chose the critic merge). The screen critic's reply now has `duplicates[{keep, merge, reason}]`: sets of issues opened from the checks that state one finding, keeping the one that states it most fully (a failed check's over an unknown one). Code checks the sets (only issues from this screen's checks, each once, no fail merged into an unknown) and merges them (`RunState.merge_duplicates`): a merged issue gets status `duplicate` (set by code only) and `merged_into`, its numbers move to the kept issue, which lists it in `merged_from` and turns blocking if a merged one was. A confirmed fail maps to the kept issue (`RunState.kept`). Nobody can update or cite a duplicate. verdict.json issue entries gain `merged_from` (`[{id, area}]`), and their numbers drop a repeated figure; duplicates appear in no list, and brief.md's issue count leaves them out. The agent log says "Same finding: … merged into …". `ROSTER_CONTRACT` is now `2026-12-13.merge-duplicates`. Tests: 50 (a new run test: a valid and a rejected merge, the severity raise, numbers moving, the verdict and the closed duplicate).
- **Run** (`outputs/dev/split-1312/20261213-235935-sample-c/`, user approved, contract `2026-12-13.merge-duplicates`): `not_valid` by `screen_fail`, 6 turns, 145 s, one retry (the raw-material expert wrote "in the pack" in two missing numbers' explanations). The critic merged both repeats on its first attempt: the regulatory heavy-metals (I5) and microbiology (I6) gaps into raw material's "heavy metals and microbiology purity" (I2), and raw material's particle size (I3) into regulatory's broader "EU cosmetic-grade moisture and particle-size specification" (I8), keeping the fuller issue both times. brief.md lists each finding once: blocking are the colour conflict (cannot be fixed), heavy metals and microbiology, and EU cosmetic safety and market access (data missing); unknown are EU labelling, moisture and particle size, ISO 9001. Footer: 7 issues raised (10 opened, 3 merged). Leftovers: I2 carries four missing numbers (the deposit's content and the cosmetic limit, for each property: different quantities, so kept); I1's detail starts with a file path (`data/02_raw_material.md states …`); `missing_data` is still empty; the critic's own minor I10 (the mineral pass overstates face-powder suitability) is in `minor_issues` but not in brief.md, which lists only data gaps under What we don't know.
- **Names counted into numbers** (after the user asked what `t004.n6` "Target markets named in the brief: 1 markets, fact, prompt" means). It meant "the idea targets the EU": the regulatory expert counted it into a figure to have something to cite, as it did with "0 EU-specific standards" and "0 EU rows in markets.csv". The count says nothing on its own and is not a fact the prompt states. Cause: the process pushes every finding onto a number (an explanation reason had to cite one), and the unit examples suggested counts (`standards`). Fixed (no rerun, at the user's request): the shared rules say a number is a quantity that is measured, stated or estimated, and a name, a category or whether something exists is said in words ("1 market" and "0 standards" given as what not to do); `NumberIn.value` says the same and the unit examples no longer suggest counting listed items; an explanation reason may cite an issue alone, as a decision reason already could (the reason that rules the idea out still needs its fact or inference). Also: the shared rules told every agent that a fact "names the pack file", which likely taught them the word behind the "in the pack" retries; it now says "the document's file". Code cannot tell "1 market" from a real count, so this rests on the prompts; check it in the next runs. Tests: 52.

## Benchmark of untested profiles (14.12)

At the user's request, three product profiles never run before, through `POST /runs` with the bentonite environment (raw material, the three equipment files, the three market files, `pack.yaml`; no profile, no `05_sample_inputs.md`, no `data/README.md`), the free smoke profile, run in parallel: `outputs/dev/bench-1412/`. A benchmark, not deliverables.

| | P04 sulfur-bentonite fertilizer | P06 road-soil stabilizer | P07 Al-pillared clay catalyst |
|---|---|---|---|
| Label | valid_with_changes | valid_with_changes (2 of 5 experts not_valid) | valid_with_changes |
| Turns, extra attempts, time | 60, 7, 732 s | 70, 3, 832 s | 73, 3, 722 s |
| Blocking / minor issues | 13 / 14 | 20 / 11 | 13 / 12 |
| Payback (checked by hand) | 26.9 months, correct | 30 months, correct | 74 months, correct |
| Rating | 7.5 / 10 | 5.5 / 10 | 6 / 10 |

- **Good.** The profiles were read closely: P04's net mass in litres beside a 1.3 kg bucket, its 0.5 mm granule against lines that make 3–8 mm, and "toxic, flammable, explosive" under the label's ecology heading; P07's unsupported "pilot technology fully worked out" and the effect of iron oxide on a catalyst beyond colour. P04's market expert found the 90 % sulfur-bentonite rows (200–620 USD/t) and turned them into a sulfur-equivalent range for a 60 % product (133–413 USD/t) before setting 300 USD/t. P06 said correctly that no comparable price exists and did not apply the drilling standard (API 13A); P07 found no pillaring or calcining equipment. Every assumption is labelled, and no name or yes/no is counted into a number any more (the 14.12 fix held). In P06 the critic opened issues against the two not_valid leanings that rested on missing data alone.
- **Found and fixed (14.12, no rerun yet; to-do 15):**
  - **One agent opened five issues twice (P06).** The process expert asked the chair a question in its opening; after the answer it spoke again in the same step and repeated its first reply, issues included, so brief.md listed "No production scale stated" and three others twice. Now `normalize_message` turns an issue the agent opened already, under the same title, into a note on that issue (no retry spent), and the continuation text names the issues its first reply opened.
  - **One finding recorded by several experts in the debate** (P06: three issues saying no target market is named; the screen merge covers only the screen). The critic's final review now also gives `duplicates` over the standing idea issues, merged by code before the label is set.
  - **The critic's final opinion had no reasons (P06).** It now needs at least one.
  - **Severity: P07's light-grey colour was a blocking data gap**, though a catalyst carrier does not depend on colour. `would_stop_idea` now says a property the product's use does not depend on is false.
  - **brief.md's title was a paragraph** ("P04: P04 sulfur-bentonite soil fertilizer. Stated purpose: …"). The intake brief has a short `title` (at most 12 words), the heading of brief.md, and a repeated input id in front of it is dropped.
  - **"in the pack" still caused two retries.** Its source is the data itself (`02_raw_material.md` says "no lab data in this pack"); the shared rules now tell the agents to say "the documents" instead.
- **Not fixed:** every debated run ends `valid_with_changes` (to-do 14, the user's decision); one plan draft was cut off at 8000 tokens (P04 market expert) and retried.
- Tests: 55 (new: an issue opened again becomes a note; the critic's opinion needs a reason; the final review merges one finding, with the continuation text and the short title, in a full run).
- **Rerun of P06 after the fixes** (user approved; `outputs/dev/bench-1412/20261214-004334-p06-waterproofing-construction/`). At the user's request the environment had **no `pack.yaml`** (the documents only: raw material, equipment, market), so the creator chose the team: chair, critic, `raw_material_process`, `geotechnical_civil` (new, and right for a soil additive), `regulation_standards`, `market_pricing`, `unit_economics`, and owners for all 11 plan fields. `valid_with_changes`, 62 turns, 3 extra attempts (one "in the pack" from the data, one premature `end_phase`, one invented `data_id`), 751 s. Every fix held: no agent opened an issue twice; the critic's final review merged four repeats (swelling, product form, dosage, market access) and the screen one (moisture); the critic's opinion has three reasons; blocking issues fell from 20 to 11, each a distinct finding. The plan is complete (10 t/h, 150 USD/t, 121.5 USD/t, CAPEX 1.8 M USD, payback 38 months; checked by hand: 28.5 USD/t × 20 000 t/year = 570 000 USD/year), and the quality checks are real geotechnical tests (Proctor, Atterberg limits, CBR, untreated controls). Rating: 7.5 / 10 (5.5 before). Left: the title was the profile's file heading ("P06_waterproofing_construction - Const Water Proof Classic: …"): code now drops a file name after the input id too, and the field says so (no rerun); the capacity target 10 t/h is labelled `fact` because it is PL-0002's capacity, though choosing it is an assumption; two experts still lean not_valid on missing market and cost data alone (to-do 14).

## Brief title and plan choices (15.12)

Two problems left over from the P06 rerun of 14.12, fixed offline. No run was made (runs need the user's approval).

- **The brief title copied the profile's file heading** ("P06_waterproofing_construction - Const Water Proof Classic: …"). The 14.12 strip only caught a file name at the start; "X (P06_…)" or "X from P06_….md" still got through.
  - The intake now checks `brief.title` (`RunState._title_errors`): a title naming the input id or a file name (a snake_case stem, a document extension) is a `wording:` problem, so the chair is asked again. The title also goes through the usual wording checks, so its 12-word cap, until now only stated in the field description, is enforced.
  - A wording problem is still accepted on the last attempt. The safety net `outputs.product_name` now drops the id or file name wherever it stands. On the 14.12 heading it gives "Const Water Proof Classic: Bentonite additive for stabilization of road soil".
- **The capacity target was a machine's rate labelled `fact`** (PL-0002's nameplate 10 t/h). The line's rate is a fact; the target chosen from it is not, and the field asks for an output per day or per year.
  - `_section_errors` refuses a capacity target whose unit is not per day, week, month or year, and refuses a `fact` for the capacity target or `price_per_unit` unless the manager gives it: source `prompt` or a file under `attachments/` (`CHOICE_FIELDS`; the attachment case was added before the 15.12 bench). The planner records a new `inference` (for example 10 t/h × 16 h × 70 % → 112 t/day, source the line's number) or a labelled `assumption`.
  - The two field descriptions say the same, so the model sees the rule before a retry.
- Tests: 57 (new: the target and the price are choices, not readings; the brief title names no id or file). The fake planner now works its target and price out as inferences.

## How far the company is (15.12)

Decision 1 of the handoff, "should the verdict be able to say *not for this company*?", settled by the user: option C. Every debated run so far ends `valid_with_changes`, because almost every finding is a data gap; P07 needs calcination and wet chemistry the company lacks and an automotive approval, and pays back in 74 months, yet reads like P04.

- **Options weighed.** A: a `not_for_us` issue status that code maps to `not_valid`. B: a fourth label. C: keep the label and its rule, and make the brief say how far this company is. The user chose C: the label answers "can this idea work", which is what the task's three labels ask.
- **What changed.**
  - A new change type, `new_capability`: a process, machine, plant or qualification the company does not have today and must add. It comes first in `ChangeType`, so it sorts first in `changes_needed` and in the brief's "Changes needed". The chair's `decide` task names it.
  - `brief.md` has a line under the verdict, rendered by code (`outputs._distance`): "**How far the company is from making it:** 2 new capabilities to add; then 2 lab tests, 1 supplier quote. Payback in the plan: 74 months (inference)." With no new capability it says "no new capability: the work uses what the company has". There is no line when there are no changes (`valid`, or `not_valid`).
  - The verdict rule, verdict.json's fields and the label are unchanged.
- **Not yet seen in a run.** The line is only as good as the chair's typing: a missing process typed as `redesign` reads as "no new capability". Rerun P07 to check.
- Tests: 58 (new: the brief says how far the company is from making it).

## Bench with attachments (15.12)

User approved. Four runs in parallel, **documents only** (no `pack.yaml`), `smoke` profile (agents on the free model; the creator on `AGENT_CREATOR_MODEL`), in `outputs/dev/bench-1512/`. `.env` must be loaded into the shell first (`set -a; . ./.env; set +a`); the script does not read it. Each prompt had one manager's attachment written for the test (targets and constraints only; no lab or market figures, nothing about the verdict):

| Prompt | Attachment | Says |
|---|---|---|
| P06 | `site_plan.md` | road contractors in Kazakhstan; 1 t big bags; prefer the existing line; season April–October |
| P07 | `board_note.md` | equipment budget up to 400 000 USD; no new wet-chemistry plant before 2028; buyers in Germany and the Czech Republic |
| sample B | `first_line.md`, team note "I want a pet-retail channel expert" | budget up to 60 000 USD; 5 kg PE bag; 300 t in the first year; pet stores and supermarkets in Yerevan and Tbilisi |
| sample C | `buyer_brief.md` | three private-label cosmetics houses in France and Italy; 25 kg bags to the filler; 2 t in the first year |

**Results.**
- **Sample C:** `not_valid` by screen fail on iron oxide 4.5 % against snow-white, 6 turns, 89 s. The trap holds without `pack.yaml`.
- **Sample B:** `valid_with_changes`, 64 turns, 680 s, 4 retries, 15 blocking issues. The team note became the market expert's role ("pet-retail and supermarket channels"); nothing reported as not followed. Target 300 t/year, a `fact` from the attachment; price 2.5 USD per 5 kg bag (general-knowledge assumption); CAPEX 57 000 USD citing the 60 000 budget; payback 32.6 months. The plan needs a packaging machine matched to the line rate (the listed one does 20 kg/h), yet the brief says "no new capability: the work uses what the company has".
- **P06:** `valid_with_changes`, 69 turns, 836 s, 1 retry, 18 blocking issues. Title "Bentonite additive for road soil stabilization". Target 121.6 t/day, an inference (line rate × hours × utilisation × 95 % yield). Payback "2.9 operating months" at full saleable capacity; the critic opened "Payback rests on capacity volume, not demand" as a blocking plan issue, and the brief shows it under "Open in the plan", but the "how far" line quotes 2.9 months with only "(inference)". The critic recommended `not_valid`; all five experts leaned `valid_with_changes`.
- **P07:** `valid_with_changes`, 71 turns, 786 s, 2 retries, 19 blocking issues. One `new_capability` change ("confirm existing wet-chemistry and calcination capacity, or add pillaring after 2028"); the automotive approval was typed `regulatory_step`. The process engineer screened the board's wet-chemistry limit as a fail; it became a `data_gap` because the documents do not prove the company has no wet-chemistry plant (the critic's issue I24). The plan's first CAPEX, 1.5 M USD, was flagged as over the board limit and revised to a "phase 1 pilot train" at 390 000 USD; the plan lists four machines the data does not have (pillaring reactor, filter press, calciner, bagging line). Payback 11.1 months on an assumed price of 5000 USD/t, against 74 months on 14.12.
- **All runs:** clean titles; no wording warnings accepted; "in the pack" (from the data's own wording) still caused a retry in three runs; the 15.12 target rule caused three retries, each fixed on the second attempt.
- **Ratings:** sample C correct; B 7 / 10; P06 6 / 10; P07 5.5 / 10. The proposals that follow from these runs are in the handoff's "To do after the 15.12 bench".

## Fixes after the 15.12 bench

The user asked why P07 rated 5.5 / 10 (the board's wet-chemistry limit buried as a data gap; a plan that funds wet chemistry now with CAPEX cut to fit the budget; an 11.1-month payback on an assumed price at the top of the brief; one new capability counted against four unlisted machines), then approved all five proposals. Built and tested offline; no run yet.

- **"How far" line** (`outputs._distance`): counts the plan's machines with no `data_id` and names up to three; says "no new capability named" when nothing is found instead of claiming the work uses what the company has; says "Payback in the plan: not settled (N blocking issues still open in the plan)" while a blocking plan issue stands; otherwise adds the assumed inputs ("resting on an assumed price and CAPEX"). Re-rendered from the saved 15.12 records (scratch only; `outputs/` untouched):
  - P07: "1 new capability to add; 4 machines the documents do not list (Pillaring reactor, Filter press, Calciner, …); then … Payback in the plan: 11.1 months (inference, resting on an assumed price and CAPEX)."
  - P06: "no new capability named; … Payback in the plan: not settled (2 blocking issues still open in the plan)."
  - Sample B: "1 machine the documents do not list (Packaging machine matched to line rate); … Payback in the plan: 32.6 months (inference, resting on an assumed price, cost and CAPEX)."
- **CAPEX not set from the budget** (`_section_errors`): a CAPEX `assumption` whose `source` cites a `fact` from the prompt or an attachment labelled budget, limit, ceiling, maximum or up to is refused; the message asks for an estimate built from the equipment and works, compared with the limit, and an issue when it is over. The `capex` field description says the same.
- **The manager's limits are given** (`context.RULES`, every role): a budget, date or process the manager rules out is judged as given, never a data gap for want of a document; when the documents list the company's equipment, what none lists is something to add, not missing data. Instruction only: code cannot tell a limit on the company from a product requirement in the prompt, so this needs a run to confirm.
- **Target message:** the hours and utilisation go in the number's explanation, not in `why` (two of the bench's three target retries).
- Tests: 59 (new: a CAPEX estimate is not set from the budget; the distance test covers unlisted machines, assumed inputs and a disputed payback).

## Rerun after the bench fixes (15.12)

User approved. P06, P07 and sample B again, same attachments and setup, in `outputs/dev/bench-1512b/`.

- **P07:** `not_valid` by screen fail in 6 turns. The process engineer failed the board's "no new wet-chemistry plant before 2028" against the listed equipment (no reactor, washing, filtration or calcination); the critic confirmed it. This is the new "limits are given" rule at work, but it also makes the label say "not for this company", which option C was meant to avoid: a decision for the user (handoff, decision 0).
- **Sample B:** `valid_with_changes`, 60 turns. CAPEX is now an `inference` of 110 000 USD built from item costs; the critic raised "Assumed CAPEX exceeds the stated first-line budget" as a blocking plan issue, so the "how far" line says the payback is not settled. Fix 3 worked as meant. The plan uses the listed packaging machine, so no unlisted machine is counted. One debate turn of the raw-material expert was skipped.
- **P06:** `valid_with_changes`, 57 turns. One `new_capability` (a big-bag filler) and one unlisted machine. Capacity target 56 t/day as an assumption. CAPEX 60 000 USD (an assumption for the filler alone, the line being existing), and so a payback of **0.7 months**, quoted in the "how far" line with its assumed inputs; nobody challenged it. A payback on the incremental CAPEX of an existing line is not wrong arithmetic, but a manager will misread it.
- Retries: 2, 3 and 0; no title or wording warnings.

## Verdict record clean-up (15.12)

The user asked for a read of `outputs/dev/bench-1512b/20261215-134253-sample-b/verdict.json` for inconsistencies, repeats, wrong fields and content with no meaning. What it showed, and what was built (all approved; tested offline, 61 tests, not yet run):

- **Repeats.** 133 number objects for 37 numbers: the activation dose was written out 8 times, heavy metals and the safety limit 7 times each. The same argument appeared four times (`reasons`, `changes_needed`, the critic's reasons, `positions`). **Built:** verdict.json writes each number once, in a top-level `numbers` list, and everything else cites it by id (`number_ids`; `missing_data` became `{number_ids}`); a figure recorded under several ids is cited everywhere by its earliest (`cite_numbers` in outputs.py). Id lists are printed on one line. Re-rendered from the saved state the file went from 1706 to 744 lines; brief.md reads the numbers from the list and came out identical. plan.json keeps its numbers in place (each mostly stands in one field).
- **`area` was not the topic.** It was filled from `against_agent`, the expert whose output was challenged, so "Activation recipe" read as `unit_economics` and "Unit cost and payback inputs" as `raw_material`. **Built:** the field is now `against_agent` (also in `merged_from`).
- **A short id in a source.** `t009.n5` had the source "t001.n3, n3". **Built:** `apply_turn` gives short ids in a number's `source` and `explanation` their ledger id.
- **Data gaps for proven findings.** 17 of 19 standing issues were `data_gap`, among them I21 (a 20 kg/h packer cannot pack 300 t a year: two facts) and I13 (no line has an activation step: read from the documents). Most carried no number at all, because issues opened in the debate had no `number_ids`. **Built:** `issues_opened` has `number_ids`; a figure in an issue's detail or a screen check's evidence must be one of the cited values (a `wording:` problem); a change to `data_gap`, by anyone, cites a `missing` number or the issue carries one, and an `unknown` screen check cites one; `data_gap` and `infeasible` updates add their numbers to the issue. The schema says a problem the figures already show stays open or answered.
- **Duplicates not merged.** I3 and I4 were one regulation issue split by country; `t017.n4` and `t019.n14` were the same wholesale price per bag under two ids and two unit spellings. **Built:** `_repeat_errors` sends back a new idea issue whose title shares two thirds of its content words with another idea issue's, screen checks of one constraint split in two, and a new missing number whose label is that close to one in the ledger.
- **Wording.** "none must be invented" and "the colour suitability pass asserts …" in issue details; "Data missing — lab test needed:" in front of every missing value's explanation; `t per year` next to `h/year`. **Built:** the procedure words are refused in public texts (`lint._PROCEDURE_WORDS`); `normalize_message` drops the "Data missing —" prefix and writes `X per Y` as `X/Y`.
- **Mixed change types and reasons.** A `supplier_quote` change held the wholesale price (market data) and the activation dose (a lab test); one reason joined granule durability with the line's bottleneck. **Built (instructions only):** one kind of work per change, one topic per reason; colour acceptability is not a number in "index points".
- **Verdict and plan disagreed.** verdict.json said only that the line's fit to the budget was unproven; plan.json put CAPEX at 110 000 USD against 60 000 and raised I27 as blocking. **Built:** `plan_blocking_issues` in verdict.json; the orchestrator writes verdict.json again after the plan (`_Run.rewrite_verdict`). Plan issues stay out of `blocking_issues` and `minor_issues`. The CAPEX's own `how`, which says both "unproven" and "does not fit", is model text: not fixed.
- **Soft problems.** The new record checks (a data gap with no missing number, an unknown check with none, a repeat) start with `soft:` and, like wording problems, are accepted on the last attempt (`lint.is_soft`), so they cannot fail a chair turn. A run will show what they cost in retries.

## Rerun after the verdict record clean-up (15.12)

User approved. Sample B again, same attachment and team note, documents only: `outputs/dev/bench-1512c/20261215-152900-sample-b/`. `valid_with_changes`, 60 turns, 695 s, 5 retries, no warnings.

- **What worked.** verdict.json is 985 lines (1706 in bench-1512b) with 61 numbers, each once; every cited id resolves and every listed number is cited. Issue entries carry `against_agent`. Every standing issue carries numbers; every data gap a `missing` one. The proven packaging bottleneck (20 kg/h packer against a 1 t/h line, 15 000 h a year) is `open`, not a gap, and so are three cost findings. `plan_blocking_issues` holds I28 (the plan's route mixes the two lines without verified capacities). Retries came from figures in issue details (2 turns), an agent id in screen evidence (1), an issue id in a claim (1) and the soft repeat checks (2 turns). The CAPEX is 57 000 USD (45 000 assumed for the small line plus 12 000 for a 1 t/h packer), 3 000 under the budget, payback 1.19 years at an assumed 3 USD a bag, with a sensitivity of 3.17 years at 2.50 USD; the arithmetic checks.
- **Fault 1 (fixed after the run).** A screen check repeating check 0 was never flagged: `if near := next(...)` is false when the index is 0. The regulation expert's "Armenia/EAEU product classification…" and "Georgia product classification…" stayed two blocking issues (I4, I5). Now `is not None`; a test covers it.
- **Fault 2 (fixed after the run).** The missing-number repeat check told the market expert that "Wholesale price … in Armenia" was the missing value "Retail price … in Armenia", and "… in Georgia" the one for Armenia. The expert merged all four into one number, "Retail and wholesale price … in Armenia and Georgia" in `AMD/GEL/5 kg bag`. A missing number now repeats another only when, besides being close, one label's words hold the other's (`_same_value`).
- **Fault 3 (fixed after the run).** The budget, the bag size and the first-year volume were listed twice, once from the prompt and once from the attachment: code compared figures only within documents, and the prompt is none. A figure the manager gives (prompt or attachment) with the same value, unit and label is now one figure. Re-rendered from the saved state: 58 numbers instead of 61.
- **Left as found.** I21 carries 20 numbers (its `data_gap` updates cited everything they mention); two inferences of 1000 kg/h (the packing rate needed) and two dryer-gas gaps (in m3/h and in USD/t) are separate ids; a mandatory limit for cat litter has the unit `%`; issue details are not checked for hedges ("may still be acceptable") or procedure ("not treated as blocking on colour alone"); the reasons, the changes, the positions and the critic's opinion still group the same issues four times, by design.

### Leftovers of bench 1512c (15.12)

The user asked to fix what the 1512c read left in the file (offline, 61 tests):

- **An issue with 20 numbers.** A `data_gap` update now adds only its `missing` numbers to the issue, an `infeasible` one only its facts (`state.CARRIED`).
- **One inference twice** (1000 kg/h, both from the line's 1 t/h). An inference or assumption with the same value and unit, resting on the same documents and ledger numbers, is one figure in verdict.json.
- **One gap twice in two units** ("Dryer gas consumption" in m3/h, "… for listed lines" in USD/t). A missing number whose label of three content words or more is held whole in another's is a repeat (`soft:`); the message says to cite it or say in the label what sets it apart.
- **A limit in `%` of nothing.** Instruction only: a number's label names the property and its subject ("Lead limit for cat litter in Armenia"); whether a rule exists is said in the issue's text.
- **Hedges and bookkeeping in issue texts.** Issue titles and details and screen evidence are checked for hedges; the procedure words now include "treated as blocking", "counted as a data gap", "not blocking".
- **The same issues grouped four times.** The four groupings stay (why, what to do, who leans where, the critic's view), but positions and the critic's opinion list only the numbers their issues do not carry. Re-rendered from the 1512c state: 952 lines, 57 numbers (985 and 61 as run).

## Rerun after the 1512c leftovers (15.12)

User approved. Sample B again, same setup: `outputs/dev/bench-1512d/20261215-164501-sample-b/`. `valid_with_changes`, 67 turns, 813 s, 10 retries, no warnings.

- **What held.** verdict.json: 1007 lines, 63 numbers, each once, every id resolves. The budget, bag size and volume appear once each (from the attachment). Per-country and retail/wholesale gaps stay separate numbers (Yerevan and Tbilisi shelf prices, Armenian and Georgian market size, a wholesale price), none merged. The 1000 kg/h packing rate appears once. The packaging bottleneck (20 kg/h, 15 000 h a year) is `open` with its facts and two missing values; every data gap carries a missing number. `plan_blocking_issues` holds the plan's CAPEX of 95 000 USD over the 60 000 USD budget (I25) and a contradiction the critic caught: the price field left missing while the payback of 12.3 months assumes 2.80 USD a bag (I26). The payback arithmetic checks: (2.80 − 1.253) × 60 000 bags = 92 820 USD a year against 95 000 USD.
- **Retries: 10, half of them avoidable.** The creator named the market expert `market`; the id check rejected the word "market" in market findings, in a chair note, in the decision and in the critic's plan review (5 turns). Fixed after the run: a one-word agent id counts only when written as a name (`lint.names_id`); all the rejected texts pass the new rule. The other retries: figures in issue details not among the cited numbers (3 turns), "invented" (2 turns: agents echo the rule "never invent"), one hedge in screen evidence, one repeated screen check and one unknown check without a missing number (the soft checks working), a capacity target in `t/h` read from the data.
- **Left as found.** Two experts recorded the clay's heavy metals and microbiology under different wording ("Heavy metals content of company bentonite", "Heavy-metal content of the company clay"): the label check is lexical, and the two are not close. Some missing "numbers" are not quantities ("Labelling and import documentation requirement" in `documented requirements`), despite the label instruction. One number holds two machines' capacities. Two issue details end with the document's "data missing — lab test needed". The cost per bag appears as 1.4 USD (the expert's estimate) and 1.253 USD (the critic's sum of the same components); the payback uses the second. I19 carries 17 numbers, all given when it was opened.

## Where the repeats come from (15.12)

The user asked why the repeats in bench-1512d's records appear, at harness level, then approved the fixes. Tested offline (62 tests); run in bench-1512e (next section).

**Causes found in 1512d's `state.json`:**

1. **Experts never saw the ledger or each other's turns**, only the numbers the chair cited in notes. The rules asked them to reuse ledger ids they could not see. The cost expert (t017) recorded PL-0001's capacity, power and footprint, PL-0002's capacity, and the hours worked out from them again, after the process expert had at t009; none of those ids had reached it. It recorded 45 of the 107 numbers.
2. **The brief gave experts number ids without values.** The chair wrote "Bag size is stated in numbers n2" into the brief's product text, which no check covered.
3. **Experts saw only their own issues,** so they raised consequences of others' findings as new issues ("Safety claims unsubstantiated" next to the heavy-metals gap; "Payback cannot be judged" next to the price and margin gaps). Screeners do not see each other's checks at all: raw material and regulatory both opened the heavy-metals gap (the critic merged them).
4. **The ledger could not correct a number.** The cost expert's 1.4 USD/bag (its parts add up to 1.253) stayed on I17, I18 and I19 after the critic recorded the right sum as a new number.
5. **Missing values cannot be compared by code**, and the label check is lexical: "Heavy metals content of company bentonite" and "Heavy-metal content of the company clay" stay two numbers.
6. **The output rules group the same issues four times:** reasons, changes, positions, the critic's opinion.
7. **A screen check's evidence becomes the issue's detail word for word,** with the document's "data missing — lab test needed".

**Built:**

- **What experts see** ([context.py](../src/tai/run/context.py)). Each expert's turn lists the numbers other agents added since its last turn (`new_numbers`, `RunState.numbers_seen`) and the other areas' idea issues it has not been shown (`other_issues`, `RunState.issues_shown`); the first message gives the brief's numbers with their values. `turn_message` returns a `Delivery`, so what was shown is marked seen only when the turn succeeds.
- **The ledger reuses ids** (`RunState._number_ids`, `figure_key` and `reusable` in [state.py](../src/tai/run/state.py)): a manager's figure, a document fact from the same row id, or an inference or assumption with the same value from the same ledger numbers keeps the first id. A markdown fact with no row id is not reused (it may be another value of the same size); the outputs still cite it once. The outputs' figure key is now the same function, with row ids added, so two rows of one document with the same value are no longer merged in verdict.json. Replayed on 1512d's ledger: 6 of 107 numbers kept under earlier ids, all the real repeats. Not merged: PL-0002 and the EQ-0009 pelletiser (10 t/h each), and two unrelated 0.04 USD/bag figures.
- **Corrections** (`NumberIn.replaces`, `RunState._replace`, `RunState.current`): same unit, a fact only by a fact, a number corrected once; issues and later citations move to the correction, and the outputs cite it.
- **Smaller:** positions name no issues (schema and verdict.json; their numbers exclude what the reasons cite or carry); screen evidence loses "data missing —" anywhere in it; the brief's texts may not name number ids (`_brief_id_errors`, a `wording:` problem).

**Not changed:** the critic's opinion keeps its issues (it is given before the chair decides, as an independent check); reasons and changes still cover every standing blocking issue; missing values are still compared by label only.

## Rerun after the repeat fixes (15.12)

User approved. Sample B again, same setup: `outputs/dev/bench-1512e/20261215-174119-sample-b/`. `valid_with_changes`, 53 turns (67 in 1512d), 731 s, 11 retries, no warnings. 11 blocking issues, 3 more left by the plan (CAPEX 75 000 USD assumed over the 60 000 USD budget; an ex-works price of 2.20 USD a bag with no local margin evidence; a capital allowance missing dust collection and the corrected packaging). Payback 19.1 months: 87 000 USD (75 000 capital + 12 000 working capital) over 54 600 USD a year ((2.20 − 1.14 − 0.15) × 60 000 bags), checked.

- **What the fixes did.** 18 expert turns listed the numbers others had recorded and 14 the other areas' issues. No figure was recorded twice: the ledger has 93 numbers (107 in 1512d), and no `kept_as` was needed. The same-value pairs left are different figures (PL-0002 and the EQ-0009 pelletiser at 10 t/h; two hour counts worked out from them; unrelated cost assumptions of 0.20 and 0.05 USD a bag). No two missing numbers name one value. No issue repeats another, and the critic merged none. Six corrections: the critic relabelled the clay's CEC (same value), and the cost expert, in the plan's revise step, replaced its electricity cost (PL-0001 to PL-0002), cash and full cost per bag (1.18 to 1.14, 1.43 to 1.39), margin and payback (14.7 to 19.1 months, now with working capital and allowances); verdict.json and plan.json cite only the corrections. No "data missing" in verdict.json; no ids in the brief's texts; positions without issues. verdict.json: 904 lines, 50 numbers, every id resolves. Prompt tokens 2.75 M (3.46 M in 1512d).
- **Retries: 11.** Five came from "5" (the bag size, as in "5 kg bag") written into issue details, a reason, plan steps and a `why` without citing the bag-size number; two from a timeout and a hedge; one each from the critic naming an expert, "colour pass", a capacity target in `t`, an unknown check without a missing number, and a CAPEX resting on the budget.
- **Left as found.** The team had no regulatory or safety expert (the creator chose a market-access expert and the pet-retail channel expert the notes asked for), and nobody examined heavy metals or dust: 1512d's regulatory expert had. One margin "correction" names a different quantity (before tax → after tax and allowances); it is a revised estimate rather than a slip. One expert recorded "Dust collection specification" and later "Dust collection system capacity" as two missing values.

## Team guidance and the manager's figures (15.12)

After bench-1512e the user approved both fixes and asked for a file of guidance on picking the specialists, passed to the creator at every bootstrap. Tested offline (64 tests), not yet run.

- **Team guidance** ([config/team_guidance.md](../config/team_guidance.md), `TeamGuidance` in [config.py](../src/tai/bootstrap/config.py)). Markdown, read at every bootstrap (`AGENT_TEAM_GUIDANCE` for another path; a bootstrap without it fails) and given to the creator word for word, before the catalog. Its `## Areas every team covers` bullets (raw material, process and equipment, safety and regulation, market and pricing, unit economics) are read by code: the creator's schema has a required `coverage` key per area, and `validate_roster` checks that each names an expert taking part in the screen or the debate whose role or system prompt names the area. The advice part says a product people or animals touch, breathe or eat needs safety and regulation most, that it never shares an agent with market and pricing, and that an expert the notes ask for comes on top of the areas. `Roster.coverage` is saved, printed by `run_idea.py` and returned by `GET /runs/{id}`. Why: bench-1512e's team had a market-access and a pet-retail channel expert but no one for safety, and heavy metals and dust were never examined.
- **The manager's figures** (`given` in `lint.quantity_problems`, `RunState._given`). A fact from the prompt or an attachment may be written in an output text, an issue detail or screen evidence with its unit ("5 kg bag", "60,000 USD", "300 tonnes") without citing it; without the unit or with another unit it still needs a citation. Why: 5 of bench-1512e's 11 retries were "5 kg bag".

## Rerun after the team guidance (15.12)

User approved. Sample B again, same setup: `outputs/dev/bench-1512f/20261215-181621-sample-b/`. `valid_with_changes` (the chair's; all five experts and the critic lean the same way), 73 turns (53 in 1512e; one expert more and a longer plan review), 1164 s, 11 retries, 3.66 M prompt tokens (about 50 000 a turn, as in 1512e). 14 blocking issues and 1 from the plan (CAPEX 110 000 USD against the 60 000 USD budget); payback 23.2 months, checked: 110 000 / (60 000 bags × (3.00 − 2.05) USD).

- **The team guidance worked.** The creator's first reply was a one-agent stub, rejected by code; the second named an expert for every area (`coverage`), a `safety_regulation` expert among them, in the screen, the debate and the plan, and folded the pet-retail channel the notes asked for into `market_pricing`. Heavy metals and microbiology (I3), the cat-litter standard and certification in Armenia and Georgia (I4) and dust for cats and handlers (I7) each became a blocking data gap, with a lab test or a regulatory step in the changes.
- **The manager's-figure rule worked.** No retry for "5 kg" (5 of 11 in 1512e).
- **Retries: 11.** Four came from one number: the critic (I23, then I34) found that the dust-collection number for PL-0002 cited the line's `data_gaps` field, which does not mention dust collection, and asked for it to be recorded again with the right source; each time the duplicate-missing check sent the expert back to "cite t021.n1", because that check runs even on a number that sets `replaces`. The rest: two for a capacity target in `t` instead of `t/year`, wording (hedges, "in the pack", procedure words, an id), a timeout, a chair update of a settled issue.
- **Repeats.** The ledger has 103 numbers, none recorded twice; the 6 corrections changed only explanations (the critic asked for the basis of the CAPEX, cost and price placeholders) and one kind (electricity per tonne, inference to assumption). Two near-repeats are left: I1 (swelling and clumping, "including after any soda activation") and I9 (soda activation dose not tested) cite the same numbers and share one lab test; the missing capacities of PL-0002's machines are recorded once together (t009.n20) and again one by one in the plan (t052.n2–n6).
- **Inconsistencies.** The plan builds a 1 t/h line (PL-0001's rate, its CAPEX basis) from PL-0002's machines (a 10 t/h line). The critic raised this (I32); the answer dropped the 10 t/h disc pelletizer's id (EQ-0009) and the critic resolved it. The plan lists the disc pelletizer and the automatic packaging machine with `data_id` null although the documents list them (EQ-0009, EQ-0012), so the brief says "3 machines the documents do not list". The verdict's packaging bottleneck (I11) is PL-0001's 20 kg/h packer, while the plan's machines are PL-0002's. The verdict says payback cannot be worked out (I20) and the plan gives 23.2 months on placeholders; the brief says the plan's payback is not settled, which covers it.

**Built after (user approved, offline, 65 tests):**

- **A gap can be corrected** (`RunState._repeat_errors`). A missing number whose label is close to a ledger gap is no longer sent back when it names that gap in `replaces`; a gap corrected already no longer counts; the message for a repeat says to use `replaces` when the old gap's source or wording is wrong.
- **A listed machine needs its id** (`state.listed_ids`, `RunState._section_errors`). A plan machine with no `data_id` whose name is a cell of a CSV document's row is sent back (`soft:`) with the row ids (up to five): give the id and plan with that machine's listed capacity, or name the machine meant so that it differs. On the 1512f plan it flags exactly the disc pelletizer (EQ-0009) and the automatic packaging machine (EQ-0012); the dust collection system, which no document lists, passes.

## Sample A after the 1512f fixes (15.12)

User approved. Sample A, documents only, no attachment or team notes: `outputs/dev/bench-1512g/20261215-192936-sample-a/`. `valid_with_changes` (the chair's; the five experts and the critic lean the same way), 67 turns, 723 s, 6 retries, 3.32 M prompt tokens. 14 blocking issues and 1 from the plan.

- **The team.** The creator named an expert for each area of the team guidance at the first try. The safety and regulation expert raised heavy metals for a food processing aid (I3, with raw material's heavy-metals issue merged into it by the critic), acid residue in the oil (I4), microbiology (I5), the Russia and CIS standard and certification (I6), labelling (I7, minor) and dust exposure (I8).
- **The plan.** A redesigned powder line: crushing, acid activation, washing and neutralisation, filtration, drying, milling, sieving, packing and effluent handling, at 1 t/h (16 t/day). CAPEX 280 000 USD, the sum of seven labelled allowances, over the 130 000 USD limit and raised as a blocking plan issue (I22); the CAPEX check first refused an estimate resting on the limit. Cost 55 RUB/kg, the sum of seven labelled components, against an assumed price of 75 RUB/kg. Payback 19.4 months, checked: 280 000 USD × 90 RUB/USD = 25.2 M RUB, divided by 15.6 M RUB a year (13 RUB/kg net × 1 200 t/year, at 30 % of 16 t/day over 250 days).
- **The 1512f fixes did not get a chance to act.** No expert corrected a gap; the four machines the plan names without an id (acid activation reactor, filter press, powder packaging machine, effluent treatment unit) are in no document, so the machine check stayed silent, rightly. Sample B is the run that shows them.
- **Retries: 6.** A hedge, "in the pack", the CAPEX resting on the limit, then a figure (150000) in its issue's detail, figures in the critic's issue details, a "1" in the capacity target's `why`.
- **Repeats and inconsistencies.** The ledger has 94 numbers and 4 corrections (the cost expert replacing single-figure assumptions by built-up sums). The cost first rested on the price ("about 73 % of planned price"); after the critic's I23 it was rebuilt from seven components that add up to the same 55 RUB/kg, which code cannot tell from a real build-up. As in sample B, the verdict says CAPEX and payback are missing (I9, I19) while the plan gives placeholder estimates, and the brief says the plan's payback is not settled. One reason states a fact without its consequence ("The listed complete lines produce granules between 3 mm and 8 mm for cat litter", for I11: the product is a powder). **Ids the outputs do not hold:** verdict.json names t064.n18–n24 (the CAPEX parts, in the CAPEX's `source`) without giving them in its `numbers` list, and plan.json names 20 ids it does not embed; 1512e's and 1512f's plan.json had the same (5 and 2).

**Built after (user approved, offline, 66 tests):** every ledger id an output names can be looked up in it (`named_numbers` in [outputs.py](../src/tai/run/outputs.py)). verdict.json lists, after the numbers it cites, the numbers their sources and explanations name, and those these name in turn; plan.json gets them in a final `named_numbers` list; a corrected id in a source or an explanation is written as its correction (`number_object(n, state)`). Applied to the saved outputs: 1512g gains 7 numbers in verdict.json and 28 in plan.json, 1512f 2 in plan.json, 1512e 15 in plan.json, and none of them is left naming an id it does not hold.

## Sample B after all the 15.12 fixes (15.12)

User approved. Sample B, same setup as 1512f: `outputs/dev/bench-1512h/20261215-195209-sample-b/`. `valid_with_changes` (the chair's; the five experts and the critic lean the same way), 57 turns, 637 s, 9 retries, 2.80 M prompt tokens (3.66 M in 1512f). 11 blocking issues and 1 from the plan (CAPEX 72 000 USD over the 60 000 USD budget). Payback 13.1 months, checked: 72 000 / ((3.0 − 1.9) USD × 60 000 bags / 12).

- **The team.** An expert for each area at the first try; the market expert is `market_channel_pricing`, covering the pet-retail channel the notes asked for. The chair skipped `raw_material` for the rest of the debate.
- **The plan is one line.** PL-0001 (1 t/h) with the grinding, mixing and sieving it lacks taken from PL-0002's listed machines (EQ-0007, EQ-0008, EQ-0011), each with its id; the packer the documents lack is named as a different machine ("Packaging Machine 5 kg PE"), and the dust collection system is in no document. No retry from the machine check or the gap correction: the plan named its machines right, and no gap needed correcting.
- **Outputs.** No id left unresolved: verdict.json holds 44 numbers, plan.json 2 in `named_numbers`.
- **Retries: 9.** Two for a capacity target first given in `t` (as in 1512f), one for quality checks over 25 words, the CAPEX resting on the budget and then a figure in its issue's detail, three hedges, a screen check with no missing number.
- **Repeats.** The critic merged the safety expert's heavy-metals and microbiology issues into raw material's purity issue (I4, I5 into I2). Left: "Payback and margin cannot be assessed" (I17) is the consequence of the line-price and cost gaps (I9, I18), and "Label claims cannot be substantiated" (I13) of the performance and purity gaps (I1, I2); the dust-collection gap is recorded twice (t009.n15 for both lines, t019.n5 for the workplace limit). As before, the verdict says payback is uncalculated while the plan gives 13.1 months on placeholders; the brief says the plan's payback is not settled. The plan's cost is in `USD/bag` and its price in `USD/5 kg bag`. The critic's I32 (the CAPEX build-up does not price the added mill and mixer) stayed open.
