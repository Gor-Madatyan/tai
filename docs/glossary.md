# Glossary

## Inputs and team

| Term | Meaning |
|------|---------|
| **environment** | The reference documents every run is judged against: a flat map of path → text (`.md`, `.csv`, `.txt`). Pushed with `PUT /environment`, changed with `PATCH` (add or remove documents) or unloaded with `DELETE`, with no model call. Identified by `environment_id`. It never holds the inputs to be judged. |
| **prompt** | What the manager asks the team to judge, in prose (a product profile or a short note). Agents see it under `# The prompt`, never where it came from (`idea_source`). Facts read from it cite `prompt`. |
| **team notes** | The manager's optional prose about the team. [team_notes/general.md](../team_notes/general.md) holds general notes for picking any team (no fixed experts or ids); a manager may also ask for an expert or an area to stress. The only way to shape the team. Only the creator reads them. It follows them within fixed limits and lists those it did not follow (`team_notes_not_followed`). |
| **team guidance** | [config/team_guidance.md](../config/team_guidance.md): how the creator picks the specialists. Its `## Areas every team covers` bullets are the areas every roster must cover. The roster's `coverage` names the expert for each, and code checks it. |
| **attachment** | A text file sent with the prompt: context for this idea only, such as a supplier quote. Agents see it as `attachments/<name>` and may cite it as a fact. The web interface calls it a context file. |
| **leak check** | `find_leak`: a run whose prompt is inside an environment document is refused. |
| **pack** | What one run works with: its documents (environment plus attachments), the phase settings and the roster. Not a file anyone writes. Identified by `pack_id`, the SHA-256 of the run's documents. |
| **roster** | The team the creator designed for one run: one `AgentSpec` per agent (model, token budget, reasoning effort, system prompt, phases, primary files), the speaking `order` per phase, `plan_owners`, `coverage` and `team_notes_not_followed`. Saved as `roster.json`. |
| **chair** | Built-in agent that runs the process and adds no facts. It writes the brief, opens every phase, moderates the debate and the plan, routes questions, and writes the verdict's reasons, changes and positions and the plan summary. |
| **critic** | Built-in agent that sees every turn and reviews the others' work. It gives a final opinion on the verdict but does not decide it. |
| **expert** | Any other agent. Tagged into `screen`, `debate` and `plan`, speaks in the creator's order, knows only the chair. |
| **primary files** | An expert's `sources`: its own area. Every agent still gets every document. |
| **web interface** | The static page in `web/` that the server serves at `/ui/`: with three sections: reference documents (loaded once, read by every run), new run, and runs. A client of the HTTP API only. See [web.md](web.md). |

## Process

| Term | Meaning |
|------|---------|
| **phase / step** | A phase (`intake`, `screen`, `debate`, `verdict`, `plan`) is a fixed pattern of steps (`open`, `openings`, `rounds`, `moderate`, `decide`, …). |
| **pass** | One round over the debate's experts in order. `debate.max_rounds` caps the passes. |
| **turn** | One agent, one step, one structured reply, numbered `t001`, `t002`, … across the run. No two turns run at once, except the answers to the chair's final question. |
| **pool** | One agent's conversation for the whole run: system prompt, first message (documents, rules, prompt, brief), then one (turn input, applied reply) pair per turn. It only grows, so the prompt cache stays valid. |
| **inbox** | What an agent is told between two of its turns (chair notes, answers, other agents' turns for the chair and critic), delivered with its next turn. |
| **opening / moderation** | The chair's turn that starts a phase (one note per member), and its turn after every expert or critic turn (notes, issue assignments, a route for a question, and `next`: continue, call the critic, skip an expert, end the phase). |
| **question** | What an agent asks the chair (`ask_chair`, ids `Q1`, …). It is routed to the agent best placed to answer, and the answer goes back word for word. |
| **decision model / router** | A model that returns probabilities over fixed options (Perplexity Decider on OpenRouter). Used only to route questions. |
| **cap** | A turn limit per phase (all turns, the chair's included) or per agent per phase (the chair is exempt). |
| **envelope / payload** | Experts and the critic reply with one envelope (`summary`, `claims`, `numbers`, `issues_opened`, `issue_updates`, optionally `ask_chair`) plus at most one step payload (`brief`, `screen_check`, `position`, `section`, …). The chair's envelope is the summary only. Its work is the payload. |

## Records and verdict

| Term | Meaning |
|------|---------|
| **ledger** | Every number in the run, each `{value, unit, kind, source, explanation}`. Kind is `fact` (source: a document and row, or `prompt`), `inference` (explanation: how), `assumption` (why) or `missing` (what would resolve it). A local id `n3` in turn 7 becomes `t007.n3`. Append-only: a figure recorded again keeps its first id, and a wrong number is corrected by a new one. |
| **correction** | A number with `replaces: <ledger id>`. Same unit, and a fact only by a fact. Issues and later citations move to the correction. |
| **issue** | A problem an agent raised (`I1`, …), `blocking` or `minor`, `about: idea` or `about: record`. Status: `open`, `answered`, `resolved`, `data_gap` or `infeasible`, plus `duplicate`, which only code sets when the critic merges one finding recorded twice. |
| **record issue** | An issue about how the team wrote something down (a miscited or mislabelled number). Always minor. Never affects the label. |
| **standing** | An issue with status `open`, `answered` or `data_gap`. |
| **infeasible** | A blocking issue whose cited facts show that no change, test or redesign can fix it. Missing data is never infeasible. |
| **verdict rule** | `computed_label`: `not_valid` for a confirmed screen fail or an infeasible blocking issue; `valid_with_changes` while a blocking idea issue stands; `valid` otherwise. Code applies it, and the chair cannot change it. |
| **decision** | What the chair writes after code sets the label: reasons, typed changes, and every debate expert's position. There are no votes. |
| **new capability** | A change of type `new_capability`: a process, machine, plant or qualification the company lacks. It does not change the label. The brief counts these first in its line on how far the company is from making the product. |
| **plan field / owner** | One of the plan's fields (`process_steps`, `equipment`, `capacity_target`, `quality_checks`, `packaging_format`, `claims`, `price_per_unit`, `competitor_prices`, `sales_volume`, `cost_per_unit`, `capex`) and the expert that fills it (`plan_owners`). Code works out the payback. |
| **wording problem** | A `wording:` problem from [run/lint.py](../src/tai/run/lint.py): verdict words, ids, hedging, uncited figures, Cyrillic or length in a public text. Accepted on the last attempt and kept in `TurnRecord.warnings`. |
| **soft problem** | A `soft:` problem with the shape of the record that is harmless to accept once (a data gap with no missing number, a near-duplicate issue). Retried, and accepted on the last attempt. |
| **adjusted** | A slip whose intent is clear, fixed by code instead of retried (`normalize_message`). Listed in `TurnRecord.adjusted`. |
| **event** | A note in `state.events` for something skipped: a capped or failed turn, an unanswered question, a phase stopped by its cap. |
| **input id** | The id the brief gives an input: `P01`, `IDEA-B`, `IDEA`. A deliverable run writes `outputs/<input_id>/`. |
| **run dir** | Where a run writes its four files. Dev: `outputs/dev/<run_id>/`, with `roster.json`, `state.json` and `turns.jsonl` (and `input.json` for a server run). Deliverable: `outputs/<input_id>/`, with those three in `trace/`; all of `outputs/` is gitignored. |
| **turn journal** | `turns.jsonl`: one `TurnRecord` per finished turn, appended as the run goes, so a failed turn can be read before `state.json` exists. |
| **no-text cut-off** | A reply cut off at `max_tokens` with no answer text: the model spent the whole budget reasoning. Retried with double the budget, one reasoning effort level lower (or a reasoning cap at low) and a note; the end of its reasoning is kept in `TurnRecord.cut_off_reasoning`. |
| **rejection note** | On a retry from the clean messages (after a cut-off or a broken reply), the problems of the turn's last rejected attempt, added to the turn message so the retry does not repeat them. |
| **resubmit** | `POST /runs/{run_id}/rerun`, or the web interface's Resubmit button: a new run on a failed or interrupted run's `input.json`, against the environment loaded now. |
