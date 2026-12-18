# Checking a reply

Every reply goes through the same checks before it touches the run state. Code: `_check` in [run/turn.py](../src/tai/run/turn.py), `normalize_message` and `check_message` in [run/state.py](../src/tai/run/state.py), the wording rules in [run/lint.py](../src/tai/run/lint.py). What happens on a failed check (retry, or acceptance on the last attempt): [turn-layer.md](turn-layer.md#retries).

## The order of the checks

1. **Broken completion.** A reply that is not valid JSON is not a misunderstanding: the schema is enforced, so a model that understood the task returns JSON, and a stalled upstream that gives up mid-reply produces exactly this. It is asked again from the base messages, with no "fix this" message.
2. **Schema.** `model_cls.model_validate` enforces the schema locally, because not every model honours strict schemas.
3. **Slips fixed in code** (`normalize_message`, below).
4. **State and rules** (`check_message`, below), with the turn's `TurnRules`.

## Slips fixed in code

`state.normalize_message` fixes, in place, slips whose intent is clear, instead of spending a retry on them. Each change is listed in `TurnRecord.adjusted`.

- An expert's `resolved` on an issue it did not open becomes `answered` (the critic decides).
- The critic's `against_agent` that is not an expert or the critic becomes null (the chair assigns the issue).
- The chair's `call_critic` when the critic cannot be called becomes `continue`.
- A blocking issue `about: record` becomes minor.
- An issue the agent opened already, under the same title (case, punctuation and spacing ignored), becomes a note on that issue. An agent that speaks again after its question is answered tends to repeat its first reply. Another agent's issue with the same title stays its own finding (the critic merges repeats).
- In the plan, a status change to an issue opened before the plan becomes a note: the verdict rests on those statuses. Every plan step's task says so.
- A fact's source `input`, `idea` or `the prompt` becomes `prompt` (never the prompt's file, which the agents must not learn). A document named without its folder (`markets.csv`) gets its full path when exactly one document has that name.
- A unit written `X per Y` becomes `X/Y`.
- A `missing` number's explanation loses a leading "Data missing —" (the raw-material document heads its gaps that way and models copy it). A screen check's `evidence` loses "data missing —" wherever it stands, since the evidence becomes an issue's detail.
- A citation of a corrected number (`replaces`) cites its correction (`RunState.current`).
- A ledger number copied into `numbers` unchanged (same kind, value and unit) is dropped from `numbers`: the reply cites it as it is. A copy that differs stays, and the checks reject it.
- In a plan section, `competitor_prices` that cites an inference (a price per 100 g, a cost per application) cites instead the competitor prices read from the data that the inference rests on, found by following the number ids in its `source` (up to three steps; a bare `n14b` is a number of the same turn). A price here is a `fact` from a document (not the prompt or an attachment) in a currency per unit (`RUB/pack`, `USD/100 g`). An inference that rests on no such price, an assumption and a missing number are dropped from the list.
- In a plan section, an equipment `data_id` that is not in the documents keeps the first row id it names that the documents list (`'EQ-0006 / EQ-0002'` → `EQ-0006`, `'EQ-0013 to EQ-0021'` → `EQ-0013`), or becomes null when it names none (`'not listed'`, `'external, supplied separately'`).

An update that keeps an issue's current status is not a slip and not an error: it is applied as a `note` event in the issue's history.

## What `check_message` rejects

The orchestrator sets `TurnRules` per turn: phase members, the question to route and its allowed targets, the experts that may be skipped, whether `end_phase` is allowed, whether the critic can be called, the question being answered, the failing screeners, the debaters who need a position, and whether `infeasible` may still be set. `run_turn` adds the run's documents (for the source checks) and the turn's phase and number.

### Numbers and sources

- Duplicate local number ids; a local id that is already a ledger id; local ids that collide once renamed (`n1` and `t001.n1` in turn 1).
- `value: null` without kind `missing` (a quality such as a colour or a form is not a number and belongs in the text), or a value with kind `missing`.
- A unit a reader cannot make sense of: `1`, blank, `-`, `none`, `n/a`, `missing`, `unknown`. A count or ratio names what it counts (`production lines`, `index points`); a missing value gives the unit it would have.
- An empty `source`; a `number_ids` or `number_id` entry that is neither a local id nor a ledger id.
- A `replaces` that is not a ledger id, names a number corrected already, has another unit, or puts an inference, assumption or missing value in place of a fact (a fact is corrected only by a fact read again).
- A `fact` whose source names a file that is not among the run's documents, or no document at all (and is not `prompt`). A figure no document states is an inference, an assumption or missing.
- An `inference`, `assumption` or `missing` number with an empty `explanation`.

### Issues and their statuses

- Any `issue_ids` entry that is not an issue id.
- An update against the status rules:

  | Who | May set |
  |---|---|
  | expert | `answered`, `data_gap`, `infeasible`, and `resolved` only on an issue it opened; never on a resolved or infeasible issue |
  | critic | `resolved`, `data_gap`, `infeasible`, and `open` (reopen) on an `answered`, `data_gap` or `infeasible` issue |
  | chair | `data_gap`, in moderation, only on an `open` or `answered` issue; in the plan only on an issue the plan opened |

- `infeasible` on anything but a blocking idea issue, without at least one `fact` number in the update's `number_ids`, or after the critic's final review (the plan phase included).
- `soft:` a change to `data_gap` (by anyone, the chair included) that cites no `missing` number when the issue carries none. A gap names what is missing; a problem the figures already show (a packer too slow for the volume) stays open or answered until a change settles it.
- An update to a **duplicate** issue (merged into another), or a reason or change citing one; the message names the issue to use instead.

### Payloads

- **`phase_opening`:** not exactly one opening per phase member other than the chair.
- **`moderation`:** a note to a non-member, or to an expert naming another agent; an assignment to a non-member or of an unknown issue; a missing or invalid `route` when a question waits (an allowed target, or `chair` with an answer); `skip_agent` naming the critic, or an expert that has not spoken yet in the debate or the plan's drafting (the moderation text lists who may be skipped); `end_phase` while it is not allowed (the reason is sent back); `call_critic` when the critic cannot be called.
- **`screen_check`:** no check; a `fail` check that cites no `fact` or `inference` number (missing data is `unknown`); `soft:` an `unknown` check that cites no `missing` number; `soft:` a check whose constraint is close to another check's in the same reply (one constraint once, for every market it covers).
- **`fail_reviews`:** not exactly one review per failing screener.
- **`duplicates`:** an entry with nothing to merge; an issue named twice; an issue that cannot be merged now (in the screen: not opened from this screen's checks; in the final review and the plan reviews: not a standing idea issue); in the plan, merging an issue from before the plan (only plan issues merge, into the earlier one); in the screen, a failed check's issue merged into an unknown one.
- **`final_opinion`:** no reason; citing a record issue.
- **`answer`:** a `question_id` that is not the question being answered.
- **`decision`** (the label is `computed_label()`, see [run-lifecycle.md](run-lifecycle.md#verdict)):
  - positions that are not exactly one per debater;
  - no reason, or a reason citing neither an issue nor a number;
  - reasons that do not together cite every `infeasible` blocking issue (`not_valid`) or every standing blocking issue (`valid_with_changes`);
  - for `valid_with_changes`: a change citing no issue or an issue not standing, or changes that do not together cite every standing blocking issue;
  - any change for `not_valid` or `valid`;
  - a reason or change citing a record issue; an issue cited by two reasons; a reason citing an `infeasible` blocking issue without a `fact` or `inference` number.
- **`explanation`** (after a confirmed screen fail): no reason, or one citing neither an issue nor a number; reasons that do not together cite every `infeasible` blocking issue; a record issue; an issue cited by two reasons; a reason citing an `infeasible` issue without a `fact` or `inference` number.

### Plan sections

See also [run-lifecycle.md](run-lifecycle.md#plan). A `section` is rejected for:

- a `missing` capacity target (a labelled assumption instead), or one whose unit is not per day, week, month or year (`t/h` is a line's rate, not an output target; the hours and utilisation go in the number's explanation);
- a capacity target, `price_per_unit` or `sales_volume` (`CHOICE_FIELDS`) that is a `fact` the manager does not give (source `prompt` or a file under `attachments/`); otherwise it is an inference or a labelled assumption;
- a competitor price that is not a `fact`; no competitor price and no `gap` saying which comparable price the data lacks;
- a CAPEX `assumption` whose `source` cites the manager's spending limit (a prompt or attachment `fact` labelled budget, limit, ceiling, maximum or up to): CAPEX is built from what the equipment costs and compared with the limit, never set to fit it;
- an `assumption` for price, sales volume, cost or CAPEX whose `source` is empty or `none` (it names the numbers or files it rests on, or says "general industry knowledge, not in the data");
- `soft:` a money chain whose units do not fit (`money.unit_problems`: cost not per the price's unit or in its currency; sales volume not per year or month or not counting the price's unit; CAPEX not in the price's currency), reported to whoever sets either field;
- `soft:` a sales volume worked out from the capacity target (its source or explanation cites the target, or it equals it);
- an equipment `data_id` that appears in no data file;
- `soft:` an equipment entry with no `data_id` whose name a CSV document lists (`state.listed_ids`, naming up to five row ids): give the id and plan with that machine's capacity, or name the machine so that it differs ("substitute packaging machine rated 1 t/h").

### The brief's title

`RunState._title_errors`: a title naming the input id or a file name (a snake_case stem, `.md`) is a `wording:` problem, so a title still wrong on the last attempt is accepted and `outputs.product_name` cleans the heading. The title is also checked like every output text (at most 12 words, no verdict words, hedges or ids). The brief's other texts (product, application, scale, target markets, requirements, questions, contradictions, gaps) name no number id (`state._brief_id_errors`, `wording:`): they reach brief.md and every expert's first message.

### Repeats

`RunState._repeat_errors`, all `soft:` problems. Closeness is Jaccard overlap on lower-case words without small words (`state._close`, `CLOSE_AT` = 2/3), so "Swelling index of natural clay" and "... of activated clay" stay apart.

- A new idea issue whose title is close to another idea issue's (or one opened earlier in the same reply): add to the existing one, or say in the title what differs.
- A new `missing` number whose label is close to a missing number of the ledger or of the same reply **and** whose words hold the other label's, or the reverse (`state._same_value`). A label of three content words or more held whole in a longer one is the same value ("Dryer gas consumption" and "... for listed lines"). Labels that differ both ways name two values ("Retail price … in Armenia" and "Wholesale price … in Armenia"). The message says to cite the existing id or say what sets the label apart.
- A corrected gap no longer counts, and a missing number that names the close one in `replaces` is a correction, not a repeat.

### Agent ids, ids and procedure words in public texts

- **Agent ids that are words.** A plain-English id (`market`, `regulation`) counts as named only when written as a name: in backticks, or followed by expert, agent, screener, specialist, reviewer or member (`lint.names_id`). Ids with an underscore or a digit (`raw_material`, `n1`) count wherever they stand. The same applies to the chair's notes to experts.
- **Ids in public fields** (`lint.id_problems`, `wording:`): an idea issue's title and detail, a screen check's `constraint` and `evidence`, the critic's fail reason and its final opinion reach verdict.json, so they name no ledger, issue, question or agent id. A record issue's text may name the number it is about (it stays in the agent log). A claim's `text` names no ledger or issue id and none of the reply's own local ids (`n1`).
- **The team's words.** Every prose field, and a `missing` number's explanation, refuses the team's word for the documents ("in the pack", "data pack"; packaging such as "a 1 kg pack" is fine) and words about the team's procedure: "invented", "screen check", "suitability pass", and bookkeeping about a finding ("counted as a data gap", "not treated as blocking on colour alone").
- **Figures and hedges in issues.** A figure in an idea issue's detail or a screen check's evidence must be the value of a number the issue or check cites. The title, detail and evidence are also checked for hedges.

## The wording rules

An output text is a field declared with `text(what, Prose(...))` in [schema.py](../src/tai/run/schema.py): its rule is written once, and both the description the model sees and the check are built from it (a test asserts every enforced cap is in the schema). `prose_fields` finds every such field in a reply (findings, actions, statements, the plan summary, every text in the plan fields), and each is checked against the numbers cited next to it. [lint.py](../src/tai/run/lint.py) rejects:

- verdict words (valid, not valid, conditional, ...): code sets the label;
- internal ids (ledger, issue, question, agent ids): they belong in the id lists;
- hedging (may, might, possibly, likely, ...);
- Cyrillic;
- more words than the field allows:

  | Field | Words |
  |---|---|
  | plan summary | 80 |
  | finding, action, statement | 40 |
  | step's `what_happens`, capacity `why`, price `gap` | 30 |
  | quality check | 25 |
  | claim's `condition` or `why` | 20 |
  | claim | 15 |
  | name (machine, pack form) | 12 |
  | step name | 8 |

- a quantity that is not the value of a number the text cites. Exempt: integers up to 10, years, and codes such as GOST 33487-2015 or EQ-0015, unless a money or physical unit goes with the figure (`7 USD`, `$7`, `25kg` need a cited number). A figure the manager gives (a `fact` from the prompt or an attachment, in the ledger or the same reply) needs no citation when written with its unit ("5 kg bag", "60,000 USD", "300 tonnes"; `given` in `lint.quantity_problems`, units compared on their first word, tonnes/t and $/USD as one). Without its unit, or with another unit, it still needs one.

A claim's wording skips the hedge and quantity checks, a claim's `condition` and `why` skip the hedge check, and names skip the quantity check.

## Soft and wording problems

Every wording problem starts with `wording:`. A problem with the shape of the record that is harmless to accept once (a data gap with no missing number, a repeat, a unit misfit in the money chain, a listed machine without its id) starts with `soft:`. `lint.is_soft` covers both: they are retried like any problem, but accepted on the last attempt and kept in `TurnRecord.warnings`, so they can never fail a chair turn.

## Safety nets

Besides `normalize_message`, two safety nets fix rather than reject:

- `fill_title` derives a missing issue title from the detail, and gives a missing `number_ids` an empty list.
- The token floor raises small budgets to 4000, 8000 or 12000 tokens for low, medium or high reasoning effort (`apply_token_floors` at bootstrap, and again at every turn, so older rosters get it too). Reasoning tokens count toward `max_tokens`; expert turns of 4–8K completion tokens are normal, and a cut-off reply costs a whole retry.
