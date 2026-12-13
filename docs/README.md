# tai: documentation

tai is a small engine that runs a team of LLM agents over one product idea and writes the brief's four files: a verdict (`valid`, `valid_with_changes` or `not_valid`), a build plan unless the idea is `not_valid`, the log of every message, and a one-page brief. The engine is generic. Domain knowledge lives in a *domain pack* ([domain_packs/bentonite/](../domain_packs/bentonite/)) plus the confidential data pack (`data/`, gitignored). Code runs the process as a fixed state machine: the phases, the speaking order, the caps and the checks. Agents speak one at a time. Inside a phase the chair (an LLM) moderates, and code checks every one of its choices. Code sets the verdict label from the issue list, and the chair writes the reasons and changes around it. All LLMs fill in structured messages, which code checks and folds into the run state.

These pages describe the system **as of 13.12.2026 on `main` (the `speaking-model` work, merged, with the public-field validation): the sequential, chair-led speaking model**, after its first smoke runs and the fixes they led to (see [handoff.md](handoff.md#first-smoke-runs-1312)), with the brief's output format and the verdict set by code (see [handoff.md](handoff.md#output-format-and-the-verdict-rule-1312)), and with the first fixes from the determinism review (see [handoff.md](handoff.md#p0-fixes-from-the-determinism-review-1312)). They explain how the code works and why. [current-state.md](current-state.md) still measures the **old** model (runs in `outputs/dev/`) as the baseline. The API reference stays in the root [README](../README.md). Status and to-do items stay in [handoff.md](handoff.md). The [retry-free harness plan](harness-determinism.md) evaluates this working tree. Its P0 fixes, the typed plan fields, labelled assumptions, the roster contract and the one-page brief are implemented and smoke-run (see [handoff.md](handoff.md#smoke-run-of-the-typed-plan-fields-1312)), and so are the money estimates on a general-knowledge basis (see [handoff.md](handoff.md#smoke-run-of-the-money-estimates-1312)); the retry removal itself is not.

## Reading order

| # | Page | What you get from it |
|---|------|----------------------|
| 1 | [architecture.md](architecture.md) | Packages, what depends on what, the main objects, and the end-to-end data flow from pushing a pack to writing `verdict.json` |
| 2 | [speaking-model.md](speaking-model.md) | The design of a run: who knows what, message pools, the chair's opening and moderation, questions and routing, issues, the verdict rule, caps, caching, and every default that was chosen |
| 3 | [bootstrap.md](bootstrap.md) | How the agent team is designed: pack, `team:` hints, model catalog, the creator call (with the speaking order) and its validation |
| 4 | [run-lifecycle.md](run-lifecycle.md) | What the orchestrator does in each phase, turn by turn: moderation, questions, skipping, caps, failures and the outputs |
| 5 | [turn-layer.md](turn-layer.md) | One turn in detail: the pool and the turn message, the JSON schema, how a reply is checked, retried and applied, and caching |
| 6 | [current-state.md](current-state.md) | Measured behaviour of the **old** model from the 12 smoke runs: the baseline for the new model |
| 7 | [harness-determinism.md](harness-determinism.md) | Five-run audit, offline counterexamples, implementation order and acceptance tests for removing retries |
| 8 | [harness-optimization.md](harness-optimization.md) | Earlier cost and quality proposals and their status under the new model |

Then read the code in the same order the pages follow:

1. [orchestrator/phases.py](../src/tai/orchestrator/phases.py): the phase table, transitions and the caps (no LLM calls)
2. [bootstrap/](../src/tai/bootstrap/): `roster.py`, then `creator.py`, then `pack.py`
3. [run/schema.py](../src/tai/run/schema.py): steps and message models
4. [run/state.py](../src/tai/run/state.py): run state, pools and inboxes, checking and applying
5. [run/context.py](../src/tai/run/context.py): the first message and the turn message
6. [run/turn.py](../src/tai/run/turn.py): one turn
7. [run/router.py](../src/tai/run/router.py) and [run/orchestrator.py](../src/tai/run/orchestrator.py): question routing, and the sequential phase runners
8. [run/outputs.py](../src/tai/run/outputs.py): output files and the bare-number guard
9. [inference/](../src/tai/inference/) and [api/](../src/tai/api/): the thin edges

[tests/test_orchestrator.py](../tests/test_orchestrator.py) is the quickest way to see a whole run with no network: a fake provider fills every schema with minimal values, per-test scenario functions edit the reply for a given (phase, step, agent), and a fake decision model routes questions.

## Glossary

| Term | Meaning |
|------|---------|
| **pack** | A flat map of path to text: `pack.yaml`, any reference files, and `data/...` attached at push time. Identified by `pack_id` (SHA-256 of the files). |
| **roster** | The team the creator model designed for a pack: one `AgentSpec` per agent (model, token budget, reasoning effort, system prompt, phases, primary files), plus the speaking `order` of the experts in each phase. |
| **chair** | Built-in agent that runs the process and adds no facts: it writes the brief, opens every phase, moderates the debate and the plan after every turn, routes questions, writes the verdict's reasons, changes and positions (code sets the label) and the plan summary (code assembles the plan). |
| **critic** | Built-in agent that sees every turn and reviews the other agents' work; it gives a final opinion on the verdict but does not decide it. |
| **expert** | Any other agent. Experts are tagged into the `screen`, `debate` and `plan` phases, speak in the creator's order, and know only the chair. |
| **phase / step** | A phase (`intake`, `screen`, `debate`, `verdict`, `plan`) is a fixed pattern of steps (`open`, `openings`, `rounds`, `moderate`, `decide`, ...). |
| **pass** | One round over the debate's experts in order; `debate.max_rounds` caps the number of passes. |
| **turn** | One agent, one step, one structured reply. Turns are numbered `t001`, `t002`, ... across the run. No two turns run at once, except the screen checks and the answers to the chair's final question, which are independent. |
| **pool** | One agent's conversation for the whole run: system prompt, first message (all documents, rules, idea, brief), then one (turn input, applied reply) pair per turn. It only grows, so the prompt cache stays valid. |
| **inbox** | What an agent is told between two of its turns (chair notes, answers, other agents' turns for the chair and critic); delivered with its next turn. |
| **opening / moderation** | The chair's turn that starts a phase (one note per member), and its turn after every expert or critic turn (notes, issue assignments, a route for a question, and `next`: continue, call the critic, skip an expert, end the phase). |
| **question** | What an agent asks the chair (`ask_chair`, `Q1`, ...). The decision model or the chair routes it to the agent best placed to answer; the answer goes back word for word and the asker continues. |
| **decision model / router** | A model that returns probabilities over fixed options (Perplexity Decider on OpenRouter), used only to route questions. |
| **envelope / payload** | Experts and the critic reply with the same envelope (`summary`, `claims`, `numbers`, `issues_opened`, `issue_updates`, optionally `ask_chair`) plus at most one step payload (`brief`, `screen_check`, `position`, `section`, ...). The chair's envelope is the summary only; its work is the payload (`phase_opening`, `moderation`, `decision`, ...). |
| **ledger** | Every number in the run, each with `{value, unit, kind, source, explanation}`; kind is `fact` (source: the pack file and row), `inference` (explanation: how), `assumption` (why) or `missing` (what would resolve it). A local id `n3` in turn 7 becomes ledger id `t007.n3`. |
| **issue** | A problem an agent raised (`I1`, `I2`, ...), `blocking` or `minor`, `about: idea` or `about: record`, with status `open`, `answered`, `resolved`, `data_gap` or `infeasible`, and the phase it was opened in. |
| **record issue** | An issue about how the team wrote something down (a miscited, duplicated or mislabelled number), not about the idea. Always minor. Record citations can still reach the verdict through the critic’s opinion. |
| **infeasible** | The status of a blocking issue whose cited facts show that no change, test or redesign can fix it. It makes the verdict `not_valid`. Missing data is never infeasible. |
| **standing** | An issue with status `open`, `answered` or `data_gap`: not settled and not ruled infeasible. |
| **verdict rule** | `computed_label`: `not_valid` for a confirmed screen fail or an infeasible blocking issue; `valid_with_changes` while a blocking issue about the idea stands; `valid` otherwise. Code applies it; the chair cannot change it. |
| **decision** | What the chair writes after code has set the label: reasons (findings), changes (typed actions such as `lab_test` or `supplier_quote`) and every debate expert's position. Code checks that they cover the standing issues. There are no votes. |
| **wording check** | [run/lint.py](../src/tai/run/lint.py): checks selected decision and plan texts for verdict words, ids, hedging, uncited figures, Cyrillic and length. Wording-only problems on the last attempt are accepted and kept in `TurnRecord.warnings`. |
| **plan field / owner** | One of the brief's plan fields (`process_steps`, `equipment`, `capacity_target`, ..., `payback_months`) and the expert that fills it (`phases.plan.owners` in pack.yaml). Code assembles plan.json from the fields. |
| **input id** | The brief's id for an input: `P01`, `IDEA-B`, `IDEA`. A deliverable run writes `outputs/<input_id>/`. |
| **cap** | A turn limit per phase (all turns, the chair's included) or per agent per phase (the chair is exempt), from `pack.yaml` `phases:` within hard ceilings. |
| **adjusted** | A slip in a reply whose intent is clear (an expert resolving an issue it did not open, the critic aiming an issue at the chair, the chair calling the critic when it cannot be called, a blocking record issue, a fact sourced to `input` or to a file without its `data/` prefix), fixed by code instead of retried; listed in `TurnRecord.adjusted`. |
| **event** | A note in `state.events` for something skipped (a capped or failed turn, an unanswered question, a phase stopped by its cap). |
| **run dir** | Where a run writes `verdict.json`, `plan.json` (when there is a plan), `agent_log.jsonl` and `brief.md`. A dev run: `outputs/dev/<run_id>/`, with `roster.json` and `state.json` (written once, at the end) next to them. A deliverable run: `outputs/<input_id>/`, with those two in its gitignored `trace/`. |

_Appended 13.12 (session close): code is now at `db6c915`, which adds the typed-plan smoke-run fixes (`65c174b`) and the money estimates on a general-knowledge basis to the state described above; see [handoff.md](handoff.md#session-close-1312-what-is-done-what-is-left)._

_Appended 13.12 (after session close): public-field validation added and the producer-price rule written into `price_per_unit`; branch `speaking-model` merged into `main` and deleted. See [handoff.md](handoff.md#public-field-validation-decisions-and-merge-1312)._
