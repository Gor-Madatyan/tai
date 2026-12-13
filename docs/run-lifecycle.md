# Run lifecycle: the orchestrator

Code: [run/orchestrator.py](../src/tai/run/orchestrator.py) (`run_idea` and the `_Run` phase runners), with the static phase table in [orchestrator/phases.py](../src/tai/orchestrator/phases.py) and the question router in [run/router.py](../src/tai/run/router.py). The design and the reasons behind it are in [speaking-model.md](speaking-model.md).

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

`run_idea(provider, pack, state, run_dir, router=None, trace_dir=None)` loops: it runs the phase's runner and asks `next_phase(phase, screen_failed=..., verdict=...)` for the next phase. When the loop ends, `status` is set to `done`, and `agent_log.jsonl`, `brief.md` (when there is a verdict) and `state.json` are written. `state.json` goes to `trace_dir` (default: `run_dir`) and is written **only once**: at the end, or when the run fails. A `RunFailed` exception propagates after the state is saved. Any other exception is wrapped: the state becomes `failed` with `"<Type>: <message>"`, is saved, and a `RunFailed` is raised. There is no resume.

**One turn at a time.** No two turns run concurrently, with one exception: the debaters' answers to the chair's final question, which open and update no issues. The screen checks run concurrently only if the pack sets `screen.parallel: true` (off by default: concurrent replies are checked against a state the other screener may change before they are applied).

## Building blocks

| Method | What it does |
|--------|--------------|
| `turn(agent, phase, step, **kw)` | Calls `run_turn`. An expert or critic turn that fails or hits a cap is logged as an **event** and returns `None`. A **chair** turn that fails raises `RunFailed`. A chair turn that hits the phase cap raises `_PhaseCapped`, which ends the phase. |
| `experts(phase)` | The phase's experts in the creator's speaking order (`roster.order`). Experts that are missing from the order go last, in roster order. |
| `open_phase(phase, order)` | The chair's `open` turn: one `PhaseOpening` note per phase member, delivered to their inboxes. |
| `moderate(ctx, pending)` | The chair's `moderate` turn after an expert or critic turn. Its extra text gives the speaking order, the skipped experts, the pass, the turns left, the open blocking issues, the new unassigned issues, the pending question and whether `end_phase` is allowed. If a question is waiting, the moderation's `route` is applied to it. |
| `speak(agent, ctx, step, ask=...)` | An expert or critic turn, then `moderate`. If the turn set `ask_chair`, it creates the question, tries the decision model, and lets the moderation route it. It then calls `resolve`, and the asker takes another turn, which may not ask again. Returns the last successful turn and the last moderation. |
| `resolve(ctx, q)` | Runs the target's `answer` turn (itself a `speak`, so the target may ask one nested question), then puts the answer word for word in the asker's inbox, as a message from the chair. If nobody can answer, the asker gets a notice instead. |
| `apply_next(ctx, mod, critic_step)` | Acts on the last moderation's `next`: `continue`; `skip_agent` (the expert is skipped for the rest of the phase); `end_phase` (checked again); or `call_critic` (one critic turn plus moderation, then that moderation's `next` applies). |

`_Ctx` carries where an open-ended phase stands: the order, the skipped experts, the pass, whether the phase has ended, and the chain of agents waiting for an answer. While a question chain is open, a moderation's `next` is ignored, and the chair is told so in its extra text.

## Phases step by step

For the bentonite roster: E = 5 debate experts, S = 2 screeners, P = 5 planners, and R = `debate.max_rounds` = 3 passes.

### intake

- The `chair` runs `normalize` and produces the `brief`: product, application, target markets, scale, requirements, the input's figures as ledger numbers, questions asked, contradictions, gaps, input language.
- **Fails the run** if the chair turn fails (and so there is no brief).
- 1 turn.

### screen

1. The chair opens the phase: one note for each screener and for the critic.
2. The screeners run `checks` in the creator's order (concurrently if the pack sets `screen.parallel: true`). Each returns `screen_check {checks[]}`, at least one check per screener. A `fail` check must cite a `fact` or `inference` number; missing data is `unknown`, not a fail. Code derives each screener's result: any `fail` check fails it.
3. The critic **always** runs `critic_review`. It gives one `fail_reviews` entry per failing screener (the list stays empty if nobody failed), and it may open issues on passes for the debate.
4. Every fail the critic confirmed goes into `state.screen_fails`, with the failed checks. If the critic's turn fails, the fails count as **unconfirmed** and the debate goes ahead.

There is no moderation in the screen, and no questions. The phase takes 1 + S + 1 turns.

### debate

```
chair open
for pass in 1..R:                       pass 1 = step `openings`, later = `rounds`
    for each expert in the creator's order, minus skipped experts and experts out of turns:
        expert turn (may ask the chair) -> chair moderate
        [question: route -> answer turn -> moderate -> asker continues -> moderate]
        apply `next`: continue | call_critic (critic `review` + moderate) | skip_agent | end_phase
    stop when end_phase was accepted, the phase cap is reached, or nobody is left
```

- **`end_phase` is accepted** only when every debater who was not skipped has spoken in the phase, and no blocking issue (from any phase) has status `open`. The check runs in `check_message`, so a premature `end_phase` is sent back to the chair. It runs again in `apply_next`.
- **Turn budget.** Code checks that the phase has room for an expert turn plus its moderation before each turn. When it hasn't, it logs `debate: the phase turn cap is reached` and ends the phase.
- **Cost.** Every expert turn costs two turns (the expert's and the chair's), and a question chain about six. With E = 5 and R = 3 and no early end, that is 1 + 2·15 = 31 turns, plus critic calls and questions.

### verdict

**The label comes from code.** `RunState.computed_label()` derives it from the issue list, so the same record always gives the same verdict. Only issues `about: idea` count; record issues never do.

| The record | Label |
|---|---|
| A screen fail the critic confirmed, or a blocking issue with status `infeasible` | `not_valid` |
| A blocking issue still standing (`open`, `answered` or `data_gap`) | `valid_with_changes` |
| No blocking issue standing | `valid` |

`infeasible` means the cited facts show that no change, test or redesign can fix the issue. Setting it needs at least one `fact` number; missing data is a `data_gap`, never `infeasible`. The critic can reopen an `infeasible` issue, and nobody can set one after the critic's final review (see [turn-layer.md](turn-layer.md#checking-a-reply)).

**After a confirmed screen fail (decision D1):** the label is `not_valid` with method `screen_fail`. The chair runs `explain` with the confirmed fails in its extra text and writes only the reasons. `write_verdict` writes `verdict.json`. 1 turn.

**Otherwise:**

1. **Debaters.** These are the debate experts with at least one successful debate turn. If there are none, the run fails.
2. **`critic_final`.** The critic settles the issue statuses one last time: every `answered` issue becomes `resolved` or `open`, and an `infeasible` issue stays only if its facts really rule the idea out. Its extra text lists the issues to settle. It then gives `final_opinion {label, reasons[]}`. This is also the critic's end-of-debate review (D7). If the turn fails, it is skipped.
3. **`final_question`.** The chair may ask one question (`null` to ask none).
4. **`final_answer`.** If the chair asked, the question goes to each debater's inbox, and the debaters answer **at the same time** with `{text, leaning}`. They answer the same question independently and see no one else's answer, so the order does not matter. Their envelope has no issues: the critic's final review is over, so nobody opens or updates an issue before code sets the label. One turn is always kept for the decision; debaters beyond the room left are logged and skipped.
5. **Label.** Code sets `state.verdict_label = computed_label()`, method `chair`.
6. **`decide`.** The chair cannot change the label and may not name it. It writes:
   - `reasons[]`, each `{finding, issue_ids, number_ids}`;
   - `changes[]`, each `{type, action, issue_ids, number_ids}`, only for `valid_with_changes`;
   - `positions[]`, one per debater: `{agent, stance, statement, issue_ids, number_ids}`.

   Its extra text gives the label and the rule behind it, the issues the reasons must cite, the standing blocking issues the changes must cite, the standing minor ones they may cite, the debaters, the critic's recommendation, and every issue about the idea. Code checks that coverage (see [turn-layer.md](turn-layer.md#checking-a-reply)).
7. **Output.** `write_verdict` writes `verdict.json`.

The next phase is `plan`, unless the label is `not_valid`. The phase takes 1 + 1 + E + 1 turns.

### plan

The plan has the brief's fields: `process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `cost_per_unit`, `capex`, `payback_months` (`PLAN_FIELDS`). Each field has one owner, set in pack.yaml under `phases.plan.owners`. The planners are the plan experts that own at least one field; a plan expert that owns none is logged as an event and does not draft.

1. **Open.** The chair opens the phase for the planners and the critic.
2. **`drafts`.** Each planner, in the creator's order, fills the fields it owns. A figure the data does not give (capacity, pack size) may be a labelled `assumption` with why and the numbers it rests on, or an `inference` worked out from other numbers. **Money figures are estimated, not left missing** (`MONEY_ESTIMATES` in [phases.py](../src/tai/orchestrator/phases.py), a user decision of 13.12): price, cost, CAPEX and payback are labelled assumptions resting on cited numbers where the data has them, else on general industry knowledge (`source`: "general industry knowledge, not in the data", `explanation`: the reference used), and payback is an inference from them. The same text is in the plan phase's purpose (so the chair and the critic read it), the `drafts` and `revise` tasks and the critic's reviews: an estimate is challenged for a weak basis or an implausible size, never for being an assumption, and it never settles an issue. A test result is never an assumption, and any other figure with no basis is `missing`. The brief's plan table shows a general-knowledge estimate as "assumption (general knowledge)". Claims come as `{claim, condition}` and `{claim, why}`; competitor prices as fact ids, or an empty list with a `gap`. Its `section` schema holds exactly those fields (`section_model`), and its extra text names them. A moderation turn follows. Questions work as in the debate. `skip_agent` and `end_phase` (stop drafting) apply only once a planner has drafted: neither can drop a planner that has not. The critic cannot be called here, because its review comes next. Code stops drafting early enough that the closing turns still fit.
3. **`critic_review`.** The critic reviews all drafts, followed by a moderation turn that can assign issues. The critic's review, `revise` and `critic_rereview` are told that `competitor_prices` lists other products' prices, that the own price is `price_per_unit`, a producer (ex-works) price rather than a shelf price (user decision, 13.12), and that a null `gap` says nothing about the own price (in a 13.12 run the critic misread it and the planner dropped four real prices).
4. **`revise`.** Up to `max_revisions` (default 1) times, the targets are the planners that have a section **and an `open` issue against them that was raised in the plan phase**. Debate issues do not trigger a revision, because the plan cannot fix them. Each target revises, with moderation.
5. **`critic_rereview`.** If any section was revised, the critic re-reviews the revised sections.
6. **`assemble`.** The chair writes the plan summary: `plan {summary, number_ids}`. Code assembles the fields.
7. **Output.** `write_plan` writes `plan.json`.

**Issues from before the plan are settled.** The verdict rests on their statuses, so in the plan a status change to one of them is kept as a note (see [turn-layer.md](turn-layer.md#checking-a-reply)), the chair cannot mark one a data gap, and nobody sets `infeasible`. Only issues opened in the plan change.

If a planner that owns fields produces no section (its draft failed, or drafting had to stop for the closing turns), the run fails: `RunFailed`, no `plan.json`. If the phase cap stops the plan before `assemble`, `plan.json` is written without a summary and the run ends as `done`. A failed `assemble` turn is a chair failure, so it fails the run.

**The label is checked at the end.** After the last phase, `check_label` recomputes the label from the issue list. If it differs from the published one (only possible when the plan leaves a blocking issue about the idea standing under a `valid` verdict), the run fails and the reason names the issues.

## Caps

These are checked in `RunState.check_caps` before every turn. A failed turn still counts.

| Cap | Default | Hard ceiling | pack.yaml key |
|-----|---------|--------------|---------------|
| turns per agent per phase (**the chair is exempt**) | 15 | 30 | `phases.max_turns_per_agent` |
| question depth (1 = no nested question) | 2 | 3 | `phases.max_request_depth` |
| intake turns | 2 | 10 | `phases.intake.max_turns` |
| screen turns | 8 | 20 | `phases.screen.max_turns` |
| screen checks run concurrently | false | — | `phases.screen.parallel` |
| debate passes / turns | 3 / 150 | 5 / 250 | `phases.debate.max_rounds`, `.max_turns` |
| verdict turns | 12 | 20 | `phases.verdict.max_turns` |
| plan revisions / turns | 1 / 100 | 2 / 200 | `phases.plan.max_revisions`, `.max_turns` |

Phase caps count every turn, the chair's included. The chair moderates after every other turn, so a per-agent cap on the chair would end a phase before the experts' caps did. The phase cap bounds the chair instead (D8).

## Failure semantics

| Situation | Effect |
|-----------|--------|
| An expert or critic turn fails after 3 attempts, or hits a cap | Event logged, turn skipped |
| A model call gets no reply within 180 s | That attempt fails and the turn tries again (see [turn-layer.md](turn-layer.md#the-request-deadline)) |
| **A chair turn fails after 3 attempts** | `RunFailed`; status `failed`; the reason in `state.error`; `state.json` written |
| `InferenceAuthError` (401/403) | Not caught; the run ends as `failed` |
| The debate has no successful expert turn | `RunFailed` |
| The phase cap stops the debate | Event logged; the verdict phase follows |
| The phase cap stops the plan before `assemble` | Event logged; `plan.json` without a summary; run `done` |
| A planner delivers no section | `RunFailed`; no `plan.json` |
| A planner's section leaves a field empty | The field is written as `missing` and listed in `fields_not_delivered` |
| The plan leaves a blocking issue standing under a `valid` verdict | `RunFailed` (`check_label`): the published label no longer follows from the issue list |
| The screen critic's turn fails | Event logged; the fails count as unconfirmed and the debate goes ahead |
| A question cannot be answered (no target, target out of turns, its turn failed) | The question is `unanswered` with a note, an event is logged, and the asker gets a notice |
| The decision model fails, refuses or is unsure | The chair routes; the reason is in `question.decider_note` |
| Any other exception | Run `failed` with `"<Type>: <message>"` |

## Outputs

[run/outputs.py](../src/tai/run/outputs.py) builds the brief's four files from the state. The agents write only short texts that pass the wording checks; code sets the label, picks and orders everything, and writes the frames around those texts. So the same record always gives the same files.

- **`verdict.json`**:
  - the brief's fields: `input_id`, `verdict` (`valid`, `valid_with_changes` or `not_valid`), `reasons`, `blocking_issues`, `changes_needed`, `agents` (who took part: id, name, role, model), `rounds` (a number object: the debate passes that started);
  - each reason is `{effect, finding, issue_ids, numbers}`. Code sets `effect` from the cited issues: `rules_out`, `must_be_settled`, `should_be_improved` or `supports`. After a screen fail, a reason is `rules_out` only if it cites a `fact` or `inference` number that a confirmed failed check rests on; any other reason (missing data, or a fact unrelated to the fail) is `also_unknown`;
  - `blocking_issues`: the blocking issues about the idea that still stand or are infeasible. After a screen fail, they are the failed checks;
  - `changes_needed`: the chair's changes, ordered by type and then by issue;
  - more: `method` (`chair` or `screen_fail`), `positions`, `minor_issues` (minor idea issues still standing), `missing_data` (the `missing` numbers the reasons and changes cite), `screen_fails`, `critic_final_opinion`, `final_question`, `run_id`, `idea_source`, `pack_id`.

  Issues `about: record` never appear in it.
- **`plan.json`** (none for `not_valid`): `input_id`, `verdict`, `summary`, `process_steps[{step, what_happens, machine_type, numbers}]`, `equipment[{name, data_id, capacity}]`, `capacity_target` (a number object plus `why`), `packaging {form, pack_size, allowed_claims[{claim, condition, numbers}], claims_to_avoid[{claim, why, numbers}]}`, `finance {cost_per_unit, price_per_unit, competitor_prices[], competitor_prices_gap, capex, payback_months}` (`competitor_prices_gap`: which comparable price the data lacks, in the planner's words, or null), `quality_checks`, `fields_not_delivered`, `owners`, `open_issues` (plan issues about the idea still standing), `run_id`, `idea_source`, `pack_id`. A field nobody delivered is a `missing` number object, or an empty list listed in `fields_not_delivered`.
- **`agent_log.jsonl`**: one line per message, `{time, turn, phase, step, agent, to, message, cites}`, rendered from the turns in turn order:
  - an expert's turn goes to the chair, or to the asker for an answer;
  - each issue the critic opens is its own line, to the agent it is against;
  - each chair note is its own line, to its recipient, and the chair's actions (assignments, data gaps, routes, `next`) are one line to all;
  - a failed turn is one line saying so.

  `cites` lists every number the message cites, as `id label = value (kind; source)`, and every issue id.
- **`brief.md`**: one page of at most 500 words (`BRIEF_MAX_WORDS`), rendered by code from the two JSON files (and plan.json only if this run wrote it). It always has the verdict and its rule, at least one reason, the plan at a glance (the six figures with their kinds, "assumption (general knowledge)" for an estimate with no basis in the data; the process, the pack, competitor prices or their gap, and the titles of the blocking issues the plan phase left open, at most `PLAN_BLOCKERS_SHOWN` = 2 with a count of the rest), the team's leanings as a tally and the run's rounds, turns, issues and cost. Then whole entries of four sections are added round-robin in priority order while the page stays within the limit: why (each reason with its known figures; missing ones are left to the last section), changes needed (typed), blocking issues and what we don't know (labels only). A section with entries left out ends with "…and N more in verdict.json". No text is shortened, issue ids are stripped from titles, and the full positions and records stay in verdict.json. The limit counts words; it does not check a print layout. On the five 13.12 runs the debated briefs go from 1078–1328 to 495–497 words.

**Numbers.** Before a JSON file is written, `expand_numbers` replaces every `number_ids: [...]` with `numbers: [...]` and every `number_id` with `number`. The objects are `{id, label, value, unit, kind, source}` plus, by kind, `how` (inference), `why` (assumption) or `what_would_resolve_it` (missing). In plan.json, a reference `{number}` becomes the number object itself. An id that is not in the ledger raises `BareNumberError`. `check_no_bare_numbers` then walks the document and refuses any int or float, except `value` inside a number object: an object with `value`, `unit`, `kind` and `source` and no keys beyond the ones above. Numbers about the run itself, such as `rounds`, are such objects too, with kind `fact`.

**Where the files go.** `run_dir` holds the four files. `trace_dir` holds `state.json` (written once, at the end of the run or when it fails: write to `.tmp`, then `os.replace`) and `roster.json` (written by the CLI or `POST /runs` before the run starts). In a dev run both are `outputs/dev/<run_id>/`. A deliverable run (`scripts/run_idea.py --deliver`) writes `outputs/<input_id>/`, for example `outputs/P01/`, and puts the trace in `outputs/<input_id>/trace/`, which `.gitignore` excludes because `state.json` quotes the data. It first deletes the four files of any earlier run there.

**Input id.** `derive_input_id(idea_source)`: `P01` for a profile file, `IDEA-B` for sample B, `IDEA-<file name>` for an idea file, `IDEA` for typed text. `--input-id` (CLI) and `input_id` (`POST /runs`) override it.

## Server specifics

- `POST /runs` returns `202` with a `run_id` (`YYYYmmdd-HHMMSS-<slug of idea_source>`). It returns `409` if that directory already exists. The router comes from `TAI_ROUTER_MODEL` (see [speaking-model.md](speaking-model.md#the-decision-model)).
- A run in flight is registered in `app.state.live_runs`, and its background task in `app.state.runs`. When `state.json` exists, the run leaves the registry. There is no cancel endpoint and no limit on concurrent runs.
- `GET /runs/{id}` validates the id against a regex (no path traversal). It reads the live `RunState` from the registry, or `state.json` for a finished run, and inlines the files listed in `state.outputs`: JSON files parsed, `agent_log.jsonl` as a list of lines, `brief.md` as text. `POST /runs` takes an optional `input_id`. It is an `async` handler, so it runs on the event loop and never reads a state in the middle of an update.
