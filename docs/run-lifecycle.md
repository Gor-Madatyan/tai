# Run lifecycle: the orchestrator

Code: [run/orchestrator.py](../src/tai/run/orchestrator.py) (`run_idea` and the `_Run` phase runners), with the static phase table in [orchestrator/phases.py](../src/tai/orchestrator/phases.py).

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

`run_idea` saves the fresh state, then loops: it runs the phase's runner and asks `next_phase(phase, screen_failed=..., verdict=...)` for the next phase. When the loop ends, `status` is set to `done`. A `RunFailed` exception from a runner propagates as is. Any other exception is wrapped: the state becomes `failed` with `"<Type>: <message>"` and a `RunFailed` is raised.

## Building blocks

| Method | What it does |
|--------|--------------|
| `turn(agent, phase, step, **kw)` | Calls `run_turn`. On `CapReached` or `TurnFailed` it logs an **event** and returns `None`. A failed turn never aborts the run by itself. |
| `step(agents, phase, step, **kw)` | Runs the same step for several agents **concurrently** (`asyncio.gather`), then `dispatch(phase)`. Returns `{agent: TurnRecord}` for the turns that succeeded. |
| `dispatch(phase)` | While there are queued requests in this phase, runs an `answer` turn for each of them, concurrently. Answer turns cannot ask further questions (the `answer` step has no `needs`), so the loop ends after one wave in practice. A request that cannot be answered (cap, failure, an agent that cannot answer) is marked `dropped` and logged as an event. |
| `experts(phase)` | Roster members of the phase other than chair and critic, in roster order. |
| `fail(reason)` | Sets the state to `failed`, saves it, and returns `RunFailed`. |

Concurrent turns are safe because `check_message` and `apply_turn` are synchronous: there is no `await` between checking a reply and applying it. Two concurrent turns therefore never interleave inside one apply. Each turn is built from the state as it was when **that turn started**, so experts in the same step do not see each other's replies.

## Phases step by step

For the bentonite roster: E = 5 debate experts, S = 2 screeners, P = 5 planners, and R = `max_rounds` = 3.

### intake

- `chair` runs `normalize` and produces the `brief` payload: product, application, target markets, scale, requirements, figures as ledger numbers, questions asked, contradictions, gaps, input language.
- **Fails the run** if no brief comes back.
- 1 turn.

### screen

1. All screeners run `checks` concurrently. Each returns `screen_check {result: pass|fail, checks[]}`. The task text says that missing data is `unknown`, not a fail. `check_message` rejects `result: fail` when no individual check has status fail.
2. If any screener failed, the `critic` runs `critic_confirm`, with the failing screeners named in the extra text. It returns `fail_reviews[]` with `{agent, confirmed, reason}`.
3. Every fail the critic confirmed goes into `state.screen_fails`, along with the failed checks.
4. If the critic turn itself fails, the fails count as **unconfirmed** and the debate goes ahead. This is deliberate: an unreviewed fail does not kill an idea.

Result: a confirmed fail goes to `verdict` and skips the debate; otherwise the run goes to `debate`. The phase takes S turns, plus 1 when there was a fail, plus answers.

### debate

1. `openings`: all experts concurrently, each with a `position {leaning, reasoning}`. They open issues for problems.
2. `openings`: the critic, which reviews the openings and opens issues against named agents.
3. For n = 1..R, **only if any blocking issue is open**:
   - `rounds`: all experts concurrently ("respond to the open issues that concern your area, resolve with evidence, update your position")
   - `rounds`: the critic (resolve issues that were answered, open new ones)
4. `votes`: all experts concurrently, each with `vote {label, blocking_issues[], reason}`. A vote may cite only issues that are open and blocking.
5. **Fails the run** if no votes come back. The votes go into `state.votes`.

The early exit in step 3 checks for *any* open blocking issue, across the whole run. Every round also calls *every* expert, whether or not any open issue concerns it. The phase takes 2E + 1 + R(E + 1) turns, plus answers: 29 for E = 5 and R = 3.

### verdict

1. Code computes the label:
   - a confirmed screen fail gives `not_valid` (method `screen_fail`)
   - otherwise `tally_votes` decides (method `tally`)
2. The `chair` runs `explain` with the label and the votes (or the confirmed fails) in the extra text. It returns `explanation {reasons[], conditions[], open_questions[]}`. The chair cannot change the label.
3. **Fails the run** if there is no explanation.
4. `write_verdict` writes `verdict.json`.

`tally_votes` ([phases.py](../src/tai/orchestrator/phases.py#L183)):

1. If any `not_valid` vote names at least one blocking issue, the verdict is `not_valid`. This is a sourced veto: one expert is enough.
2. Otherwise the most common label wins, and a tie goes to the more cautious label (`not_valid` < `conditional` < `valid`).

The next phase is `plan`, unless the label is `not_valid`. The phase takes 1 turn.

### plan

1. `drafts`: all planners concurrently, each returning a `section {title, objective, steps[], open_points[]}`.
2. `critic_review`: the critic, with no payload and no `needs`. It opens issues against sections.
3. Up to `max_revisions` (default 1) times:
   - the targets are the planners that produced a section **and have any open issue against them**, of any severity and from any phase, debate issues included
   - the targets run `revise`, and new sections replace the old ones
   - the critic does **not** review again
4. If there are no sections at all, an event is logged and no plan is written. The run still finishes as `done`.
5. `assemble`: the chair, told which agents have sections. It returns `plan {summary, section_order[], milestones[], open_points[]}`. If the chair fails, an event is logged and no plan is written.
6. `write_plan` writes `plan.json`. The sections are the planners' latest versions, in the chair's `section_order`. Sections it left out are listed under `omitted_sections`.

The phase takes P + 1 + (up to P) + 1 turns, plus answers: up to 12 for P = 5.

**Full run:** 1 + 2 + 29 + 1 + 12 = 45 turns at most before answers, plus answer turns (4–10 in the smoke runs). The smoke runs took 47–55 turns in total. A run that ends at the screen takes 5.

## Caps

These are checked in `RunState.check_caps` before every turn, answer turns included. A failed turn still counts.

| Cap | Default | Hard ceiling | pack.yaml key |
|-----|---------|--------------|---------------|
| turns per agent per phase | 8 | 15 | `phases.max_turns_per_agent` |
| request chain depth | 2 | 3 | `phases.max_request_depth` |
| intake turns | 2 | 80 | `phases.intake.max_turns` |
| screen turns | 8 | 80 | `phases.screen.max_turns` |
| debate rounds / turns | 3 / 50 | 5 / 80 | `phases.debate.max_rounds`, `.max_turns` |
| verdict turns | 2 | 80 | `phases.verdict.max_turns` |
| plan revisions / turns | 1 / 30 | 2 / 80 | `phases.plan.max_revisions`, `.max_turns` |

Per debate expert, the turns are: opening, 3 rounds, vote = 5, plus answers. That leaves room under the per-agent cap of 8. The smoke runs never hit a cap (no cap events).

Request depth: a question from a normal turn has depth 1, and a question asked inside an answer would have depth 2. Answer turns have no `needs` field, so in practice the depth never goes above 1. The depth check in `apply_turn` is a safeguard.

## Failure semantics

| Situation | Effect |
|-----------|--------|
| A turn fails after 3 attempts, or hits a cap | Event logged, turn skipped. Concurrent peers carry on. |
| `InferenceAuthError` (401/403) | Not caught. It ends the run as `failed`. |
| Intake has no brief, the debate has no votes, or the verdict has no explanation | `RunFailed`, status `failed`, and the reason goes in `state.error` |
| No plan sections, or the chair does not assemble | Event logged, no `plan.json`, run `done` |
| Screen critic turn fails | Event logged; the fails count as unconfirmed and the debate goes ahead |
| A request cannot be answered | Request `dropped` with a note, and an event is logged |
| Any other exception | Run `failed` with `"<Type>: <message>"` |

## Outputs

[run/outputs.py](../src/tai/run/outputs.py) builds the files from the state.

- **`verdict.json`**: `run_id, idea_source, pack_id, verdict, method, screen_fails, votes, reasons, conditions, open_questions, open_blocking_issues`.
- **`plan.json`**: `run_id, idea_source, pack_id, verdict, summary, sections[{agent, title, objective, steps, open_points}], milestones, open_points, omitted_sections, open_issues` (all open issues, not only blocking ones).

Before writing, `expand_numbers` replaces every `number_ids: [...]` with `numbers: [{id, label, value, unit, kind, source}, ...]`. An id that is not in the ledger raises `BareNumberError`. `check_no_bare_numbers` then walks the document and refuses any int or float, except `value` inside an object whose keys are exactly those six. Payload schemas never put a raw number anywhere else, so in practice the guard catches schema drift.

A number referenced from several places is expanded in full at each place. That keeps each claim self-contained, at the cost of larger files.

The run dir also holds:

- `state.json`: the full transcript, saved atomically after every turn (write to `.tmp`, then `os.replace`)
- `roster.json`: written by the CLI or `POST /runs` before the run starts

## Server specifics

- `POST /runs` returns `202` with a `run_id` (`YYYYmmdd-HHMMSS-<slug of idea_source>`). It returns `409` if that directory already exists, which can happen when two runs with the same source start within one second.
- The background task is kept in `app.state.runs` so it is not garbage-collected. There is no cancel endpoint and no limit on concurrent runs.
- `GET /runs/{id}` validates the id against a regex (no path traversal), then reads `state.json` and inlines the files listed in `state.outputs`.
