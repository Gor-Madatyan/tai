# Run lifecycle: the orchestrator

Code: [run/orchestrator.py](../src/tai/run/orchestrator.py) (`run_idea` and the `_Run` phase runners), with the static phase table in [orchestrator/phases.py](../src/tai/orchestrator/phases.py) and the question router in [run/router.py](../src/tai/run/router.py). The design and the reasons behind it are in [speaking-model.md](speaking-model.md).

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

`run_idea(provider, pack, state, run_dir, router=None, trace_dir=None)` loops: it runs the phase's runner and asks `next_phase(phase, screen_failed=..., verdict=...)` for the next phase. When the loop ends, `status` is set to `done`, and `agent_log.jsonl`, `brief.md` (when there is a verdict) and `state.json` are written. `state.json` goes to `trace_dir` (default: `run_dir`) and is written **only once**: at the end, or when the run fails. A `RunFailed` exception propagates after the state is saved. Any other exception is wrapped: the state becomes `failed` with `"<Type>: <message>"`, is saved, and a `RunFailed` is raised. There is no resume.

**One turn at a time.** No two turns run concurrently, with one exception: the debaters' answers to the chair's final question, which open and update no issues. The screen checks run one by one: `screen.parallel` is off (concurrent replies are checked against a state the other screener may change before they are applied), and since the guided `pack.yaml` was removed (16.12) nothing in a run's input turns it on; only code and the tests can.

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
2. The screeners run `checks` in the creator's order (concurrently only if `screen.parallel` is set, which no run input can do). Each returns `screen_check {checks[]}`, at least one check per screener. A `fail` check must cite a `fact` or `inference` number; missing data is `unknown`, not a fail. Each screener checks **its own area only**, one check per constraint (a constraint that fails on stated facts gets no second check for measuring it), and opens no issue outside it, even on a plain fail (in the first 13.12 sample C rerun the regulatory expert also failed the colour must-have, so one conflict appeared four times in the brief). Code derives each screener's result: a `fail` check fails it only when the check's `would_stop_idea` is true. A `fail` of a specification the company can meet by its own work (`would_stop_idea` false: a finer grind, a label) stays a blocking `open` issue for the debate and is not reviewed as a screen fail (bench 1512i: P02 ended `not_valid` on the profile's 90 µm against a 40 µm standard that the listed Raymond mills reach, a check its own screener had marked false).
3. The critic **always** runs `critic_review`. It gives one `fail_reviews` entry per failing screener (the list stays empty if nobody failed), and rejects a fail outside the screener's area. Each review says `fixable_by_change`: whether a change the company controls (another specification, a step with listed or buyable equipment, a label) would meet the constraint. Code confirms a fail only when `confirmed` is true and `fixable_by_change` is false, so a gap between the product's own specification and a standard that a change meets goes to the debate. The critic may also open issues on passes for the debate. It also gives `duplicates[{keep, merge, reason}]`: sets of issues opened from the checks that state one finding from two screeners (screeners do not see each other's checks, whose issues code opens after the last screener; in sample C both raw material and regulatory recorded the missing heavy-metal and microbiology data. Since 15.12 a later screener does see the numbers an earlier one recorded, see [turn-layer.md](turn-layer.md#pools-and-the-turn-message)). It keeps the issue that states the finding most fully; only issues opened from this screen's checks can be merged, each in one set, and a failed check's issue is never merged into an unknown one (all checked in `check_message`).
4. **One record per finding.** Before the critic's review, code opens one issue for every check that failed (blocking, `open`) or is unknown (`data_gap`: blocking when the screener's `would_stop_idea` says a fail would stop the idea, such as a mandatory safety limit; minor for a specification the company can meet, such as milling to a size), in speaking order: title = the constraint, detail = the evidence, `number_ids` = the check's numbers, `against_agent` = the screener (`RunState.open_check_issues`). The screeners open no issues themselves (their envelope has none), and the critic is told which issues exist so it does not open them again. Code then merges the critic's `duplicates` (`RunState.merge_duplicates`): each merged issue gets status `duplicate` and `merged_into` the kept one, its numbers move to the kept issue (which lists it in `merged_from`), and the kept issue becomes blocking if a merged one was. Nobody can update or cite a duplicate afterwards (the kept issue stands for it). Every fail the critic confirmed sets its issue (or the issue it was merged into) to `infeasible` and goes into `state.screen_fails` as `{agent, critic_reason, issue_ids}`. A rejected fail stays an open blocking issue for the debate. If the critic's turn fails, the fails count as **unconfirmed** and the debate goes ahead.

There is no moderation in the screen, and no questions. The phase takes 1 + S + 1 turns.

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
2. **`critic_final`.** The critic settles the issue statuses one last time: every `answered` issue becomes `resolved` or `open`, and an `infeasible` issue stays only if its facts really rule the idea out. Its extra text lists the issues to settle. It then gives `final_opinion {label, reasons[]}`, with at least one reason. It also gives `duplicates`: sets of standing idea issues that state one finding (experts who do not see each other's reasoning record the same missing market, figure or test as separate issues: in the 14.12 P06 run three issues said that no target market is named). Its extra text lists the issues it may merge. Code merges them (`RunState.merge_duplicates`, as in the screen) right after the turn, before the label is set, so the decision and verdict.json list each finding once. A merge into an issue the critic settled in the same reply, or of an `infeasible` issue into a standing one, is skipped. This is also the critic's end-of-debate review (D7). If the turn fails, it is skipped.
3. **`final_question`.** The chair may ask one question (`null` to ask none).
4. **`final_answer`.** If the chair asked, the question goes to each debater's inbox, and the debaters answer **at the same time** with `{text, leaning}`. They answer the same question independently and see no one else's answer, so the order does not matter. Their envelope has no issues: the critic's final review is over, so nobody opens or updates an issue before code sets the label. One turn is always kept for the decision; debaters beyond the room left are logged and skipped.
5. **Label.** Code sets `state.verdict_label = computed_label()`, method `chair`.
6. **`decide`.** The chair cannot change the label and may not name it. It writes:
   - `reasons[]`, each `{finding, issue_ids, number_ids}`;
   - `changes[]`, each `{type, action, issue_ids, number_ids}`, only for `valid_with_changes`;
   - `positions[]`, one per debater: `{agent, stance, statement, number_ids}`. A position names no issues (since 15.12): the reasons list them, and positions repeated them.

   Its extra text gives the label and the rule behind it, the issues the reasons must cite, the standing blocking issues the changes must cite, the standing minor ones they may cite, the debaters, the critic's recommendation, and every issue about the idea. Code checks that coverage (see [turn-layer.md](turn-layer.md#checking-a-reply)).
7. **Output.** `write_verdict` writes `verdict.json`.

The next phase is `plan`, unless the label is `not_valid`. The phase takes 1 + 1 + E + 1 turns.

### plan

The plan has the brief's fields: `process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `sales_volume`, `cost_per_unit`, `capex` (`PLAN_FIELDS`). There is no payback field: code works it out (see Output below). Each field has one owner: the creator's `plan_owners` in the roster (the manager's team notes can ask for particular owners), copied into the run's `phases.plan.owners`. The planners are the plan experts that own at least one field; a plan expert that owns none is logged as an event and does not draft.

1. **Open.** The chair opens the phase for the planners and the critic.
2. **`drafts`.** Each planner, in the creator's order, fills the fields it owns. A figure the data does not give (capacity, pack size) may be a labelled `assumption` with why and the numbers it rests on, or an `inference` worked out from other numbers. **Money figures are estimated, not left missing** (`MONEY_ESTIMATES` in [phases.py](../src/tai/orchestrator/phases.py), a user decision of 13.12): price, sales volume, cost and CAPEX are labelled assumptions resting on cited numbers where the data has them, else on general industry knowledge (`source`: "general industry knowledge, not in the data", `explanation`: the reference used). **The money chain fits together** ([money.py](../src/tai/run/money.py), bench 1512i): the cost is per the price's unit and in its currency, the sales volume counts the price's unit per year or month (a mass converts: `t/year` against a price per kg), CAPEX is in the price's currency, and the sales volume is demand (the prompt, market data, or a labelled assumption about buyers), never worked out from the capacity target. Code sends a misfit back to whoever sets either field (`soft:`), reading the other fields from `RunState.plan_fields`. A field set again (in `revise`) supersedes the number it held: the old one is corrected by the new one (`replaced_by`), so the outputs cite only the new one (bench 1512i: P05's plan listed its superseded payback next to the new one). The same text is in the plan phase's purpose (so the chair and the critic read it), the `drafts` and `revise` tasks and the critic's reviews: an estimate is challenged for a weak basis or an implausible size, never for being an assumption, and it never settles an issue. A test result is never an assumption, and any other figure with no basis is `missing`. The brief's plan table shows a general-knowledge estimate as "assumption (general knowledge)". Claims come as `{claim, condition}` and `{claim, why}`; competitor prices as fact ids, or an empty list with a `gap`. Its `section` schema holds exactly those fields (`section_model`), and its extra text names them. A moderation turn follows. Questions work as in the debate. `skip_agent` and `end_phase` (stop drafting) apply only once a planner has drafted: neither can drop a planner that has not. The critic cannot be called here, because its review comes next. Code stops drafting early enough that the closing turns still fit.
3. **`critic_review`.** The critic reviews all drafts, followed by a moderation turn that can assign issues. The critic's review, `revise` and `critic_rereview` are told that `competitor_prices` lists other products' prices, that the own price is `price_per_unit`, a producer (ex-works) price rather than a shelf price (user decision, 13.12), and that a null `gap` says nothing about the own price (in a 13.12 run the critic misread it and the planner dropped four real prices).
4. **`revise`.** Up to `max_revisions` (default 1) times, the targets are the planners that have a section **and an `open` issue against them that was raised in the plan phase**. Debate issues do not trigger a revision, because the plan cannot fix them. Each target revises, with moderation.
5. **`critic_rereview`.** If any section was revised, the critic re-reviews the revised sections.

Both critic reviews get the idea issues still standing from before the plan, by title, with the rule that a section resting on one of them gets no new issue for it, and may give `duplicates`: an issue opened in the plan that states the same finding as another standing issue is merged into it (only plan issues can be merged; an issue from before the plan keeps its severity, since the verdict rests on it). Bench 1512i: P08's plan review opened "Perlite grinding step asserted without a grinding-sequence trial" next to the debate's "Grinding sequence for expanded perlite undefined", titles too different for the lexical repeat check.
6. **`assemble`.** The chair writes the plan summary: `plan {summary, number_ids}`. Code assembles the fields.
7. **Output.** `write_plan` writes `plan.json`.

**Issues from before the plan are settled.** The verdict rests on their statuses, so in the plan a status change to one of them is kept as a note (see [turn-layer.md](turn-layer.md#checking-a-reply)), the chair cannot mark one a data gap, and nobody sets `infeasible`. Only issues opened in the plan change.

If a planner that owns fields produces no section (its draft failed, or drafting had to stop for the closing turns), the run fails: `RunFailed`, no `plan.json`. If the phase cap stops the plan before `assemble`, `plan.json` is written without a summary and the run ends as `done`. A failed `assemble` turn is a chair failure, so it fails the run.

**The label is checked at the end.** After the last phase, `check_label` recomputes the label from the issue list. If it differs from the published one (only possible when the plan leaves a blocking issue about the idea standing under a `valid` verdict), the run fails and the reason names the issues.

## Caps

These are checked in `RunState.check_caps` before every turn. A failed turn still counts. The caps are the code defaults of `PhaseSettings`; nothing in a run's input changes them (the guided `pack.yaml` that could was removed on 16.12). The hard ceilings bound the model's validation.

| Cap | Default | Hard ceiling | `PhaseSettings` field |
|-----|---------|--------------|---------------|
| turns per agent per phase (**the chair is exempt**) | 15 | 30 | `max_turns_per_agent` |
| question depth (1 = no nested question) | 2 | 3 | `max_request_depth` |
| intake turns | 2 | 10 | `intake.max_turns` |
| screen turns | 8 | 20 | `screen.max_turns` |
| screen checks run concurrently | false | — | `screen.parallel` |
| debate passes / turns | 3 / 150 | 5 / 250 | `debate.max_rounds`, `.max_turns` |
| verdict turns | 12 | 20 | `verdict.max_turns` |
| plan revisions / turns | 1 / 100 | 2 / 200 | `plan.max_revisions`, `.max_turns` |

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
  - **numbers, once:** the top-level `numbers` list holds every number the file cites, each once, as a full object `{id, label, value, unit, kind, source}` plus `how`, `why` or `what_would_resolve_it` by kind, in order of first citation. Everything else cites numbers by id in `number_ids` (since 15.12; before, every citation repeated the whole object: the bench 15.12 sample B verdict had 133 number objects for 37 numbers, 1706 lines). A figure recorded under several ids (the same `figure_key`: kind, value, unit, documents and row ids) is cited everywhere by its earliest id, and a corrected number by its correction (`replaces`). After the cited numbers come the numbers their sources and explanations name (the parts a CAPEX is summed from, an exchange rate), and those these name in turn (`named_numbers` in [outputs.py](../src/tai/run/outputs.py)), so every id the file names can be looked up in it (bench 1512g: verdict.json named the CAPEX's seven parts without holding them); a corrected id in a source or an explanation is written as its correction. Id lists are printed on one line;
  - each reason is `{effect, finding, issue_ids, number_ids}`. Code sets `effect` from the cited issues: `rules_out`, `must_be_settled`, `should_be_improved` or `supports`. After a screen fail, a reason is `rules_out` if it cites an `infeasible` issue (a confirmed fail; such a reason must cite a `fact` or `inference` number), else `also_unknown`. An issue is cited by one reason only;
  - `blocking_issues`: the blocking issues about the idea that still stand or are infeasible. Each entry also has `against_agent` (the expert whose work it concerns; it was called `area` until 15.12, which read as the topic: "Activation recipe" listed under `unit_economics`), `merged_from` (`[{id, against_agent}]`, the same finding from other screeners merged into it; usually empty) and `number_ids`, the numbers it carries (those it was opened with, those of its screen check, of its `data_gap` and `infeasible` updates and of the issues merged into it, a repeated figure once). `minor_issues` entries have the same fields; duplicates appear in neither list. After a screen fail a confirmed check is its issue, listed once as `infeasible`;
  - `changes_needed`: the chair's changes (`{type, action, issue_ids, number_ids}`), ordered by type (`new_capability` first) and then by issue;
  - `positions` name no issues (since 15.12) and cite only the numbers the reasons do not cite or carry in their issues; `critic_final_opinion` cites, besides its issues, only the numbers those issues do not carry already (`_beyond_issues`): the reasons, the changes, the positions and the critic's opinion group the same issues for four questions (why, what to do, who leans where, does the critic agree), and in bench 1512c they listed the same numbers four times. The reasons and changes keep all theirs: brief.md quotes them. The critic's opinion keeps its issues: it is given before the chair decides, as an independent check;
  - `plan_blocking_issues`: the blocking idea issues the plan raised and left standing, in the same form. They do not change the label (the issues before the plan settle it), but a reader of verdict.json sees them: in bench 15.12 the plan put CAPEX at 110 000 USD against a 60 000 USD budget, and verdict.json said only that the fit was unproven. The orchestrator writes verdict.json again after the plan to fill it (`_Run.rewrite_verdict`); before the plan, and with no plan, it is empty. Plan issues are not in `blocking_issues` or `minor_issues`;
  - more: `method` (`chair` or `screen_fail`), `positions`, `minor_issues` (minor idea issues still standing), `missing_data` (`{number_ids}`: the `missing` numbers the reasons and changes cite). A figure that two experts recorded under their own ids (same kind, value, unit, documents and row ids; since 15.12 the ledger keeps most such repeats under the first id when they are recorded, see [turn-layer.md](turn-layer.md#applying-a-reply), and this catches the rest, such as two readings of a markdown table), or a figure the manager gives in the prompt and again in an attached file (same value, unit and label), or an inference or assumption with the same value and unit worked out from the same documents and numbers (two "1000 kg/h packing rate needed", both from the line's 1 t/h, bench 1512c), is cited once, under the earliest id (`distinct_numbers` and `cite_numbers` in [outputs.py](../src/tai/run/outputs.py)); missing values cannot be compared by code, so the chair is told to cite each gap once, and a new missing number whose label is close to one in the ledger is sent back (see [turn-layer.md](turn-layer.md#checking-a-reply)), `screen_fails` (`{agent, critic_reason, issue_ids}`: the confirmed fails, pointing to their issues), `critic_final_opinion`, `final_question`, `run_id`, `idea_source`, `pack_id`.

  Issues `about: record` never appear in it.
- **`plan.json`** (none for `not_valid`): `input_id`, `verdict`, `summary`, `process_steps[{step, what_happens, machine_type, numbers}]`, `equipment[{name, data_id, capacity}]`, `capacity_target` (a number object plus `why`; an output per day, week, month or year, and a `fact` only when the prompt gives it), `packaging {form, pack_size, allowed_claims[{claim, condition, numbers}], claims_to_avoid[{claim, why, numbers}]}`, `finance {cost_per_unit, price_per_unit, sales_volume, competitor_prices[], competitor_prices_gap, capex, payback_months}` (`payback_months` is worked out by code, `plan_payback`: an `inference` whose `source` names the four inputs and whose `how` shows the sum, before tax and financing, or `missing` saying which input lacks, that the units do not fit, or that the price is not above the cost) (`competitor_prices_gap`: which comparable price the data lacks, in the planner's words, or null), `quality_checks`, `fields_not_delivered`, `owners`, `open_issues` (plan issues about the idea still standing), `run_id`, `idea_source`, `pack_id`, and `named_numbers` when needed: the numbers that the plan's numbers name in their sources and explanations without the plan holding them anywhere, as full objects (bench 1512g: plan.json named 20 such ids, 1512e 5). A field nobody delivered is a `missing` number object, or an empty list listed in `fields_not_delivered`. In plan.json a number mostly stands in one field, so it is written in place, as a full object.
- **`agent_log.jsonl`**: one line per message, `{time, turn, phase, step, agent, to, message, cites}`, rendered from the turns in turn order:
  - an expert's turn goes to the chair, or to the asker for an answer;
  - each issue the critic opens is its own line, to the agent it is against;
  - each chair note is its own line, to its recipient, and the chair's actions (assignments, data gaps, routes, `next`) are one line to all;
  - a failed turn is one line saying so.

  `cites` lists every number the message cites, as `id label = value (kind; source)`, and every issue id.
- **`brief.md`**: one page of at most 500 words (`BRIEF_MAX_WORDS`), rendered by code from the two JSON files (and plan.json only if this run wrote it). It always has the verdict and its rule; when there are changes, a line under it on **how far the company is from making it** (`_distance`, user decision 15.12): the number of `new_capability` changes (a process, machine, plant or qualification the company lacks), the plan's machines that no document lists (`data_id` null, named up to `MACHINES_SHOWN` = 3), the other changes counted by type, and the plan's payback: "not settled" while a blocking plan issue stands, "not worked out" with the reason when code could not compute it, otherwise with its kind and the assumed inputs (price, sales volume, cost, CAPEX) it rests on. With none of these it says "no new capability named". The label itself is unchanged: it says whether the idea can work, this line says what it takes this company. Then at least one reason, the plan at a glance (the seven figures with their kinds, the sales volume among them; a count of one names its unit in the singular and large values have thousands separators, "assumption (general knowledge)" for an estimate with no basis in the data; the process, the pack, competitor prices or their gap, and the titles of the blocking issues the plan phase left open, at most `PLAN_BLOCKERS_SHOWN` = 2 with a count of the rest), the team's leanings as a tally and the run's rounds, turns, issues and cost. Then whole entries of four sections are added round-robin in priority order while the page stays within the limit: why (each reason with its known figures; missing ones are left to the last section), changes needed (typed), blocking issues and what we don't know (labels only). What we don't know lists the minor data gaps (an unknown screen check is one; a blocking gap is under Blocking issues), then the missing numbers the reasons cite that no listed issue carries. A section with entries left out ends with "…and N more in verdict.json". No text is shortened, issue ids are stripped from titles, and the full positions and records stay in verdict.json. The limit counts words; it does not check a print layout. On the five 13.12 runs the debated briefs go from 1078–1328 to 495–497 words.

**Numbers.** Before a JSON file is written, `expand_numbers` replaces every `number_ids: [...]` with `numbers: [...]` and every `number_id` with `number`. The objects are `{id, label, value, unit, kind, source}` plus, by kind, `how` (inference), `why` (assumption) or `what_would_resolve_it` (missing). In plan.json, a reference `{number}` becomes the number object itself. An id that is not in the ledger raises `BareNumberError`. `check_no_bare_numbers` then walks the document and refuses any int or float, except `value` inside a number object: an object with `value`, `unit`, `kind` and `source` and no keys beyond the ones above. Numbers about the run itself, such as `rounds`, are such objects too, with kind `fact`.

**Where the files go.** `run_dir` holds the four files. `trace_dir` holds `state.json` (written once, at the end of the run or when it fails: write to `.tmp`, then `os.replace`) and `roster.json` (the team bootstrapped for this run, written by the CLI or `POST /runs` when bootstrap ends, before intake). In a dev run both are `outputs/dev/<run_id>/`. A deliverable run (`scripts/run_idea.py --deliver`) writes `outputs/<input_id>/`, for example `outputs/P01/`, and puts the trace in `outputs/<input_id>/trace/`, which `.gitignore` excludes because `state.json` quotes the data. It first deletes the four files of any earlier run there.

**Input id.** `derive_input_id(idea_source)`: `P01` for a profile file, `IDEA-B` for sample B, `IDEA-<file name>` for an idea file, `IDEA` for typed text. `--input-id` (CLI) and `input_id` (`POST /runs`) override it. `idea_source` (`source` in `POST /runs`) is recorded in verdict.json and plan.json but never shown to the agents.

## Server specifics

- `POST /runs` takes the prompt, optional team notes and attachments (see the root [README](../README.md#runs-post-runs-and-get-runsrun_id)). It returns `422` for a bad attachment or a prompt found in an environment document, and otherwise `202` with a `run_id` (`YYYYmmdd-HHMMSS-<slug of source>`). It returns `409` if that directory already exists. The background task first bootstraps the team (`build_pack`); a failed bootstrap sets `status` `failed` with "bootstrap failed: …" and writes `state.json`, and `GET` shows `phase` `bootstrap` until `roster.json` exists. The router comes from `TAI_ROUTER_MODEL` (see [speaking-model.md](speaking-model.md#the-decision-model)).
- A run in flight is registered in `app.state.live_runs`, and its background task in `app.state.runs`. When `state.json` exists, the run leaves the registry. There is no cancel endpoint and no limit on concurrent runs.
- `GET /runs/{id}` validates the id against a regex (no path traversal). It reads the live `RunState` from the registry, or `state.json` for a finished run, and inlines the files listed in `state.outputs`: JSON files parsed, `agent_log.jsonl` as a list of lines, `brief.md` as text. `POST /runs` takes an optional `input_id`. It is an `async` handler, so it runs on the event loop and never reads a state in the middle of an update.
