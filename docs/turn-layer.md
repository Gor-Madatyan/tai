# The turn layer

A turn is one agent speaking once in one step. Every LLM call in a run, apart from bootstrap, is a turn. The turn layer is therefore where most of the cost, latency and quality of the harness is decided.

```
run_turn(agent, phase, step)
  ├─ step_spec(phase, step, agent)        which task / payload / needs   (schema.py)
  ├─ state.check_caps(...)                CapReached before any call     (state.py)
  ├─ message_model(spec) → strict_json_schema(...)                       (schema.py)
  ├─ messages = [system: agent.system_prompt,
  │              user:   build_user_message(...)]                        (context.py)
  ├─ n = state.start_turn(); count_turn(...)
  └─ up to 3 attempts:
       chat.complete(ChatRequest(messages, temp 0.3, max_tokens=budget,
                                 reasoning_effort, json_schema))
       ├─ InferenceError (not auth)    → record error, next attempt (same messages)
       ├─ finish_reason == "length"    → budget = min(2×budget, 32000), next attempt
       ├─ _check: JSON? pydantic? state.check_message?
       │     problems → messages[:2] + [assistant: reply, user: "fix these"], next attempt
       └─ ok → state.apply_turn(...) → record.status = ok
     state.turns.append(record); state.save(run_dir)
     failed → raise TurnFailed
```

Code: [run/turn.py](../src/tai/run/turn.py), [run/schema.py](../src/tai/run/schema.py), [run/context.py](../src/tai/run/context.py), [run/state.py](../src/tai/run/state.py).

## Steps

[`STEPS`](../src/tai/run/schema.py#L174) is the single table of what an agent is asked to do. Each `StepSpec` has a phase, a step, a role (`chair`, `critic` or `expert`), the **task text** that goes into the prompt, an optional payload, and whether `needs` (questions to other agents) is allowed.

| Phase / step | Role | Payload | `needs` |
|--------------|------|---------|---------|
| intake / normalize | chair | `brief: Brief` | no |
| screen / checks | expert | `screen_check: ScreenCheck` | yes |
| screen / critic_confirm | critic | `fail_reviews: list[FailReview]` | no |
| debate / openings | expert | `position: Position` | yes |
| debate / openings | critic | none | yes |
| debate / rounds | expert | `position: Position` | yes |
| debate / rounds | critic | none | yes |
| debate / votes | expert | `vote: VoteIn` | no |
| verdict / explain | chair | `explanation: Explanation` | no |
| plan / drafts | expert | `section: Section` | yes |
| plan / critic_review | critic | none | no |
| plan / revise | expert | `section: Section` | yes |
| plan / assemble | chair | `plan: PlanOutline` | no |
| (any) / answer | expert or critic | `answer: Answer` | no |

Roles come from the agent id: `chair` → chair, `critic` → critic, anything else → expert. The chair can never be asked a question.

## The message schema

[`message_model(spec)`](../src/tai/run/schema.py#L287) builds a pydantic model per (phase, step, role) and caches it. It combines:

- **the envelope**, present in every turn:
  - `summary`: 2–4 sentences
  - `claims[] {text, number_ids[]}`
  - `numbers[] {id, label, value, unit, kind, source}`
  - `issues_opened[] {title, detail, severity, against_agent}`
  - `issues_resolved[] {issue_id, note}`
- `needs[] {agent, question}`, when the step allows it
- the step's payload, under its key

[`strict_json_schema`](../src/tai/run/schema.py#L300) converts the model to the shape strict structured output wants. It inlines `$ref`s, marks every property required, sets `additionalProperties: false`, and drops `title` and `default` keywords. It keeps *properties* that happen to be called `title`. The bug that broke issue titles in the first smoke runs came from dropping those properties.

The pydantic field descriptions travel inside the schema, so **the field descriptions are prompt text**. Severity semantics are an example: `blocking` means "the idea cannot be judged valid while this stands". So is the `fail` rule for screen checks, and the rule for who may be asked in `needs`. Changing a description changes what the model does.

Number semantics are set by `NumberIn`. `value` is null only for `missing`. `source` depends on the kind:

- `fact`: a file path and row, or `input` for the idea text
- `inference`: the derivation, naming the number ids used
- `assumption`: why this value
- `missing`: what data or test would give it

## The prompt

**System message:** the agent's `system_prompt` from the roster, verbatim, the same for every turn of that agent.

**User message:** [`build_user_message`](../src/tai/run/context.py#L43) produces, in this order:

```
# Your turn
Phase: `<phase>`: <phase purpose>
Step: `<step>`. You are `<id>` (<name>).
## Task                     ← StepSpec.task
[Request Rn from `x`: > question]        (answer turns)
[extra]                     ← phase-runner text: round number, computed verdict, section list...
## The idea                 ← raw idea text, verbatim
## Brief (from intake)      ← brief JSON
## Documents                ← documents_for(agent): own sources; critic = union of phase experts' sources
## Run state
### Agents                  ← every agent id + role
### Number ledger           ← EVERY ledger number, one line each
### Open issues             ← every open issue with full detail
### Resolved issues         ← every resolved issue with its last note
### Answered requests       ← pointers to the answer turns
### Earlier turns           ← EVERY ok turn so far: summary, claims, payload JSON
## Rules                    ← RULES: JSON only, English, no invention, label numbers, stay in your area, contact no one
```

Every earlier turn is shown with its summary, its claims (with number ids) and every payload key, as JSON. The numbers, issues, needs and brief are left out of the turn blocks, because they appear in the sections above.

Things to notice:

- **The prompt is append-only and complete.** Nothing is summarised or windowed. A turn late in the plan phase carries all ~50 earlier turns. See the [measured breakdown](current-state.md#what-a-late-prompt-is-made-of): earlier turns are 60–73% of a 60–75K-token prompt.
- **The text that changes per turn is at the top.** The phase, step, agent and task come first, and the large stable blocks (idea, documents) follow. Prefix caching at the provider can therefore cover only the system prompt. See [harness-optimization.md](harness-optimization.md).
- **The critic sees the most documents.** In debate and plan it gets the union of all experts' sources, which is every data file for this pack.
- **Agents never see raw replies of other agents**, only the processed `message` (with ledger and issue ids) as rendered here.

## Checking a reply

`_check` runs three gates, in this order:

1. `json.loads`
2. `model_cls.model_validate`: the schema, enforced locally. Not every model honours strict schemas, so this matters.
3. [`state.check_message`](../src/tai/run/state.py#L169): the rules the schema cannot express

`check_message` rejects:

- duplicate local number ids
- `value: null` without kind `missing`, or a value with kind `missing`
- an empty `source`
- any `number_ids` entry that is neither a local id nor a ledger id
- `issues_resolved` naming an issue id that does not exist (resolving an already resolved issue is allowed, because a concurrent turn may have closed it first)
- `against_agent` that is not a roster id
- `needs` aimed at a non-agent, at yourself, or at `chair`
- a vote citing an issue that is not open and blocking
- `screen_check.result == fail` without a failing check
- an `answer.request_id` that is not the request being answered

There are two cosmetic safety nets that fix rather than reject: `IssueIn.fill_title` derives a missing issue title from the detail, and `apply_token_floors` at bootstrap raises small token budgets.

## Retries

| Outcome of an attempt | Next attempt |
|-----------------------|--------------|
| `InferenceAuthError` | Raised at once. It ends the run. |
| Other `InferenceError` (after the provider's own 3 HTTP retries) | Same messages, same budget |
| Cut off (`finish_reason == "length"`) | Same messages, budget doubled (capped at 32 000) |
| JSON, schema or state problems | Conversation becomes `[system, user, assistant: bad reply, user: "rejected, fix: ..."]`. Only the latest rejection is kept. |

After 3 attempts the turn is recorded with status `failed` and `TurnFailed` is raised. The orchestrator logs an event and skips the turn. Every attempt resends the full prompt, and token usage is summed over attempts in `TurnRecord.usage`. Rejected raw replies are kept, truncated to 20K characters, in `TurnRecord.rejected` for audit.

## Applying a reply

[`state.apply_turn`](../src/tai/run/state.py#L212) folds a reply into the run state:

- **Numbers.** Local ids are renamed to `t<NNN>.<local>` everywhere in the message, including inside every `number_ids`. They are then added to the ledger with `by_agent` and `turn`. Numbers are never merged: two agents stating the same figure produce two entries.
- **Issues opened.** Each gets id `I<k>` (k = count + 1), `opened_by`, and a history event. Issues have no phase field; they live for the whole run.
- **Issues resolved.** Status becomes `resolved` and a history event with the note is added. An issue that is already resolved is skipped.
- **Needs.** Each question becomes `AgentRequest R<k>` with `depth`, which is 1, or the answered request's depth + 1. A request deeper than `max_request_depth` is stored as `dropped`.
- **Answers.** The answered request becomes `answered`, with `answer_turn`.
- **Brief.** `state.brief` is set.

The processed message (renamed ids, issue ids filled in, needs replaced by request ids) is stored as `TurnRecord.message`. That is what later turns see.

Turn numbers come from `state.start_turn()` when a turn **starts**, not from `len(turns)`. Concurrent turns would otherwise share a number and collide in the ledger (`t004.n1`). Turns are appended to `state.turns` when they **finish**, so `turns` is in finish order and `n` is in start order.

## State on disk

`state.json` is the whole `RunState`: the idea, the brief, the ledger, issues with their history, requests, the turns (each with its full processed message, errors, rejected replies and usage), turn counts, status, error, events, screen fails, votes, verdict and the list of output files. It is rewritten after every turn. In the smoke runs it reaches about 0.5 MB per full run.

`state.json` contains the idea text and the agents' quotes from `data/`, so it is **confidential** in the same way `data/` is. See CLAUDE.md and [handoff.md](handoff.md) before committing any `outputs/<run_id>/`.
