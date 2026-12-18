# The turn layer

A turn is one agent speaking once in one step. Every LLM call in a run, apart from bootstrap and the routing model, is a turn, so this layer decides most of the cost, latency and quality of the harness.

Code: [run/turn.py](../src/tai/run/turn.py), [run/schema.py](../src/tai/run/schema.py), [run/context.py](../src/tai/run/context.py), [run/state.py](../src/tai/run/state.py). How a reply is checked: [checks.md](checks.md).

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
       │     with no text (the whole budget went on reasoning): also one effort level lower
       │     (at low: reasoning capped at budget/2) and a note in the turn message
       ├─ not valid JSON (a broken completion) → next attempt on base
       ├─ _check: pydantic? state.normalize_message, then state.check_message(rules)?
       │     problems → base + [assistant: bad reply, user: "fix these"], next attempt
       │     only wording or soft problems on the last attempt → accept, keep them in record.warnings
       └─ ok → state.apply_turn(...) → pool += [user: text, assistant: applied reply]
                                      → deliver(): drop delivered inbox items
     state.turns.append(record)
     failed → raise TurnFailed
```

## Steps

[`STEPS`](../src/tai/run/schema.py) is the single table of what an agent is asked to do. Each `StepSpec` has a phase (`None` for `open`, `moderate` and `answer`, which are valid in any phase), a step name, a role (`chair`, `critic` or `expert`), the **task text** for the turn message, an optional payload and an **envelope** kind.

| Phase | Step | Role | Payload |
|---|---|---|---|
| intake | `normalize` | chair | `brief`, with `title`: a short product name, the heading of brief.md (no input id or file name; see [checks.md](checks.md#the-briefs-title)) |
| any | `open` | chair | `phase_opening {openings[{agent, text, issue_ids, number_ids}]}` |
| any | `moderate` | chair | `moderation {notes[], assignments[], issue_updates[], route, next}` |
| screen | `checks` | expert | `screen_check {checks[]}`; envelope without issues. Code derives the result and opens one issue per `fail` or `unknown` check (see [run-lifecycle.md](run-lifecycle.md)) |
| screen | `critic_review` | critic | `fail_reviews[{agent, fixable_by_change, confirmed, reason}]`, `duplicates[{keep, merge[], reason}]` |
| debate | `openings`, `rounds` | expert | `position {leaning, reasoning}` |
| debate | `review` | critic | none |
| verdict | `critic_final` | critic | `final_opinion {label, reasons[]}` (at least one reason), `duplicates[{keep, merge[], reason}]` (merged before the label is set) |
| verdict | `final_question` | chair | `final_question {question \| null}` |
| verdict | `final_answer` | expert | `final_answer {text, leaning}`; envelope `no_issues` (summary, claims, numbers) |
| verdict | `decide` | chair | `decision {reasons[{finding, issue_ids, number_ids}], changes[{type, action, issue_ids, number_ids}], positions[{agent, stance, statement, number_ids}]}`; code has set the label already, and positions name no issues |
| verdict | `explain` | chair | `explanation {reasons[]}` (only after a confirmed screen fail) |
| plan | `drafts`, `revise` | expert | `section`: exactly the plan fields the agent owns (`section_model`) |
| plan | `critic_review`, `critic_rereview` | critic | none |
| plan | `assemble` | chair | `plan {summary, number_ids}` |
| any | `answer` | expert or critic | `answer {question_id, text}` |

## The message schema

**The envelope of experts and the critic:**

- `summary`;
- `claims[{text, number_ids}]`;
- `numbers[{id, label, value, unit, kind, source, explanation, replaces}]`:
  - a `fact`'s source names the document's file and the row, id or section; its `explanation` is empty;
  - for the other kinds, `explanation` says how (inference), why (assumption) or what would resolve it (missing);
  - a number is a quantity (measured, stated or estimated). A name, a category, or whether something exists is said in words, never counted into a number ("1 market", "0 standards");
  - `replaces` names a ledger number this one corrects (see [Applying a reply](#applying-a-reply));
- `issues_opened[{title, detail, severity, about, number_ids}]`:
  - `number_ids`: every figure the detail states, and the missing value when the issue is a gap in the data. A reply that leaves the key out gets an empty list (`fill_title`), and the wording check then asks for the figures;
  - `about`: `idea` (a problem with the product idea) or `record` (a miscited, duplicated or mislabelled number). Record issues are minor and never reach the reasons, the changes or the critic's opinion;
  - the critic's issues also have `against_agent`, an enum of the roster's experts and the critic (or null). Experts know no other agents, so theirs cannot. The roster is fixed for the run, so the schema does not change between turns;
- `issue_updates[{issue_id, status, note, number_ids}]`, status one of `open`, `answered`, `resolved`, `data_gap`, `infeasible`. A `data_gap` update adds its `missing` numbers to the issue, an `infeasible` one its `fact` numbers, and only those;
- `ask_chair: str | null`, only when the turn allows a question (the `ask` flag).

**The chair's envelope** is `summary` alone, plus `numbers` at intake for the input's figures. The chair adds no facts, so its work is all in the payload. Its moderation updates (`data_gap` only) carry `number_ids` too.

`message_model(spec, ask, plan_fields)` builds one pydantic model per step, flag and set of owned plan fields. Each agent's section schema is fixed for the run, so it does not disturb the prompt cache. `strict_json_schema` turns it into the strict shape structured output wants: references inlined, every property required, no extra properties.

## Pools and the turn message

Every agent has one **pool** for the whole run (`state.pools[agent]`). The chat sent to the model is:

```
system     the agent's system prompt (roster)
user       first message (context.first_message)
user       turn input        ┐  one pair per accepted turn (Pool.messages)
assistant  applied reply     ┘
user       this turn's input (context.turn_message)
```

**The first message** is built from the run's pack and the state. It is not stored, because code rebuilds it; `Pool.with_brief` records whether it included the brief. It has five parts:

1. `# Documents`: every document of the run (the environment's, and the attachments under `attachments/`), as `<file path>` blocks.
2. `# Rules` (`context.RULES`, the same for every role). Among them: what the manager states about the company (a budget, a date, a process it will not add) is given, never a data gap; and when the documents list the company's equipment, a machine or step none lists is one the company lacks, a finding rather than missing data.
3. `# How this works`: a note per role. Experts are told they work with the chair only.
4. `# Your primary files`: the agent's `sources`; for the chair and the critic, `# The team`.
5. `# The prompt`, in `<prompt>` tags, with no word on where it came from; then `# Brief` if intake had finished when the pool started, followed by the brief's numbers with their values (`Its numbers:`). The manager's team notes are never shown: only the creator reads them.

**The turn message** starts with `# Turn tNNN: phase ..., step .... You are ....` and a phase line: the chair and the critic get the phase purpose, experts a short text that names no other agent. Then come the task, any `extra` and, for an answer turn, the question. Then the agent's **inbox**:

| Section | Who | What |
|---|---|---|
| `## From the chair` | all | each note, with `Issues cited` and `Numbers cited` rendered word for word from the state |
| `## Answer to your question Qn (from the chair)` | asker | the answer text, word for word |
| `## Notices` | all | for example, a question that could not be answered |
| `## Issue changes since your last turn` | experts | issues about its work or opened by it that are new or changed status |
| `## Issues raised in other areas since your last turn` | experts | id, severity, status and title of every idea issue of another area not shown yet, with "Do not raise these again" (`context.other_issues`, tracked in `RunState.issues_shown`) |
| `## Numbers recorded since your last turn` | experts | every number other agents added since its last turn, with "Cite these ids instead of recording the same figures again" (`context.new_numbers`, tracked in `RunState.numbers_seen`); the brief's numbers and those the chair's notes list are left out, and a corrected number is shown as its correction |
| `## Turns since your last turn` | chair, critic | every other agent's applied turn in compact form: summary, claims, numbers, issues, updates, question, payload. The critic does not get a chair turn's notes to the critic here, since they arrive as notes |

Further rules:

- **Experts never see another agent's id.** In everything code inserts for an expert (notes, issue texts, number labels and sources, questions), other agents' ids become "another area" (`context.scrub`). A chair note to an expert that names another agent is rejected.
- **Inbox items are removed only when the turn succeeds** (`deliver`, given the `Delivery` that `turn_message` returns: the inbox items, the ledger position and the issues shown). After a failed turn the same items, numbers and issues are shown again.
- **Pools only grow.** The stored reply is the applied reply (ledger ids, issue ids) as compact JSON, so later turns cite correctly. Nothing earlier is ever edited, which keeps the provider's prompt cache valid.

## Retries

The turn layer still retries; the plan to remove retries is archived in [history/1312-retry-free-plan.md](history/1312-retry-free-plan.md).

| Outcome of an attempt | Next attempt |
|-----------------------|--------------|
| `InferenceAuthError` | Raised at once; it ends the run |
| Other `InferenceError` (after the provider's own 3 HTTP retries), including an error in a 200 body | Same messages, same budget |
| No reply within the deadline (`REQUEST_TIMEOUT`, 180 s; `TAI_TURN_TIMEOUT` overrides it) | Same messages, same budget |
| Cut off (`finish_reason == "length"`) with some text | Base messages (with the rejection note, below), budget doubled (capped at 32 000) |
| Cut off with no text at all (the whole budget went on reasoning; the provider returns it as an empty cut-off reply, not an error) | Budget doubled, and the model reasons less: one effort level lower (high → medium → low), or, already at low, `reasoning.max_tokens` set to half the new budget (sent instead of the effort). The turn message gets a note that the last attempt ran out before answering. The end of the reasoning text (8K characters) is kept in `TurnRecord.cut_off_reasoning` |
| Not valid JSON (a broken completion) | Base messages (with the rejection note, below), same budget |
| Schema or state problems | A **temporary copy**: base + `[assistant: bad reply, user: "rejected, fix: ..."]`. Only the latest rejection is kept; the pool is not touched |
| Only wording or `soft:` problems, on the last attempt | Accepted; the problems are kept in `TurnRecord.warnings` (`scripts/run_idea.py` reports the count), so a wording slip cannot fail a chair turn and the run |

**Rejection note.** A retry from the base messages never resends a rejected reply, but when an earlier attempt of the turn was rejected, the turn message gets a note listing that rejection's problems ("Your earlier attempt on this turn was rejected. Avoid these problems: …"), beside the cut-off note if there is one. Without it, a cut-off between two attempts lost the feedback: in dev run `20261218-121433-p01-face-clay-mask-md`, attempt 1 was rejected, attempt 2 was cut off, and attempt 3 repeated attempt 1's mistakes, which cost the planner its section and the run its plan. Resending the rejected reply as well would make the cut-off likelier, so only the problems are carried.

After 3 attempts the turn is recorded as `failed` and `TurnFailed` is raised. Usage, including cached and cache-write tokens, is summed over attempts in `TurnRecord.usage`. Rejected raw replies are kept, truncated to 20K characters, in `TurnRecord.rejected` for audit; they never enter a pool. Each error line of a cut-off names the budget and the effort or reasoning cap it ran with.

A bigger budget alone does not cure a no-text cut-off: in run `20261216-155108-p02-hair-scalp-clay-md` (dev), `market_pricing` reasoned through 8K, 16K and 32K tokens at medium effort and never answered. That is why the retry lowers the effort.

## Applying a reply

[`state.apply_turn`](../src/tai/run/state.py) folds a checked reply into the run state:

- **Numbers.** Local ids become `t<NNN>.<local>` everywhere in the message: every `number_ids` and `number_id`, and inside a number's `source` and `explanation`. An id that already carries this turn's prefix keeps it. The numbers go into the ledger with `by_agent` and `turn`.
- **Reuse.** A figure the ledger holds already keeps its first id (`RunState._number_ids`) when its `figure_key` matches an earlier number's and is reusable:
  - a manager's figure: same value, unit and label, from the prompt or an attachment;
  - a document fact from the same row: same value, unit, document and row id (such as `PL-0001`);
  - an inference or assumption with the same value and unit, worked out from the same ledger numbers.

  Facts are compared first, so an inference from a reused fact is compared with the fact's ledger id. The reused number is not added again: the stored reply carries the ledger id and `kept_as`, and the chair and the critic see "(in the ledger already: kept under this id)". A fact with no row id (a markdown table) or a figure worked out from documents alone gets its own id; the outputs still cite it once (`distinct_numbers`, see [outputs.md](outputs.md)).
- **Corrections.** A number with `replaces: <ledger id>` corrects that number (`RunState._replace`): the old one gets `replaced_by`, every issue that cites it cites the correction (with a history note), later replies that cite it are normalized to the correction, and the outputs follow `replaced_by`. The ledger stays append-only.
- **Issues opened** get id `I<k>`, the `phase`, `opened_by`, `about`, `against_agent` (critic only; the chair assigns the rest), their `number_ids` and a history event.
- **Issue updates** change the status and add a history event; a `data_gap` or `infeasible` update adds its carried numbers (`state.CARRIED`).
- **`phase_opening` and `moderation` notes** go to the addressed agents' inboxes. Moderation `assignments` set `against_agent`; its `issue_updates` mark data gaps.
- **Inboxes.** The turn goes into the chair's inbox unless the chair took it, and into the critic's unless the critic took it or it is the intake turn.
- **`ask_chair`.** An empty string becomes `null`. The orchestrator turns a question into a `Question` (see [run-lifecycle.md](run-lifecycle.md)).
- **Brief.** `state.brief` is set.

The processed message is stored as `TurnRecord.message` and as the assistant message in the pool.

Turn numbers come from `state.start_turn()` when a turn **starts**, so concurrent turns (the answers to the final question, or the screen checks when `screen.parallel` is on) never share a number. A reply is checked and applied with no `await` in between, so concurrent turns never interleave inside the state.

## The request deadline

A turn's model call has a hard wall-clock limit (`ChatRequest.timeout`, 180 s), HTTP retries included. The read timeout alone does not bound a call: OpenRouter can answer `200` at once, hold the connection while an upstream stalls, and end with a `504` in the body or a cut-off completion. Healthy turns take well under a minute. Bootstrap calls are not turns: they keep the 600 s read timeout (`OPENROUTER_TIMEOUT`).

## Caching

Every request carries `session_id = "<run_id>:<agent>"`, so OpenRouter keeps the pool's conversation on one upstream provider (sticky routing). `provider.order` is never set, because a manual provider order turns sticky routing off. For Anthropic models, `prompt_cache` adds the top-level `cache_control: {type: ephemeral}`, which moves the breakpoint forward as the pool grows. `Usage` reports `cached_tokens` and `cache_write_tokens` from `usage.prompt_tokens_details`. See [speaking-model.md](speaking-model.md).

## State on disk

`turns.jsonl` (beside `state.json`) gets one line per finished turn, ok or failed, as the run goes (`RunState.journal_to`, `add_turn`). It is the same `TurnRecord` as in `state.json`, so a failed turn can be read while the run is still going or after it was cut short.

`state.json` holds the whole `RunState`, written once, when the run ends or fails:

- the prompt (`idea`), where it came from (`idea_source`), its `input_id`, the manager's team notes, the attachment names and the brief;
- the ledger (with `replaces` and `replaced_by`) and the issues with their history;
- per expert, how far into the ledger it was shown (`numbers_seen`), the other areas' issues it was shown (`issues_shown`) and the issue statuses it last saw (`issue_seen`);
- the questions, with their routing log;
- the turns, each with its processed message, errors, rejected replies, the end of the reasoning of each no-text cut-off (`cut_off_reasoning`), the slips code fixed (`adjusted`), the problems accepted on a last attempt (`warnings`) and usage;
- the pools (without the system prompt and the first message), the inboxes and the skipped experts;
- the turn counts, status, error and events;
- the screen fails, the critic's final opinion, the final question, the debate passes, the verdict and the list of output files.

`state.json` and `turns.jsonl` quote the idea and the data, so they are **confidential** like `data/`. A deliverable run writes it to `outputs/<input_id>/trace/`, which `.gitignore` excludes (see [outputs.md](outputs.md)). States written before the label rename (`conditional`) no longer load.
