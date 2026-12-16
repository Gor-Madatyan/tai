# 13.12: the speaking model, decisions and first build

_Archive. From the handoff of 13.–14.12.2026 (the decisions behind the sequential, chair-led speaking model, and what was built on 13.12), plus the build notes of the speaking-model design page. The live docs describe the current system; see [the archive index](README.md) for the rest of the archive._

Status as of 14.12.2026. Deadline 16.12; we aim for 15.12.

This handoff replaces the previous one (in git history: `0ff5c39:docs/handoff.md`). It is written for whoever works on the system next. **The new speaking model is built** on branch `speaking-model` and passes the offline tests. The **first smoke runs** (sample C, P02, P01, with the user's approval) worked end to end; they showed long wall times, stalled calls and avoidable retries, which were fixed the same day. A smoke rerun of P01, sample A and sample B after the fixes had no retries and no stalled calls, and P01 took 24% less time (see [First smoke runs](1312-runs.md#first-smoke-runs-1312)). The analysis of those runs showed that the outputs did not match the brief's format and that the chair's free wording contradicted its own label, so on the same day the **output format, the verdict rule and the wording checks** were rebuilt (see [Output format and the verdict rule](1312-runs.md#output-format-and-the-verdict-rule-1312)); committed with the P0 fixes as `9637a2f`. A smoke run of the new format (P01, P02, samples A, B, C) gave consistent labels: P01 and P02 now agree (see [Smoke run of the new format](1312-runs.md#smoke-run-of-the-new-format-1312)). It also showed 4–6 retries per debated run and plans with no money figures. The screen-fail reason effects were corrected. The user then judged that most of the remaining problems come from an under-engineered harness, not from missing post-processing, and asked for a proposal: see [Harness contract proposal](1312-runs.md#harness-contract-proposal-1312). After the typed plan fields, a new roster and a smoke run of the same five ideas, retries fell from 20 to 4 and the labels held, but the plans still had no money figures (see [Smoke run of the typed plan fields](1312-fixes.md#smoke-run-of-the-typed-plan-fields-1312)). With money estimates allowed to rest on general industry knowledge, every plan now has price, cost, CAPEX and payback, with consistent arithmetic (see [Smoke run of the money estimates](1312-fixes.md#smoke-run-of-the-money-estimates-1312)).

**Latest review, 13.12.2026.** [Making the harness deterministic and removing retries](1312-retry-free-plan.md) reviews A–G and the older optimization list. It verifies the 20 extra attempts and reproduces timing, status and output failures offline. The new target is zero automatic retries. **Its P0 fixes are done** (see [P0 fixes from the determinism review](1312-fixes.md#p0-fixes-from-the-determinism-review-1312)); its build steps are not. The user also approved labelled financial assumptions (proposal E). They are built together with typed plan fields (proposals A, C, D; see [Typed plan fields and labelled assumptions](1312-fixes.md#typed-plan-fields-and-labelled-assumptions-1312)), but take full effect only with a new roster (to-do 2).

**Latest change, 13.12.2026: the environment and the prompt are separate inputs** (user requirement; see [Environment and prompt split](1312-split.md#environment-and-prompt-split-1312) and [environment-and-prompt.md](../environment-and-prompt.md)). `PUT /environment` takes the reference documents (text only, optional guided `pack.yaml`) and calls no model. `POST /runs` takes the manager's prompt, optional team notes in prose and text attachments, and **bootstraps a team per run**. Managers write markdown or CSV only. This also fixed a **leak**: every earlier run gave every agent the whole `data/` folder, including `05_sample_inputs.md`, which says that Idea C is a trap. So no result so far counts until it is rerun. First check with real models (user-approved, sample C only, through the server): still `not_valid` without the answer key in view; see [First run of the split](1312-split.md#first-run-of-the-split-sample-c-1312).

**Start here (next session).**
- 13.12's work is on `main` (branch `speaking-model` was merged and deleted): the output format and P0 fixes (`9637a2f`), typed plan fields and labelled assumptions, the one-page brief, the roster contract, the typed-plan smoke run and its fixes (`65c174b`), the money estimates (`db6c915`) and the public-field validation (see [the last section](1312-fixes.md#public-field-validation-decisions-and-merge-1312)). `uv run pytest` gives 55 passing tests on the working tree (the environment and prompt split and its fixes are not committed yet). Ask the user before each commit.
- The latest benchmark is `outputs/dev/bench-1412/` (P04, P06, P07, never run before; see [Benchmark of untested profiles](1412-1512-bench.md#benchmark-of-untested-profiles-1412)). The latest screen-fail run is `outputs/dev/split-1312/20261213-235935-sample-c/` (one record per finding, severities set by the screeners, the same finding merged across screeners; the first split run was `20261213-221336-sample-c`) (sample C through `POST /runs`, see [First run of the split](1312-split.md#first-run-of-the-split-sample-c-1312)). The latest full set is in `outputs/dev/money-1312/<input_id>/` (before them: `outputs/dev/typed-1312/`) (gitignored; `trace/state.json` has every turn, rejected replies in `TurnRecord.rejected`, and per-run logs `log-<id>.txt` sit one level up). See [Smoke run of the money estimates](1312-fixes.md#smoke-run-of-the-money-estimates-1312).
- Every run now bootstraps its own roster (contract `2026-12-13.merge-duplicates`), saved as `roster.json` in its run directory. The `money-1312` roster and every older one are refused. Those runs also saw the inputs (see the leak above), so their results are a baseline only.
- Money figures: the user decided (13.12) that an assumption may rest on general industry knowledge, labelled as such; built and smoke-run, see [Smoke run of the money estimates](1312-fixes.md#smoke-run-of-the-money-estimates-1312).
- Do not run the harness without the user's approval: every run makes API calls.


## Where things stood (14.12)

The new speaking model was rebuilt in every layer and passed 42 offline tests; smoke runs had been made on samples A, B, C and P01, P02. The environment and prompt split was built but not yet run with real models, and no deliverable had been produced.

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
14. **The chair's verdict replaces "code decides the verdict".** That rule was our own design, not a brief requirement. It is stated in [phases.py](../../src/tai/orchestrator/phases.py), harness-optimization.md (removed; see git history) and other pages, which must be updated.

> **Superseded on 13.12 (agreed with the user, items 1–3 of the output proposal).** The label is again set by code, now from the issue list: a confirmed screen fail or an `infeasible` blocking issue gives `not_valid`, a standing blocking issue gives `valid_with_changes`, otherwise `valid`. `conditional` is renamed `valid_with_changes`. The chair keeps the final question and writes the reasons, the changes needed and the positions, which code checks for coverage and wording. See [Output format and the verdict rule](1312-runs.md#output-format-and-the-verdict-rule-1312).

### Documents and pools

15. **Every agent gets all documents**, once, as the first message of its pool (after the system prompt). Nothing is re-injected per turn.
16. **Each agent has one message pool for the whole run, and it only grows.** Each turn appends one user message (the turn's input) and one assistant message (the accepted reply). The prefix never changes, so provider prompt caching stays valid. There is no per-phase reset and no trimming.
17. **Role focus comes from stricter system prompts**, not from limiting documents. The creator's instructions must make each agent's scope explicit, and say to leave other areas alone.

### State and failure

18. **The issue list stays** (a light one), because the verdict and plan need to know what is still open. Statuses: `open`, `answered`, `resolved`, `data_gap`, and since 13.12 `infeasible` (no change can fix it, backed by a `fact` number). Since 13.12 every issue is also `about` the `idea` or the `record` (a miscitation, a duplicate number); record issues are always minor and should stay out of the verdict. See the [remaining citation gap](1312-retry-free-plan.md#what-the-handoff-understates).
19. **The number ledger stays unchanged**, with the "no bare numbers" rule and the output guard.
20. **Everything lives in memory during a run. There is no resume.** `state.json` is written once, at the end of the run or when it fails, for the audit trail.
21. **If a chair turn fails, the run fails** with a clear exception. This is an MVP, but outputs must still meet the quality bar. An expert or critic turn that fails is logged and skipped, as now.
22. **Limits go up.** The current caps were sized for the parallel model, and the chair now handles stopping.

### Inputs (13.12)

25. **Two inputs.** The environment (reference documents) is pushed on its own and calls no model. The prompt (what a manager asks, in prose) comes with each run. People write only markdown, and CSV or plain text for data; JSON is only the HTTP envelope. A guided `pack.yaml` stays optional.
26. **Bootstrap runs per run, after the prompt arrives.** The creator sees the prompt and the manager's team notes.
27. **Team notes are prose** and are read by the creator only. The manager cannot override the fixed limits (listed in [environment-and-prompt.md](../environment-and-prompt.md)); notes not followed are reported with the reason.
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

D6–D18 (the inbox, the critic's final opinion as its end-of-debate review, the chair's exemption from the per-agent cap, who may set each issue status, one question per agent per pass, removing agent ids from what experts see, no moderation in the screen, the checks on the decision, sticky routing by `session_id`, the router's settings, no `pack.yaml` among the documents, no `end_phase` before every debater has spoken, the verdict cap) are listed at the end of [speaking-model.md](../speaking-model.md). The places where the build differs from that page's first draft are listed under [Changed while building](1312-design.md#changed-while-building-1312).

## What was done (13.12)

The handoff's build steps 1–11 are done:

1. **Design page.** [speaking-model.md](../speaking-model.md).
2. **Phases and caps** ([phases.py](../../src/tai/orchestrator/phases.py)):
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
4. **Message pools** ([context.py](../../src/tai/run/context.py), [turn.py](../../src/tai/run/turn.py), [state.py](../../src/tai/run/state.py)):
   - one pool and one inbox per agent;
   - the first message holds all documents (`pack.yaml` excluded), the rules, the primary files, the team (chair and critic only), the idea and the brief;
   - retries run on a temporary copy;
   - the pool stores the applied reply;
   - other agents' ids are removed from text inserted for experts.
5. **Schema** ([schema.py](../../src/tai/run/schema.py)):
   - `ask_chair` replaces `needs`;
   - `issue_updates` with `answered`, `resolved`, `data_gap` and `open` replaces `issues_resolved`;
   - experts' issues have no `against_agent`;
   - new payloads: `PhaseOpening`, `Moderation`, `FinalOpinion`, `FinalQuestion`, `FinalAnswer`, `Decision`;
   - the chair's envelope has no claims, numbers or issues;
   - `check_message` takes per-turn `TurnRules`.
6. **Orchestrator** ([orchestrator.py](../../src/tai/run/orchestrator.py)):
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
9. **Outputs (replaced on 13.12, see [below](1312-runs.md#output-format-and-the-verdict-rule-1312)):** `verdict.json` had `method` (`chair` or `screen_fail`), `positions`, `critic_final_opinion`, `final_question` and `issues`. Uncited open issues are added to the conditions and uncited `data_gap` issues to the open questions.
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
11. **Docs:** every page in the old step 11 table was updated. current-state.md (removed; see git history) is marked as the old-model baseline.

**Routing model result (13.12):** the user confirmed that `perplexity/pplx-decider-v1.3:free` is on OpenRouter; `typesafe/jev-router` is also listed. It is called through OpenRouter's Decisions API (`POST /api/alpha/decisions`; a `choice` question returns `probabilities` and `confidence`). `TAI_ROUTER_MODEL` sets the model and `off` disables it; `TAI_ROUTER_THRESHOLD` defaults to 0.6.

**Caching result (13.12):** OpenRouter's docs say a manual `provider.order` turns sticky routing off. So instead of pinning a provider, every request carries `session_id = <run_id>:<agent>`. Anthropic models get the top-level `cache_control`, and `Usage` records `cached_tokens` and `cache_write_tokens`. Whether a different `response_format` per step breaks the cache could not be checked offline; it is to-do item 6.

## Risks to watch in the first runs (13.12)

- **Chair cost.** The chair's pool grows the fastest, because it receives every turn. If the creator puts the chair on Haiku (the catalog's "Moderator" mapping), its prompt will pass 100K tokens in the debate, where Haiku has a price surcharge. Caching offsets most of it. Measure.
- **Turn count and wall time.** The handoff estimates about 70–80 sequential turns and 10–15 minutes per run. The moderation turns are short, but each one re-reads a long pool. Measure.
- **Free models.** The decision model's `:free` endpoint may be rate limited; a failure only means the chair routes. A free endpoint's provider may also keep prompts. The dev and smoke catalogs already send the data to `:free` models, so this adds no new exposure.

## Changed while building (13.12)

These details were settled in code and differ from, or add to, the first draft of this page:

- In the plan phase the chair also moderates after the critic's review, so it can assign the critic's issues before the revise step. The critic cannot be called mid-draft.
- If the decision model picks `chair`, the chair routes the question; code never routes to the chair by itself.
- `max_request_depth` now has a minimum of 1 (top-level questions are always allowed).
- A pool is stored without its system prompt as well as without its first message.
- A rejected `end_phase` is sent back to the chair with the reason. During a question chain `next` is not checked at all, because it is ignored.

After the first smoke runs (13.12), to cut wall time and retries:

- The debaters answer the chair's final question **at the same time**. These turns are independent (no agent sees the others' answers) and change no issue, so decision 1 (no agent speaks in parallel) is relaxed only where it changes nothing an agent sees. The screen checks can run concurrently too (`screen.parallel`), but that is off by default since 13.12: a screener can update issues, and concurrent replies are checked against a state the other may change.
- Code fixes slips whose intent is clear instead of rejecting them (`normalize_message`, see [turn-layer.md](../turn-layer.md)): an expert's `resolved` on an issue it did not open becomes `answered`; the critic's issue aimed at the chair is left unassigned; the chair's `call_critic` when the critic cannot be called becomes `continue`. An update that keeps an issue's status is applied as a note.
- In the critic's schema `against_agent` is an enum of the roster's experts and the critic. The roster is fixed for a run, so the schema stays the same between turns. The chair's `next` keeps all four actions in its schema: the allowed set changes every turn, and a changing `response_format` may break the prompt cache.
- Each model call has a 180 s deadline; a broken (non-JSON) reply is asked again from the clean messages; the token floors went up to 4000, 8000 and 12000.

After the analysis of the new-model runs (13.12): P01, sample A and sample B all came out `conditional` with reasons that began "Not valid on current evidence…", bookkeeping issues leaked into the conditions, and P02, almost the same case as P01, got `not_valid` on data gaps alone. The outputs also did not have the brief's format. So:

- The labels are the brief's (`valid_with_changes` replaces `conditional`), and code sets the label from the issue list; the chair no longer chooses it. A new status, `infeasible`, carries "no change can fix this", backed by facts.
- Issues are `about: idea` or `about: record`; record issues do not affect the label.
- The chair writes typed reasons and changes that must cover the standing issues, and every text that reaches the outputs passes wording checks ([run/lint.py](../../src/tai/run/lint.py)).
- The plan is the brief's fields, each owned by one planner (`phases.plan.owners`); code assembles it. The chair writes only the summary.
- Code writes `agent_log.jsonl` and `brief.md`, numbers carry `how`, `why` or `what_would_resolve_it` by kind, a fact must name a document (or `prompt`), and a deliverable run writes `outputs/<input_id>/`.
