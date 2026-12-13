# Harness optimization: levers and known gaps

> For the current working tree, follow [Making the harness deterministic and removing retries](harness-determinism.md). It evaluates the ten levers below against the five new-format traces and replaces the earlier implementation order.

This page lists where the harness can be made cheaper, faster or better at judging, with the evidence for each lever and the code that would change. It was written against the **old** speaking model (concurrent steps, votes, one shared transcript; commit `4db158a`), and the "Now:" paragraphs describe that code. The sequential, chair-led model ([speaking-model.md](speaking-model.md)) has since done or made obsolete several levers. The status column below says which. Effects marked *estimate* are inferences from the measurements in [current-state.md](current-state.md), not results.

Ground rules that every change must keep (see CLAUDE.md): OpenRouter only, no bare numbers in outputs, no hand-editing `outputs/`, and `data/` stays private. Code decides the verdict label again, now from the issue list (`computed_label`, see [run-lifecycle.md](run-lifecycle.md#verdict)); the chair writes the reasons and changes around it. The labels are the brief's: `valid`, `valid_with_changes` (formerly `conditional`), `not_valid`.

## Summary

| # | Lever | Evidence | Effect | Effort | Main risk | Status (speaking model) |
|---|-------|----------|--------|--------|-----------|---|
| 1 | [Window the earlier turns](#1-window-the-earlier-turns) | Earlier turns are 60–73% of a late prompt | Large cost and latency cut | S–M | Agents lose cross-turn detail | **Obsolete.** There is no shared transcript; experts see only their own turns and the chair's notes |
| 2 | [Per-step views](#2-per-step-views-of-the-state) | The chair and voters get the whole transcript | Medium cost cut, sharper prompts | M | More code paths to test | **Done** in another form: per-agent pools and inboxes |
| 3 | [Cache-friendly prompt order](#3-cache-friendly-prompt-order) | Per-turn text sits at the top of the user message | Input cost cut on models with prefix caching | S | Small; needs measurement | **Done.** Append-only pools, documents first, sticky `session_id`, Anthropic `cache_control`. Measured on smoke. Paid comparison pending |
| 4 | [Trim documents and ledger](#4-trim-documents-and-the-ledger) | Documents 17–20% and ledger ~10% of a prompt; one CSV is ~44K characters | Medium cost cut | S–M | Grounding gets weaker | Open. Every agent now gets all documents once (cached), and no ledger dump |
| 5 | [Targeted rounds and a progress-based stop](#5-targeted-debate-rounds-and-a-better-stop-rule) | 3 rounds in every run; every expert speaks every round | ~10 fewer turns per run (estimate) | S | Fewer chances to respond | **Done.** The chair skips experts and ends the phase |
| 6 | [Split "blocking" from "data gap"](#6-separate-defects-from-data-gaps) | 9 of 12 runs `conditional`, 10–16 blocking issues still open | Verdicts that separate ideas | M (needs a human call) | Changes the meaning of the verdict | **Done** another way: a blocking issue is either standing (`open`, `answered`, `data_gap`: `valid_with_changes`, with a typed change such as a lab test) or `infeasible` (facts rule the idea out: `not_valid`). Code sets the label. Whether ideas now separate is to be measured |
| 7 | [Allow labelled assumptions](#7-allow-labelled-assumptions-for-economics) | 1 assumption in 12 runs; economics mostly `missing` | Usable scenario economics | S | Invented-looking figures | Partly done: the plan's `drafts` task allows a labelled assumption for a design choice (capacity target, pack size, shifts), never for a price, cost or test result, and the capacity target cannot be `missing` |
| 8 | [Give the critic structure and a second pass](#8-critic-structure-and-re-review) | The critic opens the most issues but has no payload; no review after `revise` | Better plans | S–M | One more turn | **Done.** The plan has a critic re-review; the critic gives a final opinion; `revise` reacts to plan-phase issues only |
| 9 | [Robustness and ops](#9-robustness-and-operations) | No rate limiting, no model fallback, no resume | Safer paid runs | S each | Little | Open (resume is now out of scope: the state is in memory) |
| 10 | [A measurement loop](#10-measure-before-and-after) | Comparisons are done by hand today | Every change becomes checkable | S | None | Open; `scripts/run_idea.py` now prints cached tokens and routing |

Recommended order for what is still open: 10 first, so each change can be measured, then 6 (check the verdict spread in the first runs), then 4 and 7. Measure quality on the **dev** profile, not smoke: the free smoke model may itself be the cause of the weak separation.

---

## 1. Window the earlier turns

**Now:** [`build_user_message`](../src/tai/run/context.py#L96-L97) appends every successful earlier turn, each with its summary, claims and payload JSON. In P04 that block is 181K characters (~45K tokens) by the end of the run: 61% of an expert's prompt, 59% of the critic's and 73% of the chair's. Debate and plan together take 96% of all prompt tokens.

**Options**, from simplest to most work:

- **Phase window.** Show the current phase's turns in full. Show earlier phases only as each agent's latest position or section plus its vote. The open issues and the ledger already carry the structured facts.
- **Round window.** In the debate, show the last round in full and only the summaries of earlier rounds. (The previous handoff proposed this; the planned speaking model in [handoff.md](handoff.md) replaces it with per-agent message pools.)
- **Relevance window.** Show in full the turns by agents with open issues against the reader, or that answered the reader's requests. Show the rest as summaries.

Where: `_turn_block` and the loop that calls it in [context.py](../src/tai/run/context.py). `TurnRecord.message` already has `summary`, so no state change is needed.

*Estimate:* late prompts shrink from ~60–75K to ~25–35K tokens, and total prompt tokens per run fall by roughly half.

Risk: an agent may re-raise a point it can no longer see was settled. Resolved issues stay in the prompt with their notes, which limits this.

## 2. Per-step views of the state

**Now:** every step gets the same sections. Examples of what this means:

- The chair's `assemble` turn gets all ~50 turns, the whole ledger and every issue. It needs the latest sections, the verdict and the open issues.
- `explain` needs the votes, the open blocking issues and the numbers they cite.
- `votes` needs the voter's own positions, the issues and the critic's last review.

**Change:** add a view spec to [`StepSpec`](../src/tai/run/schema.py#L164) that says which sections to include, and how: full, summary, or only the parts relevant to this agent. `build_user_message` then reads it. This builds on lever 1 and keeps the policy in one table next to the task texts.

## 3. Cache-friendly prompt order

**Now:** the user message begins with `# Your turn` / phase / step / agent / task, then the idea and documents. With provider-side prefix caching, only an exact shared prefix can be reused. Here that prefix is just the agent's system prompt (~1.2K characters), even though the idea, brief and documents (12–60K characters) repeat verbatim in every turn of the same agent.

**Change:**

1. Order the user message from the most stable to the least stable content: idea → documents → brief → run state (append-only parts first) → the turn header, task and extra at the very end.
2. Extend `Usage` ([inference/base.py](../src/tai/inference/base.py)) and the OpenRouter parser to record cached prompt tokens, so the effect can be measured.

Check each prod model's caching behaviour in the OpenRouter and provider docs before counting on savings. Some providers cache automatically above a minimum prefix length. Anthropic models (Haiku in the prod catalog) need explicit cache breakpoints.

Risk: low. Instructions placed last are often followed at least as well.

## 4. Trim documents and the ledger

**Documents:** `market_pricing` and the critic carry ~50–60K characters of documents in every turn. Most of it is one CSV (~44K characters) that the agent mainly needs for its opening and draft. Options:

- Include the full sources only in steps that create knowledge (`checks`, `openings`, `drafts`). In other steps, rely on the ledger facts already extracted. An agent that needs a document again can ask its owner through `needs`, because agents cannot fetch files themselves.
- Give the critic only the sources of the agents an issue is about, not the union of every expert's sources.
- Pre-digest large tables once per run into a compact view. Doing this in code (for example by filtering rows on the target market) keeps it deterministic.

Where: [`documents_for`](../src/tai/run/context.py#L31), and possibly a per-step flag in `StepSpec`.

**Ledger:** 136 lines (~28K characters) in P04, mostly `missing` placeholders. Options:

- Collapse `missing` entries into one line each without the long source text.
- Show only numbers that are cited by open issues, by the reader's own turns, or by the brief.

Where: `_number_line` and the ledger section in [context.py](../src/tai/run/context.py). The ledger itself must stay complete, because the output writers expand ids from it.

## 5. Targeted debate rounds and a better stop rule

**Now:** [`debate`](../src/tai/run/orchestrator.py#L129) runs every expert in every round while *any* blocking issue is open. That held in all 10 debated runs, so 3 rounds × (5 experts + critic) = 18 turns every time.

**Change:**

- Call in a round only the experts with an open issue against them, or opened by them. This is the same pattern as plan `revise` ([orchestrator.py](../src/tai/run/orchestrator.py#L171)).
- Stop when a round makes no progress: no issue resolved and no new blocking issue. Keep the existing early stop when no blocking issue is open.

The plan has a related problem. `revise` targets every planner with *any* open issue against it, debate issues included. So revise is triggered by issues the plan cannot address. Option: count only issues opened during the plan phase, or after `critic_review`. Issues have no phase field today, but the opening turn's phase is available through `history[0].turn`.

*Estimate:* 6–12 fewer debate turns per run, and the turns that are left are the expensive late ones.

## 6. Separate defects from data gaps

**Now:** experts mark missing data (no prices, no lab tests, no named standard) as `blocking`. The debate cannot close such issues, so every expert votes `conditional`, "conditional on getting the data", and 9 of 12 runs are `conditional`. The tally works as designed. The inputs to it do not separate ideas.

**Done (13.12), in a form close to option 2:** the status `infeasible` marks a blocking issue that facts rule out, and code sets the label from the statuses (see [speaking-model.md](speaking-model.md#the-verdict)). The options as they were weighed:

1. **Prompt only.** Change the `severity` description in [`IssueIn`](../src/tai/run/schema.py#L58) and the `openings` and `rounds` task texts: `blocking` is only for a problem that more data cannot fix, and missing data is `minor` plus a `missing` number. Cheapest; does not change the code rules.
2. **Schema.** Add an issue `kind` (`defect` vs `data_gap`), so code can tell them apart. Data gaps feed `verdict.conditions` and `open_questions` automatically, and the debate stop rule (lever 5) ignores them.
3. **Tally.** Have `tally_votes` treat a `conditional` vote that rests only on data gaps differently from one that rests on defects. Also require `conditional` votes to list concrete, reachable conditions (a new field in `VoteIn`). This changes the verdict rules in [phases.py](../src/tai/orchestrator/phases.py#L183), so agree it first.

Risk: genuinely unknowable ideas end up `valid` or `not_valid` too easily. Keep sample C, the trap that must stay `not_valid`, as a regression check.

## 7. Allow labelled assumptions for economics

**Now:** the [`RULES`](../src/tai/run/context.py#L17) say "Do not invent facts, suppliers, prices or figures". Read alongside each system prompt's "forbid inventing figures", agents treat `assumption` as forbidden: there is 1 assumption in all 12 runs. `unit_economics` therefore has nothing to compute and votes `conditional` with 3–6 blocking issues.

**Change:** say plainly that an `assumption` with a stated basis is allowed, and is expected for scenario economics (ranges, a sensitivity analysis on price or yield), and that it must never be presented as a fact. This could apply only to the economics step texts, or to roles named in the pack's `instructions`. The bare-number guard and number labelling make assumptions visible in the outputs, so the hard rule still holds.

## 8. Critic structure and re-review

**Now:** in the debate and the plan the critic has no payload, so all of its work is issues and claims. In the plan, the critic reviews the drafts once, and `revise` is never checked. The planned speaking model in [handoff.md](handoff.md) adds a critic re-review after `revise`.

**Options:**

- Give the critic a `reviews` payload: per agent, which claims are unsupported or mislabelled, and why. The critic can already resolve issues through `issues_resolved`. A payload would make its judgement per agent explicit, so code and the chair can use it, for example to pick revise targets.
- Add a second `critic_review` after `revise`, gated on revisions having happened, and possibly a second revision if blocking issues remain within `max_revisions`. Where: [`plan`](../src/tai/run/orchestrator.py#L166).
- Fix the chair's `PlanOutline.summary` description, which produced "Assemble the sections as …" in sample A. **Done (13.12):** the `assemble` task now asks for what is made, on which line, at what target and what must happen first, in at most 80 words.

## 9. Robustness and operations

| Gap | Where | Fix |
|-----|-------|-----|
| No concurrency limit. Up to 5 expert turns plus answers fire at once, and the server also runs many runs at once. Free and low-tier models will return 429. | [orchestrator.py](../src/tai/run/orchestrator.py) `step` / `dispatch`, [openrouter.py](../src/tai/inference/openrouter.py) | An `asyncio.Semaphore` per provider or per model, and a cap on concurrent runs in [api/runs.py](../src/tai/api/runs.py) |
| No model fallback. A turn that fails 3 times is skipped, even though the catalog describes a `fallback_chain`. | [turn.py](../src/tai/run/turn.py) | On the last attempt, or after `InferenceError`, retry on the next model in a code-side fallback list. Record `answered_by`, which already exists. |
| No resume. `run_idea` always starts at intake, so a crash late in a paid run loses everything. | [orchestrator.py](../src/tai/run/orchestrator.py) | Restart from the saved state at a phase boundary (the state already has `phase`, `votes`, `verdict_label`, ...) |
| No cancel endpoint, and server tasks are not cancelled at shutdown | [api/runs.py](../src/tai/api/runs.py) | `DELETE /runs/{id}` cancelling the task, and cancelling `app.state.runs` in the lifespan exit |
| Cost and cache reporting | [scripts/run_idea.py](../scripts/run_idea.py) `report` | Per-phase tokens and cost, and cached tokens (lever 3) |
| Rejected retries resend the full prompt | [turn.py](../src/tai/run/turn.py) | Fine for now. With caching (lever 3) the resend becomes cheap. Since the first smoke runs, slips with a clear intent are fixed by code instead of retried, and a broken reply is asked again without being sent back. |
| A stalled upstream can hold a call for minutes (OpenRouter answers `200` and keeps the connection open) | [openrouter.py](../src/tai/inference/openrouter.py) | Fixed: run turns set a 180 s deadline per call (`TAI_TURN_TIMEOUT`). |

## 10. Measure before and after

Today, comparisons are made by hand from `state.json`. A fixed loop makes every lever above checkable:

1. Bootstrap once and save the roster. Run every comparison with `--roster`, so team design does not add noise.
2. Run a fixed set: sample C (must stay `not_valid`), P02, P01, and 2–3 ideas that were `conditional` (now `valid_with_changes`). Run each at least twice, because models are not deterministic.
3. Record per run: verdict and method, turns, prompt and completion tokens per phase, cost, cached tokens, the largest prompt, wall time, issues opened, resolved and open-blocking, numbers by kind, retries and events.

The scratch scripts used for [current-state.md](current-state.md) did exactly this from `state.json`. A committed `scripts/run_stats.py` that prints that table for a list of run dirs would cost about 50 lines.

---

## Gaps between config, docs and code

These are not bugs in the run path, but they mislead a reader, or the creator model, which reads the catalog word for word.

| # | Where | What it says | What the code does |
|---|-------|--------------|--------------------|
| 1 | [model_catalog.yaml](../config/model_catalog.yaml) `rules` | ~~"never send the full pack to every agent; roles pull docs via tools"~~ | **Fixed:** the rule now says every agent gets all documents once and no agent has tools. |
| 2 | same | "code fallback: unknown id or rule violation -> use default_mapping; model call failure -> next model in fallback chain" | An unknown model id fails roster validation and the creator retries. A failed call is retried on the same model, then the turn is skipped. `default_mapping` and `fallback_chain` are text for the creator only. |
| 3 | same | `critic_family_must_differ`, `strong_calls_budget` | Not enforced. Only `models:` (allowlist) and `max_agents_per_model` are checked in `validate_roster`. |
| 4 | root [README](../README.md#configuration) | ~~"Code reads only the ids under `models:`"~~ | **Fixed:** the README now names `context_tokens` and `max_agents_per_model` as well. |
| 5 | [pyproject.toml](../pyproject.toml) | Dependencies: fastapi, httpx, pyyaml, uvicorn | `pydantic` is imported directly everywhere but comes in only through fastapi. `description` is still the uv placeholder. |
| 6 | previous handoff (`0ff5c39:docs/handoff.md`) | "the largest single prompt was 86K tokens" | The 12 runs now in `outputs/dev/` peak at ~70K. The 86K figure came from earlier runs. |
| 7 | `outputs/dev/*` | | Every run there predates the speaking model, and 13 of the 15 dirs no longer load as a `RunState` (no issue `phase`, `verdict_method: tally`). `GET /runs/{id}` answers `409` for them. Two early partial runs (`20261213-0846*`) still load, but would show as `running`. They are kept only as the baseline for [current-state.md](current-state.md). |
