# Run lifecycle: the orchestrator

Code: [run/orchestrator.py](../src/tai/run/orchestrator.py) (`run_idea` and the `_Run` phase runners), the static phase table in [orchestrator/phases.py](../src/tai/orchestrator/phases.py) and the question router in [run/router.py](../src/tai/run/router.py). The design and the reasons for it: [speaking-model.md](speaking-model.md). The files a run writes: [outputs.md](outputs.md).

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

`run_idea(provider, pack, state, run_dir, router=None, trace_dir=None)` runs each phase's runner and asks `next_phase(phase, screen_failed=..., verdict=...)` for the next one. After the last phase it rechecks the label (`check_label`, see [plan](#plan)) and sets `status` to `done`.

Whether the run ends or fails, it then writes `agent_log.jsonl`, `brief.md` (only when `verdict.json` was written) and `state.json`. `state.json` goes to `trace_dir` (default `run_dir`) and is written **only once**; `turns.jsonl` beside it gets every finished turn as the run goes. A `RunFailed` propagates after the state is saved; any other exception sets the state to `failed` with `"<Type>: <message>"`, is saved, and is raised as `RunFailed`. There is no resume.

**One turn at a time.** No two turns run concurrently, with one exception: the debaters' answers to the chair's final question, which open and update no issues. The screen checks run one by one: `screen.parallel` is off, because concurrent replies are checked against a state the other screener may change. Nothing in a run's input can turn it on; only code and the tests can.

## Building blocks

| Method | What it does |
|--------|--------------|
| `turn(agent, phase, step, **kw)` | Calls `run_turn`. An expert or critic turn that fails or hits a cap is logged as an **event** and returns `None`. A **chair** turn that fails raises `RunFailed`; one that hits the phase cap raises `_PhaseCapped`, which ends the phase. |
| `experts(phase)` | The phase's experts in the creator's speaking order (`roster.order`). Experts missing from the order go last, in roster order. |
| `open_phase(phase, order)` | The chair's `open` turn: one `PhaseOpening` note per phase member, delivered to their inboxes. |
| `moderate(ctx, pending)` | The chair's `moderate` turn after an expert or critic turn. Its extra text gives the speaking order, the skipped experts, the pass, the turns left, the open blocking issues, the new unassigned issues, the pending question and whether `end_phase` is allowed. If a question waits, the moderation's `route` is applied to it. |
| `speak(agent, ctx, step, ask=...)` | An expert or critic turn, then `moderate`. If the turn set `ask_chair`, it creates the question, tries the decision model, lets the moderation route it, calls `resolve`, and the asker takes another turn, which may not ask again. Returns the last successful turn and the last moderation. |
| `resolve(ctx, q)` | Runs the target's `answer` turn (itself a `speak`, so the target may ask one nested question), then puts the answer word for word in the asker's inbox, as a message from the chair. If nobody can answer, the asker gets a notice instead. |
| `apply_next(ctx, mod, critic_step)` | Acts on the last moderation's `next`: `continue`; `skip_agent` (skipped for the rest of the phase); `end_phase` (checked again); or `call_critic` (one critic turn plus moderation, whose `next` then applies). |

`_Ctx` carries where an open-ended phase stands: the order, the skipped experts, the pass, whether the phase has ended, and the chain of agents waiting for an answer. While a question chain is open, a moderation's `next` is ignored, and the chair is told so.

## Phases step by step

Turn counts below use E debate experts, S screeners and R = `debate.max_rounds` passes (with the bentonite team notes: E = 5, S = 2, R = 3).

### intake

- The chair runs `normalize` and writes the `brief`: product, application, target markets, scale, requirements, the input's figures as ledger numbers, questions asked, contradictions, gaps, input language.
- If the chair turn fails there is no brief, and the run fails.
- 1 turn.

### screen

1. **Open.** The chair writes one note for each screener and for the critic.
2. **Checks.** The screeners run `checks` in the creator's order. Each returns `screen_check {checks[]}`, at least one check.
   - A `fail` must cite a `fact` or `inference` number; missing data is `unknown`, not a fail.
   - Each screener checks **its own area only**, one check per constraint (a constraint that fails on stated facts gets no second check for measuring it).
   - A `fail` fails the screener only when its `would_stop_idea` is true. A fail of a specification the company can meet by its own work (a finer grind, a label) stays a blocking `open` issue for the debate and is not reviewed as a screen fail.
3. **One record per finding.** Before the critic's review, code opens one issue per check (`RunState.open_check_issues`), in speaking order:
   - a `fail` check: blocking, `open`;
   - an `unknown` check: `data_gap`, blocking when `would_stop_idea` says a fail would stop the idea (a mandatory safety limit), minor otherwise (milling to a size);
   - title = the constraint, detail = the evidence, `number_ids` = the check's numbers, `against_agent` = the screener.

   The screeners open no issues themselves (their envelope has none), and the critic is told which issues exist.
4. **Critic review.** The critic **always** runs `critic_review`:
   - `fail_reviews`: one per failing screener (empty if none). A fail outside the screener's area is rejected. Each review says `fixable_by_change`: whether a change the company controls (another specification, a step with listed or buyable equipment, a label) would meet the constraint. Code confirms a fail only when `confirmed` is true and `fixable_by_change` is false.
   - `duplicates[{keep, merge, reason}]`: issues from this screen's checks that state one finding from two screeners (they do not see each other's checks). It keeps the fullest; each issue in one set only; a failed check's issue is never merged into an unknown one (checked in `check_message`).
   - It may also open issues on passes, for the debate.
5. **Merge and confirm.** `RunState.merge_duplicates`: a merged issue gets status `duplicate` and `merged_into`; its numbers move to the kept issue (which lists it in `merged_from`), and the kept issue becomes blocking if a merged one was. Nobody can update or cite a duplicate afterwards. Every confirmed fail sets its issue (or the one it was merged into) to `infeasible` and goes into `state.screen_fails` as `{agent, critic_reason, issue_ids}`. A rejected fail stays an open blocking issue. If the critic's turn fails, the fails count as **unconfirmed** and the debate goes ahead.

No moderation and no questions in the screen. The phase takes 1 + S + 1 turns.

### debate

```
chair open
for pass in 1..R:                       pass 1 = step `openings`, later = `rounds`
    for each expert in the creator's order, minus skipped experts and experts out of turns:
        expert turn (may ask the chair) -> chair moderate
        [question: route -> answer turn -> moderate -> asker continues -> moderate]
                                        (the asker is told which issues its first reply opened)
        apply `next`: continue | call_critic (critic `review` + moderate) | skip_agent | end_phase
    stop when end_phase was accepted, the phase cap is reached, or nobody is left
```

- **`end_phase`** is accepted only when every debater who was not skipped has spoken in the phase and no blocking issue (from any phase) is `open`. `check_message` sends a premature one back to the chair; `apply_next` checks again.
- **Turn budget.** Before each expert turn, code checks that the phase has room for it plus its moderation; otherwise it logs `debate: the phase turn cap is reached` and ends the phase.
- **Cost.** Every expert turn costs two turns (the expert's and the chair's), a question chain about six. With E = 5, R = 3 and no early end: 1 + 2·15 = 31 turns, plus critic calls and questions.

### verdict

**Code sets the label** (`RunState.computed_label()`) from the issues `about: idea`; record issues never count.

| The record | Label |
|---|---|
| A screen fail the critic confirmed, or a blocking issue `infeasible` | `not_valid` |
| A blocking issue still standing (`open`, `answered` or `data_gap`) | `valid_with_changes` |
| No blocking issue standing | `valid` |

`infeasible` means the cited facts show that no change, test or redesign can fix the issue; setting it needs at least one `fact` number. Missing data is a `data_gap`, never `infeasible`. The critic can reopen an `infeasible` issue, and nobody can set one after the critic's final review (see [checks.md](checks.md)).

**After a confirmed screen fail (D1):** the label is `not_valid`, method `screen_fail`. The chair runs `explain` with the confirmed fails in its extra text and writes only the reasons; `write_verdict` writes `verdict.json`. 1 turn.

**Otherwise:**

1. **Debaters**: the debate experts with at least one successful debate turn. If there are none, the run fails.
2. **`critic_final`.** The critic settles the statuses one last time (every `answered` issue becomes `resolved` or `open`; an `infeasible` one stays only if its facts really rule the idea out), then gives `final_opinion {label, reasons[]}` with at least one reason. It also gives `duplicates`: standing idea issues that state one finding. Code merges them right after the turn, before the label is set; a merge into an issue the critic settled in the same reply, or of an `infeasible` issue into a standing one, is skipped. This is also the critic's end-of-debate review (D7). A failed turn is skipped.
3. **`final_question`.** The chair may ask one question (`null` for none).
4. **`final_answer`.** If asked, every debater answers **at the same time** with `{text, leaning}`, seeing no one else's answer. Their envelope has no issues. One turn is always kept for the decision; debaters beyond the room left are logged and skipped.
5. **Label.** `state.verdict_label = computed_label()`, method `chair`.
6. **`decide`.** The chair cannot change or name the label. It writes:
   - `reasons[]`, each `{finding, issue_ids, number_ids}`;
   - `changes[]`, each `{type, action, issue_ids, number_ids}`, only for `valid_with_changes`;
   - `positions[]`, one per debater: `{agent, stance, statement, number_ids}`, naming no issues (the reasons list them).

   Its extra text gives the label and its rule, the issues the reasons must cite, the standing blocking issues the changes must cite, the standing minor ones they may cite, the debaters, the critic's recommendation and every idea issue. Code checks the coverage (see [checks.md](checks.md)).
7. **Output.** `write_verdict` writes `verdict.json`.

The next phase is `plan`, unless the label is `not_valid`. The phase takes 1 + 1 + E + 1 turns.

### plan

The plan has the brief's fields (`PLAN_FIELDS`): `process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `sales_volume`, `cost_per_unit`, `capex`. There is no payback field: code works it out ([outputs.md](outputs.md#planjson)). Each field has one owner, from the roster's `plan_owners` (the team notes can ask for particular owners), copied into `phases.plan.owners`. A plan expert that owns no field is logged as an event and does not draft.

1. **Open.** The chair opens the phase for the planners and the critic.
2. **`drafts`.** Each planner, in order, fills the fields it owns (its `section` schema holds exactly those, `section_model`), followed by a moderation turn. Questions work as in the debate.
   - A figure the data does not give may be a labelled `assumption` (with why and the numbers it rests on) or an `inference`. A test result is never an assumption; any other figure with no basis is `missing`.
   - **Money figures are estimated, not left missing** (`MONEY_ESTIMATES` in [phases.py](../src/tai/orchestrator/phases.py)): price, sales volume, cost and CAPEX rest on cited numbers where the data has them, else on general industry knowledge (`source`: "general industry knowledge, not in the data"; `explanation`: the reference used). An estimate is challenged for a weak basis or an implausible size, never for being an assumption, and it never settles an issue. This text is in the phase purpose, the `drafts` and `revise` tasks and the critic's reviews.
   - **The money chain fits** ([money.py](../src/tai/run/money.py)): the cost is per the price's unit and in its currency; the sales volume counts the price's unit per year or month (`t/year` converts against a price per kg); CAPEX is in the price's currency; the sales volume is demand, never worked out from the capacity target. A misfit is sent back (`soft:`) to whoever sets either field, reading the others from `RunState.plan_fields`.
   - Claims come as `{claim, condition}` and `{claim, why}`; competitor prices as fact ids, or an empty list with a `gap`.
   - `skip_agent` and `end_phase` (stop drafting) apply only once a planner has drafted. The critic cannot be called here, because its review comes next. Code stops drafting early enough for the closing turns to fit under the cap.
3. **`critic_review`** of all drafts, then a moderation turn that can assign the critic's issues. The reviews, `revise` and `critic_rereview` are told that `competitor_prices` lists other products' prices, that the own price is `price_per_unit`, a producer (ex-works) price, not a shelf price, and that a null `gap` says nothing about the own price.
4. **`revise`.** Up to `max_revisions` (default 1) times, the planners with a section **and an `open` issue against them raised in the plan phase** revise, in order, with moderation. Debate issues trigger no revision: the plan cannot fix them. A field set again supersedes its old number (`replaced_by`), so the outputs cite only the new one.
5. **`critic_rereview`** of the revised sections, if any.
6. **`assemble`.** The chair writes the summary (`plan {summary, number_ids}`); code assembles the fields.
7. **Output.** `write_plan` writes `plan.json`, and verdict.json is written again with `plan_blocking_issues` (`_Run.rewrite_verdict`).

Both critic reviews get the idea issues still standing from before the plan, by title: a section resting on one of them gets no new issue for it. They may give `duplicates`: a plan issue stating the same finding as an earlier standing issue is merged into it (only plan issues can be merged; the earlier issue keeps its severity, since the verdict rests on it).

**Issues from before the plan are settled.** The verdict rests on their statuses, so in the plan a status change to one of them is kept as a note, the chair cannot mark one a data gap, and nobody sets `infeasible`. Only plan issues change.

**The label is checked at the end.** `check_label` recomputes the label. If it differs from the published one (only possible when the plan leaves a blocking idea issue standing under a `valid` verdict), the run fails and the reason names the issues.

## Caps

Checked in `RunState.check_caps` before every turn; a failed turn still counts. They are the `PhaseSettings` defaults; nothing in a run's input changes them. The ceilings bound validation.

| Cap | Default | Ceiling | `PhaseSettings` field |
|-----|---------|---------|---------------|
| turns per agent per phase (**the chair is exempt**) | 15 | 30 | `max_turns_per_agent` |
| question depth (1 = no nested question) | 2 | 3 | `max_request_depth` |
| intake turns | 2 | 10 | `intake.max_turns` |
| screen turns | 8 | 20 | `screen.max_turns` |
| screen checks run concurrently | false | — | `screen.parallel` |
| debate passes / turns | 3 / 150 | 5 / 250 | `debate.max_rounds`, `.max_turns` |
| verdict turns | 12 | 20 | `verdict.max_turns` |
| plan revisions / turns | 1 / 100 | 2 / 200 | `plan.max_revisions`, `.max_turns` |

Phase caps count every turn, the chair's included. The chair moderates after every other turn, so a per-agent cap on it would end a phase before the experts' caps did; the phase cap bounds it instead (D8).

## Failure semantics

| Situation | Effect |
|-----------|--------|
| An expert or critic turn fails after 3 attempts, or hits a cap | Event logged, turn skipped |
| A model call gets no reply within 180 s | That attempt fails and the turn tries again (see [turn-layer.md](turn-layer.md#retries)) |
| **A chair turn fails after 3 attempts** | `RunFailed`; status `failed`; reason in `state.error`; `state.json` written |
| `InferenceAuthError` (401/403) | Not caught; the run ends as `failed` |
| The debate has no successful expert turn | `RunFailed` |
| The phase cap stops the debate | Event logged; the verdict phase follows |
| The phase cap stops the plan before `assemble` | Event logged; `plan.json` without a summary; run `done` |
| A planner that owns fields delivers no section (its draft failed, or drafting stopped for the closing turns) | `RunFailed`; no `plan.json` |
| A planner's section leaves a field empty | The field is written as `missing` and listed in `fields_not_delivered` |
| A failed `assemble` turn | A chair failure: `RunFailed` |
| The plan leaves a blocking issue standing under a `valid` verdict | `RunFailed` (`check_label`) |
| The screen critic's turn fails | Event logged; the fails count as unconfirmed and the debate goes ahead |
| A question cannot be answered (no target, target out of turns, its turn failed) | The question is `unanswered` with a note, an event is logged, and the asker gets a notice |
| The decision model fails, refuses or is unsure | The chair routes; the reason is in `question.decider_note` |
| Any other exception | Run `failed` with `"<Type>: <message>"` |

A failed run still writes `agent_log.jsonl`, `state.json`, and `brief.md` if `verdict.json` exists, so files on disk do not by themselves mean the run succeeded: check `status`.
