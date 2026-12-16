# Outputs

[run/outputs.py](../src/tai/run/outputs.py) builds the brief's four files from the run state. The agents write only short texts that pass the wording checks ([checks.md](checks.md)); code sets the label, picks and orders everything, and writes the frames around those texts. So the same record always gives the same files. When each file is written: [run-lifecycle.md](run-lifecycle.md).

| File | Written | Content |
|------|---------|---------|
| `verdict.json` | at the end of the verdict phase, again after the plan | the label, reasons, issues, changes, positions, every cited number |
| `plan.json` | at the end of the plan (none for `not_valid`) | the plan fields, the payback worked out by code |
| `agent_log.jsonl` | when the run ends or fails | one line per message |
| `brief.md` | when the run ends or fails, if `verdict.json` exists | one page for a manager |

## verdict.json

**The brief's fields:** `input_id`, `verdict` (`valid`, `valid_with_changes` or `not_valid`), `reasons`, `blocking_issues`, `changes_needed`, `agents` (who took part: id, name, role, model), `rounds` (a number object: the debate passes that started).

**More:** `method` (`chair` or `screen_fail`), `positions`, `minor_issues`, `plan_blocking_issues`, `missing_data`, `screen_fails`, `critic_final_opinion`, `final_question`, `run_id`, `idea_source`, `pack_id`, and `numbers`. Issues `about: record` never appear in it.

### Numbers, once

- The top-level `numbers` list holds every number the file cites, each once, as a full object (see [Number objects](#number-objects)), in order of first citation. Everything else cites numbers by id in `number_ids`. Id lists are printed on one line.
- A figure recorded under several ids is cited everywhere by its earliest id (`distinct_numbers`, `cite_numbers`): the same `figure_key` (kind, value, unit, documents and row ids, such as two readings of a markdown table), a manager's figure given in the prompt and again in an attachment (same value, unit and label), or an inference or assumption with the same value and unit from the same documents and numbers. Most repeats are already kept under the first id when recorded (see [turn-layer.md](turn-layer.md#applying-a-reply)); this catches the rest.
- A corrected number is cited as its correction (`replaces` / `replaced_by`).
- After the cited numbers come the numbers their sources and explanations name (the parts a CAPEX is summed from, an exchange rate), and those these name in turn (`named_numbers`), so every id the file names can be looked up in it. A corrected id in a source or explanation is written as its correction.
- Missing values cannot be compared by code, so the chair is told to cite each gap once, and a new missing number whose label is close to one in the ledger is sent back ([checks.md](checks.md)).

### Reasons and changes

- Each reason is `{effect, finding, issue_ids, number_ids}`. An issue is cited by one reason only. Code sets `effect` from the cited issues:

  | Cited issues | `effect` |
  |---|---|
  | a blocking `infeasible` idea issue | `rules_out` |
  | a standing blocking idea issue | `must_be_settled` |
  | a standing minor idea issue | `should_be_improved` |
  | none of these | `supports` |

  After a screen fail, a reason is `rules_out` if it cites an `infeasible` issue (a confirmed fail; it must cite a `fact` or `inference` number), else `also_unknown`.
- `changes_needed`: the chair's changes `{type, action, issue_ids, number_ids}`, ordered by type (`new_capability` first), then by issue.

### Issues

- `blocking_issues`: the blocking idea issues that still stand or are infeasible (not those raised in the plan). After a screen fail a confirmed check is its issue, listed once as `infeasible`.
- `minor_issues`: the standing minor idea issues not raised in the plan.
- Each entry has `against_agent` (the expert whose work it concerns), `merged_from` (`[{id, against_agent}]`: the same finding merged into it; usually empty) and `number_ids`: the numbers it carries (those it was opened with, its screen check's, its `data_gap` and `infeasible` updates' and those of the issues merged into it; a repeated figure once). Duplicates appear in neither list.
- `plan_blocking_issues`: the blocking idea issues the plan raised and left standing, in the same form. They do not change the label (the issues before the plan settle it), but a reader sees them, for example a CAPEX over the manager's budget. The orchestrator writes verdict.json again after the plan to fill it (`_Run.rewrite_verdict`); before the plan, and with no plan, it is empty.

### Positions, opinion and the rest

The reasons, changes, positions and critic's opinion group the same issues for four questions (why, what to do, who leans where, does the critic agree), so only the reasons and changes keep all their numbers (brief.md quotes them):

- `positions` `{agent, stance, statement, number_ids}` name no issues and cite only numbers the reasons neither cite nor carry in their issues.
- `critic_final_opinion` keeps its issues (it is given before the chair decides, as an independent check) and cites only the numbers those issues do not already carry (`_beyond_issues`).
- `missing_data`: `{number_ids}`, the `missing` numbers the reasons and changes cite (other gaps sit inside the issues).
- `screen_fails`: `{agent, critic_reason, issue_ids}`, the confirmed fails, pointing to their issues.

## plan.json

None for `not_valid`. A number mostly stands in one field, so it is written in place, as a full object.

| Field | Content |
|---|---|
| `input_id`, `verdict`, `summary` | the chair's summary `{text, numbers}`, or null if the phase cap stopped the plan before `assemble` |
| `process_steps` | `[{step, what_happens, machine_type, numbers}]` |
| `equipment` | `[{name, data_id, capacity}]` |
| `capacity_target` | a number plus `why`: an output per day, week, month or year, a `fact` only when the prompt or an attachment gives it |
| `packaging` | `{form, pack_size, allowed_claims[{claim, condition, numbers}], claims_to_avoid[{claim, why, numbers}]}` |
| `finance` | `cost_per_unit`, `price_per_unit`, `sales_volume`, `competitor_prices[]`, `competitor_prices_gap` (which comparable price the data lacks, in the planner's words, or null), `capex`, `payback_months` |
| `quality_checks` | the checks |
| `fields_not_delivered`, `owners` | the empty fields; the owner of each field |
| `open_issues` | plan issues about the idea still standing |
| `run_id`, `idea_source`, `pack_id` | the run |
| `named_numbers` | when needed: the numbers the plan's numbers name in their sources and explanations but that stand nowhere else in it, as full objects |

A field nobody delivered is a `missing` number object, or an empty list, and is listed in `fields_not_delivered`.

**The payback** (`plan_payback`, with [money.py](../src/tai/run/money.py)) is worked out by code as CAPEX / ((price − cost) × sales volume) × 12: an `inference` whose `source` names the four inputs and whose `how` shows the sum, before tax and financing. It is `missing`, saying why, when an input lacks, the units do not fit, or the price is not above the cost.

## agent_log.jsonl

One line per message, `{time, turn, phase, step, agent, to, message, cites}`, rendered from the turns in turn order:

- an expert's turn goes to the chair, or to the asker for an answer;
- each issue the critic opens is its own line, to the agent it is against;
- each chair note is its own line, to its recipient; the chair's actions (assignments, data gaps, routes, `next`) are one line to all;
- a failed turn is one line saying so.

`cites` lists every number the message cites, as `id label = value (kind; source)`, and every issue id.

## brief.md

One page of at most 500 words (`BRIEF_MAX_WORDS`), rendered by code from the two JSON files (plan.json only if this run wrote it). The limit counts words; it does not check a print layout. No text is shortened, and issue ids are stripped from titles.

1. **Heading**: `# <input_id>: <product>`, from the brief's title (`product_name` drops an input id or file name wherever it stands).
2. **Verdict and its rule.**
3. **How far the company is from making it** (`_distance`, when there are changes). The label says whether the idea can work; this line says what it takes this company:
   - the number of `new_capability` changes (a process, machine, plant or qualification the company lacks);
   - the plan's machines no document lists (`data_id` null), named up to `MACHINES_SHOWN` = 3;
   - the other changes counted by type;
   - the plan's payback: "not settled" while a blocking plan issue stands, "not worked out" with the reason when code could not compute it, otherwise its kind and the assumed inputs (price, sales volume, cost, CAPEX) it rests on;
   - with none of these: "no new capability named".
4. **At least one reason.**
5. **The plan at a glance**: the seven figures with their kinds (the sales volume among them; "assumption (general knowledge)" for an estimate with no basis in the data; a count of one names its unit in the singular; large values get thousands separators), the process, the pack, competitor prices or their gap, and the blocking issues the plan left open (at most `PLAN_BLOCKERS_SHOWN` = 2, with a count of the rest).
6. **The team's leanings** as a tally, and the run's rounds, turns, issues and cost.
7. **Four sections, filled round-robin** in priority order with whole entries while the page stays within the limit: Why (each reason with its known figures), Changes needed (typed), Blocking issues, and What we don't know (the minor data gaps, then the missing numbers the reasons cite that no listed issue carries; labels only). A section with entries left out ends with "…and N more in verdict.json".

## Number objects

Before a JSON file is written, `expand_numbers` replaces every `number_ids: [...]` with `numbers: [...]` and every `number_id` with `number`; in plan.json a reference `{number}` becomes the number object itself. An id not in the ledger raises `BareNumberError`.

A number object is `{id, label, value, unit, kind, source}` plus, by kind:

| `kind` | Extra key |
|---|---|
| `fact` | — (its `source` names the document and row, or `prompt`) |
| `inference` | `how` |
| `assumption` | `why` (its basis: cited numbers, or general industry knowledge stated as such) |
| `missing` | `what_would_resolve_it` |

`check_no_bare_numbers` then walks the document and refuses any int or float except `value` inside a number object (an object with `value`, `unit`, `kind` and `source` and no other keys than those above). Numbers about the run itself, such as `rounds`, are such objects too, with kind `fact`.

## Where the files go

| Run | Four files | `state.json`, `turns.jsonl`, `roster.json`, `input.json` (server runs) |
|-----|-----------|-----------------------------|
| dev (server, or CLI without `--deliver`) | `outputs/dev/<run_id>/` | the same directory |
| deliverable (`scripts/run_idea.py --deliver`) | `outputs/<input_id>/`, e.g. `outputs/P01/` | `outputs/<input_id>/trace/`; the whole `outputs/` folder is gitignored, and `state.json` quotes the data |

- `state.json` is written once, at the end of the run or when it fails (to `.tmp`, then `os.replace`).
- `turns.jsonl` gets one line per finished turn (ok or failed) as the run goes, so a turn that failed can be read before the run ends. It quotes the data like `state.json`.
- `roster.json` is the team bootstrapped for this run, written by the CLI or `POST /runs` when bootstrap ends, before intake.
- `input.json` is what `POST /runs` was given (prompt, team notes, attachments with their text, source, input id), written when the run starts, so `POST /runs/{run_id}/rerun` can start it again ([api.md](api.md)).
- A deliverable run first deletes the four files of any earlier run in its directory.

## Input id

`derive_input_id(idea_source)`: `P01` for a profile file, `IDEA-B` for sample B, `IDEA-<file name>` for an idea file, `IDEA` for typed text. `--input-id` (CLI) and `input_id` (`POST /runs`) override it. `idea_source` (`source` in `POST /runs`) is recorded in verdict.json and plan.json but never shown to the agents.
