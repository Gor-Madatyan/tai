# The turn layer

A turn is one agent speaking once in one step. Every LLM call in a run, apart from bootstrap and the routing model, is a turn. The turn layer is therefore where most of the cost, latency and quality of the harness is decided.

```
run_turn(agent, phase, step, ask=, rules=, extra=, question=)
  ├─ step_spec(phase, step, agent)        task / payload / envelope       (schema.py)
  ├─ state.check_caps(...)                CapReached before any call      (state.py)
  ├─ message_model(spec, ask) → strict_json_schema(...)                   (schema.py)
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
| intake | `normalize` | chair | `brief` |
| any | `open` | chair | `phase_opening {openings[{agent, text, issue_ids, number_ids}]}` |
| any | `moderate` | chair | `moderation {notes[], assignments[], issue_updates[], route, next}` |
| screen | `checks` | expert | `screen_check {result, checks[]}` |
| screen | `critic_review` | critic | `fail_reviews[{agent, confirmed, reason}]` |
| debate | `openings`, `rounds` | expert | `position {leaning, reasoning}` |
| debate | `review` | critic | none |
| verdict | `critic_final` | critic | `final_opinion {label, reasons[]}` |
| verdict | `final_question` | chair | `final_question {question \| null}` |
| verdict | `final_answer` | expert | `final_answer {text, leaning}` |
| verdict | `decide` | chair | `decision {label, reasons[], conditions[], open_questions[], positions[]}` |
| verdict | `explain` | chair | `explanation` (only after a confirmed screen fail) |
| plan | `drafts`, `revise` | expert | `section` |
| plan | `critic_review`, `critic_rereview` | critic | none |
| plan | `assemble` | chair | `plan {summary, section_order[], milestones[], open_points[]}` |
| any | `answer` | expert or critic | `answer {question_id, text}` |

## The message schema

**The envelope of experts and the critic:**

- `summary`;
- `claims[{text, number_ids}]`;
- `numbers[{id, label, value, unit, kind, source}]`;
- `issues_opened[{title, detail, severity}]`. The critic's issues also have `against_agent`; experts know no other agents, so theirs cannot. In the critic's schema `against_agent` is an enum of the roster's experts and the critic (or null). The roster is fixed for a run, so the schema does not change from turn to turn.
- `issue_updates[{issue_id, status, note}]`;
- `ask_chair: str | null`, only when the turn allows a question (the `ask` flag).

**The chair's envelope** is `summary` alone, plus `numbers` at intake for the input's figures. The chair adds no facts, so its work is all in the payload.

`message_model(spec, ask)` builds one pydantic model per step and flag. `strict_json_schema` turns it into the strict shape structured output wants: references inlined, every property required, no extra properties.

## Pools and the turn message

Every agent has one **pool** for the whole run (`state.pools[agent]`). The chat sent to the model is:

```
system     the agent's system prompt (roster)
user       first message (context.first_message)
user       turn input        ┐  one pair per accepted turn (Pool.messages)
assistant  applied reply     ┘
user       this turn's input (context.turn_message)
```

- **The first message** is built from the pack and the state. It has five parts:
  1. `# Documents`: every pack file except `pack.yaml`, as `<file path>` blocks;
  2. `# Rules`;
  3. `# How this works`: a role-specific note. Experts are told they work with the chair only;
  4. `# Your primary files`: the agent's `sources`, and for the chair and the critic `# The team`;
  5. `# The idea`, and `# Brief` if intake had finished when the pool started.

  It isn't stored, because code rebuilds it. `Pool.with_brief` records whether it included the brief.
- **The turn message** starts with `# Turn tNNN: phase ..., step .... You are ....` and a phase line. Experts get a short phase text that names no other agents; the chair and the critic get the phase purpose. Then come the task, any `extra` and, for an answer turn, the question. After that, the agent's **inbox**:
  - `## From the chair`: each note, followed by `Issues cited` and `Numbers cited`, which code renders word for word from the state;
  - `## Answer to your question Qn (from the chair)`: the answer text, word for word;
  - `## Notices`: for example, a question that could not be answered;
  - `## Issue changes since your last turn`: experts only. These are issues about the expert's work or opened by it that are new or changed status;
  - `## Turns since your last turn`: the chair and the critic only. It shows every other agent's applied turn in compact form: summary, claims, numbers, issues, updates, question, payload. For the critic, a chair turn's notes addressed to the critic are left out, because they arrive as notes.
- **Experts never see another agent's id.** In everything code inserts for an expert (notes, issue texts, number labels and sources, questions), other agents' ids are replaced by "another area" (`context.scrub`). A chair note to an expert that names another agent is rejected (see below).
- **Inbox items** are removed only when the turn succeeds (`deliver`). A failed turn leaves them for the agent's next turn.
- **Pools only grow.** The stored reply is the applied reply (ledger ids, issue ids) as compact JSON, so later turns cite correctly. Nothing earlier is ever edited, which keeps the provider's prompt cache valid.

## Checking a reply

A reply that is not valid JSON is a **broken completion**, not a misunderstanding: the schema is enforced, so a model that understood the task returns JSON. A stalled upstream that gives up mid-reply produces exactly this. It is asked again from the base messages, without the broken reply and without a "fix this" message.

`_check` then runs three steps, in this order:

1. `model_cls.model_validate`: the schema, enforced locally. Not every model honours strict schemas, so this matters.
2. [`state.normalize_message`](../src/tai/run/state.py) fixes, in place, slips whose intent is clear, instead of spending a retry on them. Each change is listed in `TurnRecord.adjusted`:
   - an expert's `resolved` on an issue it did not open becomes `answered` (the critic decides);
   - the critic's `against_agent` that is not an expert or the critic becomes null (the chair assigns the issue);
   - the chair's `call_critic` when the critic cannot be called becomes `continue`.
3. [`state.check_message`](../src/tai/run/state.py) with the turn's `TurnRules`. The orchestrator sets these per turn: phase members, the question to route and its allowed targets, the experts that may be skipped, whether `end_phase` is allowed, whether the critic can be called, the question being answered, the failing screeners, the debaters who need a position, and the agents with a plan section.

`check_message` rejects:

- **numbers:** duplicate local number ids; a local id that is already a ledger id; `value: null` without kind `missing`, or a value with kind `missing`; an empty `source`; any `number_ids` entry that is neither a local id nor a ledger id;
- **issue references:** any `issue_ids` entry that is not an issue id;
- **issue updates against the status rules.** An update that keeps the issue's current status is not a change: it is accepted and recorded as a `note` event in the issue's history.

  | Who | May set |
  |---|---|
  | expert | `answered`, `data_gap`, and `resolved` only on an issue it opened; never on a resolved issue |
  | critic | `resolved`, `data_gap`, and `open` (reopen) on an `answered` or `data_gap` issue |
  | chair | `data_gap`, in moderation |

- **`phase_opening`:** an opening list that is not exactly one per phase member other than the chair;
- **`moderation`:**
  - a note to a non-member;
  - a note to an expert that names another agent;
  - an assignment to a non-member or of an unknown issue;
  - a missing or invalid `route` when a question waits: the target must be an allowed target, or `chair` with an answer;
  - `skip_agent` naming an agent that cannot be skipped (the critic never can);
  - `end_phase` while it is not allowed (the reason is sent back);
  - `call_critic` when the critic cannot be called;
- **`screen_check`:** `result == fail` without a failing check;
- **`fail_reviews`:** a list that is not exactly one review per failing screener;
- **`answer`:** a `question_id` that is not the question being answered;
- **`decision`:**
  - positions that are not exactly one per debater;
  - `valid` while a blocking issue is `open`;
  - `conditional` without a condition;
  - `not_valid` without a reason that cites an issue or a number;
- **`plan`:** a `section_order` that names an agent without a section, or names none.

Besides `normalize_message`, two safety nets fix rather than reject: `fill_title` derives a missing issue title from the detail, and the token floor raises small budgets (`apply_token_floors` at bootstrap, and again at every turn, so older rosters get it too). The floors are 4000, 8000 and 12000 tokens for low, medium and high reasoning effort: expert turns of 4–8K completion tokens are normal, and a cut-off reply costs a whole retry.

## Retries

| Outcome of an attempt | Next attempt |
|-----------------------|--------------|
| `InferenceAuthError` | Raised at once. It ends the run. |
| Other `InferenceError` (after the provider's own 3 HTTP retries), including an error in a 200 body (e.g. an upstream 504) | Same messages, same budget |
| No reply within the deadline (`REQUEST_TIMEOUT`, 180 s; `TAI_TURN_TIMEOUT` overrides it) | Same messages, same budget |
| Cut off (`finish_reason == "length"`) | The base messages, budget doubled (capped at 32 000) |
| Not valid JSON (a broken completion) | The base messages, same budget |
| Schema or state problems | A **temporary copy**: base + `[assistant: bad reply, user: "rejected, fix: ..."]`. Only the latest rejection is kept. The pool is not touched. |

After 3 attempts the turn is recorded with status `failed` and `TurnFailed` is raised. Token usage, including cached and cache-write tokens, is summed over attempts in `TurnRecord.usage`. Rejected raw replies are kept, truncated to 20K characters, in `TurnRecord.rejected` for audit. They never enter a pool.

## Applying a reply

[`state.apply_turn`](../src/tai/run/state.py) folds a reply into the run state:

- **Numbers.** Local ids are renamed to `t<NNN>.<local>` everywhere in the message, including inside every `number_ids`. They are then added to the ledger with `by_agent` and `turn`. Numbers are never merged.
- **Numbers** whose local id already carries this turn's prefix (`t011.n1` in turn 11) keep it, so no id is renamed twice.
- **Issues opened** get id `I<k>`, the `phase`, `opened_by`, `against_agent` (critic only; the chair assigns the rest) and a history event.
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

- the idea and the brief;
- the ledger, and the issues with their history;
- the questions, with their routing log;
- the turns, each with its processed message, errors, rejected replies, the slips code fixed (`adjusted`) and usage;
- the pools (without the system prompt and the first message), the inboxes and the skipped experts;
- the turn counts, status, error and events;
- the screen fails, the critic's final opinion, the final question, the verdict, and the list of output files.

It is written once, when the run ends or fails.

`state.json` contains the idea text, the agents' quotes from `data/` and every pool, so it is **confidential** in the same way `data/` is. See CLAUDE.md and [handoff.md](handoff.md) before committing any `outputs/<run_id>/`.
