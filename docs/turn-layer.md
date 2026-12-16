# The turn layer

A turn is one agent speaking once in one step. Every LLM call in a run, apart from bootstrap and the routing model, is a turn. The turn layer is therefore where most of the cost, latency and quality of the harness is decided.

```
run_turn(agent, phase, step, ask=, rules=, extra=, question=)
  ├─ step_spec(phase, step, agent)        task / payload / envelope       (schema.py)
  ├─ state.check_caps(...)                CapReached before any call      (state.py)
  ├─ message_model(spec, ask, plan fields it owns) → strict_json_schema(...) (schema.py)
  ├─ n = state.start_turn(); count_turn(...)
  ├─ pool = state.pools[agent] (or a new one)
  ├─ text, delivered = turn_message(...)  from the agent's inbox          (context.py)
  ├─ base = [system, first message, *pool, user: text]
  ├─ budget = max(agent.max_tokens, floor for its effort)
  └─ up to 3 attempts:
       chat.complete(ChatRequest(base or a temporary copy, temp 0.3, max_tokens=budget,
                                 reasoning_effort, json_schema,
                                 session_id="<run_id>:<agent>", prompt_cache=True,
                                 timeout=180 s))
       ├─ InferenceError (not auth, or no reply within the deadline) → record error, next attempt
       ├─ finish_reason == "length"    → budget = min(2×budget, 32000), next attempt on base
       ├─ not valid JSON (a broken completion) → next attempt on base
       ├─ _check: pydantic? state.normalize_message, then state.check_message(rules)?
       │     problems → base + [assistant: bad reply, user: "fix these"], next attempt
       │     only wording or soft problems on the last attempt → accept, keep them in record.warnings
       └─ ok → state.apply_turn(...) → pool += [user: text, assistant: applied reply]
                                      → deliver(): drop delivered inbox items
     state.turns.append(record)
     failed → raise TurnFailed
```

Code: [run/turn.py](../src/tai/run/turn.py), [run/schema.py](../src/tai/run/schema.py), [run/context.py](../src/tai/run/context.py), [run/state.py](../src/tai/run/state.py).

## Steps

[`STEPS`](../src/tai/run/schema.py) is the single table of what an agent is asked to do. Each `StepSpec` has:

- a phase (`None` for steps valid in any phase: `open`, `moderate`, `answer`);
- a step name and a role (`chair`, `critic` or `expert`);
- the **task text** that goes into the turn message;
- an optional payload;
- an **envelope** kind.

| Phase | Step | Role | Payload |
|---|---|---|---|
| intake | `normalize` | chair | `brief` (with `title`, a short product name: the heading of brief.md, without the input id or file name. A title naming the input id or a file name (a snake_case stem such as `P06_waterproofing_construction`, or `.md`) is a wording problem, and so is one over 12 words; the code safety net `outputs.product_name` drops the id or file name wherever it stands) |
| any | `open` | chair | `phase_opening {openings[{agent, text, issue_ids, number_ids}]}` |
| any | `moderate` | chair | `moderation {notes[], assignments[], issue_updates[], route, next}` |
| screen | `checks` | expert | `screen_check {checks[]}`, envelope without issues (no overall result: code derives it, a `fail` check fails the screener only when its `would_stop_idea` is true, otherwise it is a blocking issue for the debate; code opens one issue per `fail` or `unknown` check; `would_stop_idea` also makes an unknown one a blocking or a minor data gap) |
| screen | `critic_review` | critic | `fail_reviews[{agent, fixable_by_change, confirmed, reason}]` (code confirms a fail only when `confirmed` and not `fixable_by_change`), `duplicates[{keep, merge[], reason}]` (issues from the checks that state one finding; code merges them) |
| debate | `openings`, `rounds` | expert | `position {leaning, reasoning}` |
| debate | `review` | critic | none |
| verdict | `critic_final` | critic | `final_opinion {label, reasons[]}` (at least one reason), `duplicates[{keep, merge[], reason}]` (standing idea issues that state one finding; code merges them before the label is set) |
| verdict | `final_question` | chair | `final_question {question \| null}` |
| verdict | `final_answer` | expert | `final_answer {text, leaning}`, envelope `no_issues` (summary, claims, numbers; no issues opened or updated, since the critic's final review is over) |
| verdict | `decide` | chair | `decision {reasons[{finding, issue_ids, number_ids}], changes[{type, action, issue_ids, number_ids}], positions[{agent, stance, statement, number_ids}]}`. Code has set the label already. A position names no issues (since 15.12): the reasons list them. |
| verdict | `explain` | chair | `explanation {reasons[]}` (only after a confirmed screen fail) |
| plan | `drafts`, `revise` | expert | `section`: exactly the plan fields the agent owns (`section_model`) |
| plan | `critic_review`, `critic_rereview` | critic | none |
| plan | `assemble` | chair | `plan {summary, number_ids}` |
| any | `answer` | expert or critic | `answer {question_id, text}` |

## The message schema

**The envelope of experts and the critic:**

- `summary`;
- `claims[{text, number_ids}]`;
- `numbers[{id, label, value, unit, kind, source, explanation}]`. A `fact`'s source names the document's file and the row, id or section; `explanation` is empty. A number is a quantity (measured, stated or estimated); a name, a category or whether something exists or is listed is said in words, not counted into a number (the shared rules in [context.py](../src/tai/run/context.py) give "1 market" and "0 standards" as what not to do). For the other kinds, `explanation` says how (inference), why (assumption) or what would resolve it (missing);
- `issues_opened[{title, detail, severity, about, number_ids}]`. `number_ids` are the numbers the issue rests on: every figure its detail states, and the missing value when it is a gap in the data (since 15.12; before, an issue opened in the debate carried no numbers, and verdict.json showed "20 kg/h" and "15,000 hours" in a detail with an empty number list). A reply that leaves the key out gets an empty list (`fill_title`), and the wording check then asks for the figures. `about` is `idea` (a problem with the product idea) or `record` (a problem with how the team wrote something down: a miscited, duplicated or mislabelled number). Record issues are minor. The decision checker excludes them from reasons and changes, and the critic's final opinion may not cite them either. The critic's issues also have `against_agent`; experts know no other agents, so theirs cannot. In the critic's schema `against_agent` is an enum of the roster's experts and the critic (or null). The roster is fixed for a run, so the schema does not change from turn to turn.
- `issue_updates[{issue_id, status, note, number_ids}]`. Status is one of `open`, `answered`, `resolved`, `data_gap`, `infeasible`. The `missing` numbers of a `data_gap` update, and the `fact` numbers of an `infeasible` one, are added to the issue's own (only those: in bench 1512c, when every number an update named was added, a payback issue gathered 20). The chair's moderation updates (`data_gap` only) have `number_ids` too;
- `ask_chair: str | null`, only when the turn allows a question (the `ask` flag).

**The chair's envelope** is `summary` alone, plus `numbers` at intake for the input's figures. The chair adds no facts, so its work is all in the payload.

`message_model(spec, ask, plan_fields)` builds one pydantic model per step, flag and, for a plan section, set of owned plan fields. Each agent's section schema is fixed for the run, so it does not disturb the prompt cache. `strict_json_schema` turns it into the strict shape structured output wants: references inlined, every property required, no extra properties.

## Pools and the turn message

Every agent has one **pool** for the whole run (`state.pools[agent]`). The chat sent to the model is:

```
system     the agent's system prompt (roster)
user       first message (context.first_message)
user       turn input        ┐  one pair per accepted turn (Pool.messages)
assistant  applied reply     ┘
user       this turn's input (context.turn_message)
```

- **The first message** is built from the run's pack and the state. It has five parts:
  1. `# Documents`: every document of the run (the environment's and the attachments under `attachments/`; not `pack.yaml`), as `<file path>` blocks;
  2. `# Rules` (`context.RULES`, the same for every role). Since 15.12 they include: what the manager states about the company in the prompt or an attachment (a budget, a date, a process it will not add) is given, never a data gap for want of a document confirming it; and when the documents list the company's equipment, a machine or process step none lists is one the company lacks, a finding rather than missing data;
  3. `# How this works`: a role-specific note. Experts are told they work with the chair only;
  4. `# Your primary files`: the agent's `sources`, and for the chair and the critic `# The team`;
  5. `# The prompt` (the manager's request, in `<prompt>` tags, with no word on where it came from), and `# Brief` if intake had finished when the pool started, followed by the brief's numbers with their values (`Its numbers:`; the brief cites them by id only, and in bench 1512c an expert recorded the budget, the bag size and the volume again from the attachment). The manager's notes on the team are not shown: only the creator reads them.

  It isn't stored, because code rebuilds it. `Pool.with_brief` records whether it included the brief.
- **The turn message** starts with `# Turn tNNN: phase ..., step .... You are ....` and a phase line. Experts get a short phase text that names no other agents; the chair and the critic get the phase purpose. Then come the task, any `extra` and, for an answer turn, the question. After that, the agent's **inbox**:
  - `## From the chair`: each note, followed by `Issues cited` and `Numbers cited`, which code renders word for word from the state;
  - `## Answer to your question Qn (from the chair)`: the answer text, word for word;
  - `## Notices`: for example, a question that could not be answered;
  - `## Issue changes since your last turn`: experts only. These are issues about the expert's work or opened by it that are new or changed status;
  - `## Issues raised in other areas since your last turn`: experts only (since 15.12). The id, severity, status and title of every idea issue of another area the expert has not been shown yet (`context.other_issues`, tracked in `RunState.issues_shown`), with "Do not raise these again". Experts see only their own issues otherwise, and raised the consequences of others' findings as new issues (bench 1512d: "Safety claims unsubstantiated" next to the heavy-metals gap);
  - `## Numbers recorded since your last turn`: experts only (since 15.12). Every number other agents added to the ledger since the expert's last turn, rendered as under `Numbers cited`, with "Cite these ids instead of recording the same figures again" (`context.new_numbers`, tracked in `RunState.numbers_seen` as a position in the ledger). The brief's numbers and those the chair's notes list are left out, and a corrected number is shown as its correction. Before, experts saw only the numbers the chair cited, and the rules asked them to reuse ids they could not see: in bench 1512d the cost expert recorded PL-0001's capacity, power and footprint and the hours worked out from them again, at t017, after the process expert had at t009;
  - `## Turns since your last turn`: the chair and the critic only. It shows every other agent's applied turn in compact form: summary, claims, numbers, issues, updates, question, payload. For the critic, a chair turn's notes addressed to the critic are left out, because they arrive as notes.
- **Experts never see another agent's id.** In everything code inserts for an expert (notes, issue texts, number labels and sources, questions), other agents' ids are replaced by "another area" (`context.scrub`). A chair note to an expert that names another agent is rejected (see below).
- **Inbox items** are removed only when the turn succeeds (`deliver`, given the `Delivery` that `turn_message` returns: the inbox items, the ledger position and the other areas' issues it showed). A failed turn leaves them for the agent's next turn, and the numbers and issues are shown again.
- **Pools only grow.** The stored reply is the applied reply (ledger ids, issue ids) as compact JSON, so later turns cite correctly. Nothing earlier is ever edited, which keeps the provider's prompt cache valid.

## Checking a reply

A reply that is not valid JSON is a **broken completion**, not a misunderstanding: the schema is enforced, so a model that understood the task returns JSON. A stalled upstream that gives up mid-reply produces exactly this. It is asked again from the base messages, without the broken reply and without a "fix this" message.

`_check` then runs three steps, in this order:

1. `model_cls.model_validate`: the schema, enforced locally. Not every model honours strict schemas, so this matters.
2. [`state.normalize_message`](../src/tai/run/state.py) fixes, in place, slips whose intent is clear, instead of spending a retry on them. Each change is listed in `TurnRecord.adjusted`:
   - an expert's `resolved` on an issue it did not open becomes `answered` (the critic decides);
   - the critic's `against_agent` that is not an expert or the critic becomes null (the chair assigns the issue);
   - the chair's `call_critic` when the critic cannot be called becomes `continue`;
   - a blocking issue `about: record` becomes minor;
   - an issue the agent opened already, under the same title (case, punctuation and spacing ignored), becomes a note on that issue (an update keeping its status, the new detail as the note). After a question is answered the agent speaks again in the same step and may repeat its first reply: in the 14.12 P06 run five issues were opened twice. Another agent's issue with the same title is its own finding (the critic merges repeats);
   - in the plan, a status change to an issue opened before the plan becomes a note (the status stays): the verdict rests on those statuses, so they are settled. Every plan step's task text says so;
   - a fact's source `input`, `idea` or `the prompt` becomes `prompt` (never the prompt's file, which the agents must not learn); a document named without its folder (`markets.csv`) gets its full path when exactly one document has that name;
   - a unit written `X per Y` becomes `X/Y` (`t per year` next to `h/year` in one verdict, bench 15.12);
   - a `missing` number's explanation loses a leading "Data missing —": the raw-material document heads its gaps that way, models copied it into every `what_would_resolve_it`, and the kind says it already. A screen check's `evidence` loses the words "data missing —" wherever they stand (since 15.12): the evidence becomes the issue's detail, and bench 1512d's I2 and I3 ended "…; data missing — lab test needed.";
   - a citation of a number that was corrected (`replaces`, see below) cites its correction (`RunState.current`).
3. [`state.check_message`](../src/tai/run/state.py) with the turn's `TurnRules`. The orchestrator sets these per turn: phase members, the question to route and its allowed targets, the experts that may be skipped, whether `end_phase` is allowed, whether the critic can be called, the question being answered, the failing screeners, the debaters who need a position, and whether `infeasible` may still be set. `run_turn` adds the run's documents, for the source checks, and the turn's phase and number.

`check_message` rejects:

- **numbers:** duplicate local number ids; a local id that is already a ledger id; local ids that collide once renamed (`n1` and `t001.n1` in turn 1); `value: null` without kind `missing` (the message says that a quality such as a colour or a form is not a number and belongs in the text; in the 13.12 runs this caused a retry in C and in P02), or a value with kind `missing`; a unit a reader cannot make sense of (`1`, blank, `-`, `none`, `n/a`, `missing`, `unknown`: a count or ratio names what it counts, in words, such as `production lines` or `index points`; a missing value gives the unit it would have); an empty `source`; any `number_ids` or `number_id` entry that is neither a local id nor a ledger id; a `replaces` that is not a ledger id, names a number corrected already, has another unit, or puts an inference, assumption or missing value in place of a fact (a fact is corrected only by a fact read again);
- **fact sources:** a `fact` whose source names a file that is not among the run's documents, or names no document at all (and is not `prompt`). A figure no document states is an inference, an assumption or missing;
- **explanations:** an `inference`, `assumption` or `missing` number with an empty `explanation`;
- **issue references:** any `issue_ids` entry that is not an issue id;
- **issue updates against the status rules.** An update that keeps the issue's current status is not a change: it is accepted and recorded as a `note` event in the issue's history.

  | Who | May set |
  |---|---|
  | expert | `answered`, `data_gap`, `infeasible`, and `resolved` only on an issue it opened; never on a resolved or infeasible issue |
  | critic | `resolved`, `data_gap`, `infeasible`, and `open` (reopen) on an `answered`, `data_gap` or `infeasible` issue |
  | chair | `data_gap`, in moderation, only on an `open` or `answered` issue; in the plan only on an issue the plan opened |

  `infeasible` is allowed only on a blocking issue about the idea, only with at least one `fact` number in the update's `number_ids`, and never after the critic's final review (in the plan phase too).

  A change to `data_gap`, by anyone (the chair's moderation included), cites a `missing` number in the update's `number_ids`, or the issue carries one already. Otherwise it is a `soft:` problem: a gap names what is missing, and a problem the figures already show (a packaging machine too slow for the volume, a step no listed line has) is no gap; it stays open or answered until a change settles it. In the sample B verdict of bench 15.12, 17 of 19 standing issues were data gaps, most with no missing number.

- **`phase_opening`:** an opening list that is not exactly one per phase member other than the chair;
- **`moderation`:**
  - a note to a non-member;
  - a note to an expert that names another agent;
  - an assignment to a non-member or of an unknown issue;
  - a missing or invalid `route` when a question waits: the target must be an allowed target, or `chair` with an answer;
  - `skip_agent` naming an agent that cannot be skipped: the critic never can, and in the debate and the plan's drafting an expert only after it has spoken in the phase. The moderation text lists who may be skipped;
  - `end_phase` while it is not allowed (the reason is sent back);
  - `call_critic` when the critic cannot be called;
- **`screen_check`:** no check at all; a `fail` check that cites no `fact` or `inference` number (missing data is `unknown`); a `soft:` problem for an `unknown` check that cites no `missing` number (it opens a data gap, which names what is missing); a `soft:` problem for a check whose constraint is close to another check's in the same reply (one constraint once, for every market it covers);
- **`fail_reviews`:** a list that is not exactly one review per failing screener;
- **`duplicates`:** an entry with nothing to merge; an issue that cannot be merged now (in the screen: not opened from this screen's checks; in the final review and the plan reviews: not a standing idea issue); in the plan, merging an issue from before the plan (only plan issues can be merged, into the earlier one); an issue named twice; in the screen, a failed check's issue merged into an unknown one (keep the failed one);
- **`final_opinion`:** no reason (in the 14.12 P06 run the critic gave only a label);
- **a duplicate issue** (merged into another): any update to it, and any reason or change citing it (the message names the issue to use instead);
- **`answer`:** a `question_id` that is not the question being answered;
- **`decision`** (the label is `computed_label()`):
  - positions that are not exactly one per debater;
  - no reason, or a reason that cites neither an issue nor a number;
  - reasons that do not cite, together, every `infeasible` blocking issue (for `not_valid`) or every standing blocking issue (for `valid_with_changes`);
  - for `valid_with_changes`: a change that cites no issue, or an issue that is not standing; changes that do not cite, together, every standing blocking issue;
  - changes for `not_valid` or `valid`;
  - a reason or change citing a record issue;
  - an issue cited by two reasons, or a reason citing an `infeasible` blocking issue without a `fact` or `inference` number;
- **`explanation`:** no reason, or a reason that cites neither an issue nor a number (as in the decision; until 14.12 every reason had to cite a number, which pushed agents to count names into figures); reasons that do not cite, together, every `infeasible` blocking issue (the confirmed fails); a record issue; an issue cited by two reasons, or a reason citing an `infeasible` issue without a `fact` or `inference` number (in the 13.12 sample C runs an "also unknown" reason cited the ruling-out issue);
- **`section`:** a `missing` capacity target (choose a labelled assumption instead); a capacity target whose unit is not per day, week, month or year (`t/h` is a line's rate, not an output target); a capacity target or `price_per_unit` that is a `fact` read from the data: they are the plan's choice, so a `fact` only when the manager gives it (source `prompt`, or a file under `attachments/`), otherwise an `inference` from the figures it is worked out from or a labelled `assumption` (`CHOICE_FIELDS`; the 14.12 P06 plan cited PL-0002's nameplate 10 t/h as the target); a competitor price that is not a `fact`; no competitor price and no `gap` saying which comparable price the data lacks; a CAPEX `assumption` whose `source` cites the manager's spending limit (a `fact` from the prompt or an attachment whose label says budget, limit, ceiling, maximum or up to: the estimate is built from what the equipment costs and compared with the limit, never set to fit it; bench 15.12); an `assumption` for price, sales volume, cost or CAPEX whose `source` is empty or `none`; a sales volume that is a `fact` the prompt does not give (it is in `CHOICE_FIELDS`); `soft:` a money chain whose units do not fit (cost not per the price's unit or in its currency, a sales volume not per year or month or not counting the price's unit, CAPEX not in the price's currency; `money.unit_problems`, reported to whoever sets either field), or a sales volume worked out from the capacity target (its source or explanation cites the target, or it equals it) (it must name the numbers or files it rests on, or say "general industry knowledge, not in the data"); an equipment `data_id` that appears in no data file; an equipment entry with no `data_id` whose name a CSV document lists (a row with a cell reading that name, case ignored; `state.listed_ids`, a `soft:` problem naming up to five row ids): the agent gives the id and plans with that machine's listed capacity, or names the machine it means so that it differs ("substitute packaging machine rated 1 t/h"). In bench 1512f the plan listed the disc pelletizer and the automatic packaging machine (EQ-0009, EQ-0012) with no id, having dropped the pelletizer's id to answer the critic's point that it is rated 10 t/h in a 1 t/h plan, and the brief said the documents did not list them;
- **the brief's title** (`RunState._title_errors`): no input id and no file name, reported as a `wording:` problem, so a title still wrong on the last attempt is accepted and `product_name` cleans the heading. The title is also checked like every other output text (12 words, no verdict words, no hedges, no ids). Since 15.12 the brief's other texts (product, application, scale, target markets, requirements, questions, contradictions, gaps) name no number id either (`state._brief_id_errors`, a `wording:` problem): they reach brief.md and every expert's first message, and the chair wrote "Bag size is stated in numbers n2" (bench 1512d).
- **repeats** (`RunState._repeat_errors`, `soft:` problems): a new idea issue whose title shares two thirds of its content words with another idea issue's (or one opened earlier in the same reply): one finding, one issue, so the agent adds to the existing one or says in the title what differs (bench 15.12: "Mandatory regulation for cat litter in Armenia" and "... in Georgia"); a new `missing` number whose label is that close to a missing number of the ledger or of the same reply **and** whose words hold the other label's, or the reverse; a label of three content words or more held whole in another is the same value even when the longer one adds more ("Dryer gas consumption" and "Dryer gas consumption for listed lines", bench 1512c) (`state._same_value`): cite the existing id, or say in the label what sets it apart (the wholesale price per bag was recorded twice, once as "Net wholesale price"). A corrected gap no longer counts, and a missing number that names the close one in `replaces` is a correction, not a repeat; the message says both (bench 1512f: asked by the critic to record the dust-collection gap again with the right source, the expert was sent back four times to cite the old id). Labels that differ both ways name two values ("Retail price … in Armenia" and "Wholesale price … in Armenia", or "… in Armenia" and "… in Georgia"): in bench 1512c, told such labels were one value, the market expert merged retail and wholesale prices of two countries into one number. The overlap is Jaccard on lower-case words, without small words (`state._close`, `CLOSE_AT` = 2/3): "Swelling index of natural clay" and "... of activated clay" stay apart.
- **agent ids that are words.** An agent id that is a plain English word (the creator named experts `market` and `regulation` in the 15.12 runs) counts as named only when written as a name: in backticks, or followed by expert, agent, screener, specialist, reviewer or member (`lint.names_id`). Otherwise every market finding is a retry: bench 1512d spent 5 of its 10 retries on the word "market". Ids with an underscore or a digit (`raw_material`, `n1`) count wherever they stand. The same rule applies to the chair's notes to experts.
- **ids in public fields:** the title and detail of an idea issue, a screen check's `constraint` and `evidence` (they become an issue's title and detail), the critic's reason for a fail and its final opinion reach `verdict.json`, so they name no ledger, issue, question or agent ids (the same id check as below, `lint.id_problems`, reported as a `wording:` problem). A record issue's text may name the number it is about: record issues stay in the agent log. The critic's opinion citing a record issue is rejected outright. A claim's `text` (read in `agent_log.jsonl`) names no ledger or issue id and none of the reply's own local number ids (`n1`): the schema used to say "refer to numbers by id", and the 13.12 sample C run had claims such as "at the level stated in n1". The same check, and every prose field, also refuses the team's word for the documents ("in the pack", "data pack"; packaging such as "a 1 kg pack" is not caught), as does a `missing` number's `explanation` (its `what_would_resolve_it`). Since 15.12 it also refuses words about the team's procedure and its instructions: "invented", "screen check", "suitability pass" (bench 15.12: "none must be invented", "the colour suitability pass asserts …" in issue details). A figure in an idea issue's detail, or in a screen check's evidence, must be the value of a number the issue or check cites (the quantity rule below, a `wording:` problem). Since bench 1512c the issue's title and detail and the check's evidence are also checked for hedges ("may still be acceptable"), and the procedure words include bookkeeping about a finding ("not treated as blocking on colour alone", "counted as a data gap").
- **wording** in every output text. An output text is a field declared with `text(what, Prose(...))` in [schema.py](../src/tai/run/schema.py): its rule (word cap, hedges, figures) is written once, and the description the model sees and the check are both built from it. `prose_fields` finds every such field in a reply (reasons' findings, changes' actions, positions' statements, the plan summary and every text in the plan fields), and each is checked against the numbers cited next to it (`number_ids` or `number_id`). A test asserts that every cap the checker enforces is in the schema the model gets. [run/lint.py](../src/tai/run/lint.py) rejects:
  - verdict words (valid, not valid, conditional, ...): code sets the label;
  - internal ids in the text (ledger ids, issue and question ids, agent ids): they belong in the id lists;
  - hedging (may, might, possibly, likely, ...);
  - Cyrillic;
  - more words than the field allows: 40 for a finding, action or statement; 80 for the plan summary; 30 for a step's `what_happens`, a capacity `why` and a price `gap`; 25 for a quality check; 20 for a claim's `condition` or `why`; 15 for the claim itself; 12 for a name (machine, pack form); 8 for a step name;
  - a quantity that is not the value of a number the text cites. Integers up to 10 (counts), years, and codes such as GOST 33487-2015 or EQ-0015 are exempt, unless a money or physical unit goes with the figure: `7 USD`, `$7` and `25kg` need a cited number. A figure the manager gives (a `fact` from the prompt or an attached file, in the ledger or in the same reply) needs no citation when it is written with its unit: "5 kg bag", "60,000 USD", "$60,000", "300 tonnes" (`given` in `lint.quantity_problems`, since 15.12; units compared on their first word, with tonnes/t and $/USD as one). Without its unit, or with another unit ("5 %"), it still needs one. In bench-1512e five retries were "5 kg bag" written without citing the bag-size number. The same applies to the figures in issue details and screen evidence.

  The claim wording itself skips the hedge and quantity checks, a claim's `condition` and `why` skip the hedge check, and names skip the quantity check. Every wording problem starts with `wording:`. A problem with the shape of the record that is as harmless to accept once (a data gap with no missing number, a repeat) starts with `soft:`; `lint.is_soft` covers both.

Besides `normalize_message`, two safety nets fix rather than reject: `fill_title` derives a missing issue title from the detail, and the token floor raises small budgets (`apply_token_floors` at bootstrap, and again at every turn, so older rosters get it too). The floors are 4000, 8000 and 12000 tokens for low, medium and high reasoning effort: expert turns of 4–8K completion tokens are normal, and a cut-off reply costs a whole retry.

## Retries

The [offline audit and implementation plan](harness-determinism.md) documents gaps in status and wording checks and proposes removing retries. The behavior below is still active.

| Outcome of an attempt | Next attempt |
|-----------------------|--------------|
| `InferenceAuthError` | Raised at once. It ends the run. |
| Other `InferenceError` (after the provider's own 3 HTTP retries), including an error in a 200 body (e.g. an upstream 504) | Same messages, same budget |
| No reply within the deadline (`REQUEST_TIMEOUT`, 180 s; `TAI_TURN_TIMEOUT` overrides it) | Same messages, same budget |
| Cut off (`finish_reason == "length"`) | The base messages, budget doubled (capped at 32 000) |
| Not valid JSON (a broken completion) | The base messages, same budget |
| Schema or state problems | A **temporary copy**: base + `[assistant: bad reply, user: "rejected, fix: ..."]`. Only the latest rejection is kept. The pool is not touched. |
| Only wording or soft problems, on the last attempt | Accepted; the problems are kept in `TurnRecord.warnings`. A wording slip should not fail a chair turn, and with it the run. `scripts/run_idea.py` reports the count. |

After 3 attempts the turn is recorded with status `failed` and `TurnFailed` is raised. Token usage, including cached and cache-write tokens, is summed over attempts in `TurnRecord.usage`. Rejected raw replies are kept, truncated to 20K characters, in `TurnRecord.rejected` for audit. They never enter a pool.

## Applying a reply

[`state.apply_turn`](../src/tai/run/state.py) folds a reply into the run state:

- **Numbers.** Local ids are renamed to `t<NNN>.<local>` everywhere in the message, including inside every `number_ids` and `number_id`, and inside a number's `source` and `explanation` (an inference whose source named its neighbour `n3` read "t001.n3, n3" in verdict.json, bench 15.12). They are then added to the ledger with `by_agent` and `turn`. **A figure the ledger holds already keeps its first id** (since 15.12, `RunState._number_ids`): its `figure_key` (in [state.py](../src/tai/run/state.py)) matches an earlier number's and is `reusable`: a manager's figure (same value, unit and label, from the prompt or an attachment), a document fact read from the same row (same value, unit, document and row id such as `PL-0001`), or an inference or assumption with the same value and unit worked out from the same ledger numbers. Facts are compared first, so an inference from a reused fact is compared with the fact's ledger id in its source. The reused number is not added again; in the stored reply it carries the ledger id and `kept_as`, and the chair and the critic see "(in the ledger already: kept under this id)". A document fact with no row id (a markdown table) or a figure worked out from documents alone may be a second value of the same size, so it gets its own id; the outputs still cite it once (`distinct_numbers`). Replayed on bench 1512d's ledger, the rule keeps 6 of 107 numbers under earlier ids, all the real repeats; the PL-0002 line and the EQ-0009 pelletiser (10 t/h each) and two unrelated 0.04 USD/bag figures stay apart.
- **Corrections.** A number with `replaces: <ledger id>` corrects that number (`RunState._replace`): the old one gets `replaced_by`, every issue that cites it cites the correction (with a history note), later replies that cite it are normalized to the correction, and the outputs follow `replaced_by` (`cite_numbers`, `expand_numbers`). The ledger stays append-only: the old number is kept. Before, the cost expert's 1.4 USD/bag, whose parts add up to 1.253, stayed on three issues after the critic recorded the right sum (bench 1512d).
- **Numbers** whose local id already carries this turn's prefix (`t011.n1` in turn 11) keep it, so no id is renamed twice.
- **Issues opened** get id `I<k>`, the `phase`, `opened_by`, `about`, `against_agent` (critic only; the chair assigns the rest), their `number_ids` and a history event. A `data_gap` update adds its `missing` numbers to the issue, an `infeasible` one its facts (`state.CARRIED`).
- **Issue updates** change the status and add a history event.
- **`phase_opening` and `moderation` notes** go to the addressed agents' inboxes. Moderation `assignments` set `against_agent`, and its `issue_updates` mark data gaps.
- **Inboxes.** The turn goes into the chair's inbox, unless the chair took it. It also goes into the critic's inbox, unless the critic took it or it is the intake turn.
- **`ask_chair`.** An empty string becomes `null`. The orchestrator turns a question into a `Question` (see [run-lifecycle.md](run-lifecycle.md)).
- **Brief.** `state.brief` is set.

The processed message is stored as `TurnRecord.message`, and as the assistant message in the pool.

Turn numbers come from `state.start_turn()` when a turn **starts**. Concurrent turns (the screen checks, the answers to the final question) would otherwise share a number and collide in the ledger. A reply is checked and applied with no `await` in between, so concurrent turns never interleave inside the state.

## The request deadline

A turn's model call has a hard wall-clock limit (`ChatRequest.timeout`, 180 s), HTTP retries included. The read timeout alone does not bound a call: OpenRouter answers `200` at once and can hold the connection open while an upstream stalls, then end with a `504` in the body or a cut-off completion. In the first smoke runs one call waited 10 minutes this way. The longest healthy turn took 35 s. Bootstrap calls are not turns: they keep the 600 s read timeout (`OPENROUTER_TIMEOUT`).

## Caching

Every request carries `session_id = "<run_id>:<agent>"`, so OpenRouter keeps the pool's conversation on one upstream provider (sticky routing). We never set `provider.order`, because a manual provider order turns sticky routing off. For Anthropic models, `prompt_cache` adds the top-level `cache_control: {type: ephemeral}`, which moves the breakpoint forward as the pool grows. `Usage` reports `cached_tokens` and `cache_write_tokens` from `usage.prompt_tokens_details`. See [speaking-model.md](speaking-model.md#caching).

## State on disk

`state.json` holds the whole `RunState`:

- the prompt (`idea`), where it came from (`idea_source`), its `input_id`, the manager's team notes and the attachment names, and the brief;
- the ledger (each number with `replaces` and `replaced_by` when it corrects or was corrected), and the issues with their history;
- per expert, how far into the ledger it was shown (`numbers_seen`) and the other areas' issues it was shown (`issues_shown`), besides the issue statuses it last saw (`issue_seen`);
- the questions, with their routing log;
- the turns, each with its processed message, errors, rejected replies, the slips code fixed (`adjusted`), the wording problems accepted on a last attempt (`warnings`) and usage;
- the pools (without the system prompt and the first message), the inboxes and the skipped experts;
- the turn counts, status, error and events;
- the screen fails, the critic's final opinion, the final question, the debate passes, the verdict, and the list of output files.

It is written once, when the run ends or fails.

`state.json` contains the idea text, the agents' quotes from `data/` and every pool, so it is **confidential** in the same way `data/` is. A deliverable run therefore writes it to `outputs/<input_id>/trace/`, which `.gitignore` excludes (see [run-lifecycle.md](run-lifecycle.md#outputs)). States written before the label rename (`conditional`) no longer load.
