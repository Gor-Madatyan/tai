# Run lifecycle: the orchestrator

Code: [run/orchestrator.py](../src/tai/run/orchestrator.py) (`run_idea` and the `_Run` phase runners), with the static phase table in [orchestrator/phases.py](../src/tai/orchestrator/phases.py) and the question router in [run/router.py](../src/tai/run/router.py). The design and the reasons behind it are in [speaking-model.md](speaking-model.md).

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

`run_idea(provider, pack, state, run_dir, router=None)` loops: it runs the phase's runner and asks `next_phase(phase, screen_failed=..., verdict=...)` for the next phase. When the loop ends, `status` is set to `done` and `state.json` is written. That file is written **only once**: at the end, or when the run fails. A `RunFailed` exception propagates after the state is saved. Any other exception is wrapped: the state becomes `failed` with `"<Type>: <message>"`, is saved, and a `RunFailed` is raised. There is no resume.

**One turn at a time.** No two turns run concurrently, with two exceptions where the turns are independent: the screen checks (`screen.parallel`, on by default) and the debaters' answers to the chair's final question.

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
2. The screeners run `checks` concurrently (`screen.parallel`, the default), or in the creator's order when the pack sets `screen.parallel: false`. Each returns `screen_check {result: pass|fail, checks[]}`. Missing data is `unknown`, not a fail.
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

**After a confirmed screen fail (decision D1):** code sets `not_valid` with method `screen_fail`. The chair runs `explain` with the confirmed fails in its extra text, and `write_verdict` writes `verdict.json` from the explanation. 1 turn.

**Otherwise:**

1. **Debaters.** These are the debate experts with at least one successful debate turn. If there are none, the run fails.
2. **`critic_final`.** The critic updates the issue statuses one last time and gives `final_opinion {label, reasons[]}`. This is also the critic's end-of-debate review (D7). If the turn fails, it is skipped.
3. **`final_question`.** The chair may ask one question (`null` to ask none).
4. **`final_answer`.** If the chair asked, the question goes to each debater's inbox, and the debaters answer **at the same time** with `{text, leaning}`. They answer the same question independently and see no one else's answer, so the order does not matter. One turn is always kept for the decision; debaters beyond the room left are logged and skipped.
5. **`decide`.** The chair returns a `decision`:
   - `label`;
   - `reasons[]` and `conditions[]`, each `{text, issue_ids, number_ids}`;
   - `open_questions[]`;
   - `positions[]`, one per debater.

   Its extra text lists the debaters, the critic's recommendation and every issue with its status. Method `chair`.
6. **Output.** `write_verdict` writes `verdict.json`.

The next phase is `plan`, unless the label is `not_valid`. The phase takes 1 + 1 + E + 1 turns.

### plan

1. **Open.** The chair opens the phase for the planners and the critic.
2. **`drafts`.** Each planner drafts in the creator's order: `section {title, objective, steps[], open_points[]}`, followed by a moderation turn. Questions work as in the debate, and `skip_agent` and `end_phase` (stop drafting) apply. The critic cannot be called here, because its review comes next. Code stops drafting early enough that the closing turns still fit.
3. **`critic_review`.** The critic reviews all drafts, followed by a moderation turn that can assign issues.
4. **`revise`.** Up to `max_revisions` (default 1) times, the targets are the planners that have a section **and an `open` issue against them that was raised in the plan phase**. Debate issues do not trigger a revision, because the plan cannot fix them. Each target revises, with moderation.
5. **`critic_rereview`.** If any section was revised, the critic re-reviews the revised sections.
6. **`assemble`.** The chair assembles the plan: `plan {summary, section_order[], milestones[], open_points[]}`. `section_order` may name only planners that have a section.
7. **Output.** `write_plan` writes `plan.json`.

If no planner produced a section, or the phase cap stops the plan before `assemble`, an event is logged and no plan is written. The run still ends as `done`. A failed `assemble` turn is a chair failure, so it fails the run.

## Caps

These are checked in `RunState.check_caps` before every turn. A failed turn still counts.

| Cap | Default | Hard ceiling | pack.yaml key |
|-----|---------|--------------|---------------|
| turns per agent per phase (**the chair is exempt**) | 15 | 30 | `phases.max_turns_per_agent` |
| question depth (1 = no nested question) | 2 | 3 | `phases.max_request_depth` |
| intake turns | 2 | 10 | `phases.intake.max_turns` |
| screen turns | 8 | 20 | `phases.screen.max_turns` |
| screen checks run concurrently | true | — | `phases.screen.parallel` |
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
| The phase cap stops the plan before `assemble` | Event logged; no `plan.json`; run `done` |
| The screen critic's turn fails | Event logged; the fails count as unconfirmed and the debate goes ahead |
| A question cannot be answered (no target, target out of turns, its turn failed) | The question is `unanswered` with a note, an event is logged, and the asker gets a notice |
| The decision model fails, refuses or is unsure | The chair routes; the reason is in `question.decider_note` |
| Any other exception | Run `failed` with `"<Type>: <message>"` |

## Outputs

[run/outputs.py](../src/tai/run/outputs.py) builds the files from the state.

- **`verdict.json`** has these fields:
  - `run_id`, `idea_source`, `pack_id`, `verdict`;
  - `method` (`chair` or `screen_fail`), `screen_fails`;
  - `reasons`, `conditions`, `open_questions`, `positions`;
  - `critic_final_opinion`, `final_question`;
  - `open_blocking_issues`, and `issues` (every issue with its phase, status and last note).

  Code adds to `conditions` every issue still `open` that the chair did not cite, and to `open_questions` every `data_gap` issue it did not cite. Both are marked as added by code.
- **`plan.json`**: `run_id, idea_source, pack_id, verdict, summary, sections[{agent, title, objective, steps, open_points}], milestones, open_points, omitted_sections, open_issues` (every issue with status `open`).

Before a file is written, `expand_numbers` replaces every `number_ids: [...]` with `numbers: [{id, label, value, unit, kind, source}, ...]`. An id that is not in the ledger raises `BareNumberError`. `check_no_bare_numbers` then walks the document and refuses any int or float, except `value` inside an object whose keys are exactly those six.

The run dir also holds:

- `state.json`: written once, at the end of the run or when it fails (write to `.tmp`, then `os.replace`)
- `roster.json`: written by the CLI or `POST /runs` before the run starts

## Server specifics

- `POST /runs` returns `202` with a `run_id` (`YYYYmmdd-HHMMSS-<slug of idea_source>`). It returns `409` if that directory already exists. The router comes from `TAI_ROUTER_MODEL` (see [speaking-model.md](speaking-model.md#the-decision-model)).
- A run in flight is registered in `app.state.live_runs`, and its background task in `app.state.runs`. When `state.json` exists, the run leaves the registry. There is no cancel endpoint and no limit on concurrent runs.
- `GET /runs/{id}` validates the id against a regex (no path traversal). It reads the live `RunState` from the registry, or `state.json` for a finished run, and inlines the files listed in `state.outputs`. It is an `async` handler, so it runs on the event loop and never reads a state in the middle of an update.
