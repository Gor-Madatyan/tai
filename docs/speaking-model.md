# The speaking model: sequential and led by the chair

Status: **built** (13.12.2026); first smoke runs done, and the fixes they led to are listed at the end of [Changed while building](#changed-while-building) (see [handoff.md](handoff.md)). This page holds the design and the reasons for it, from the decisions in the handoff. [run-lifecycle.md](run-lifecycle.md) and [turn-layer.md](turn-layer.md) describe the code that implements it. Where the build differs from the first draft of this page, the page has been updated, and the section [Changed while building](#changed-while-building) lists the changes.

Decisions 1–24 and defaults D1–D5 are in the handoff. The defaults D6–D18 below were filled in while writing this page; they are listed together under [Defaults added by this page](#defaults-added-by-this-page) so the user can object to any of them.

## In one paragraph

Code still runs the phases (`intake → screen → debate → verdict → plan`). Inside a phase, agents speak **one at a time**, in an order the agent creator fixed at bootstrap. The chair opens each phase with a separate note for every agent. After every expert or critic turn the chair takes a short **moderation turn**: it tells each agent what it needs to know, assigns new issues, routes a question if there is one, and chooses what happens next. Experts know only the chair. Each agent has its own **message pool** that only grows: the documents once at the start, then one user message and one reply per turn. The critic and the chair see every turn. At the end of the debate the chair, not a vote count, decides the verdict and states every expert's final position with the ledger numbers behind it (the reasons carry the issue ids).

## Who knows what

| Agent | Knows the roster | What its pool receives |
|---|---|---|
| expert | no; it knows only the chair | the documents, its own turns, what the chair sends it, answers to its questions |
| critic | yes | the documents, the roster, its own turns, **every other agent's turn** (the chair's included) |
| chair | yes | the documents, the roster, its own turns, **every other agent's turn** |

Code removes other agents' ids from every piece of text it puts into an expert's message: issue texts, number labels and sources, and the chair's notes (D11).

## Message pools

An agent's pool is a list of chat messages, kept in memory for the whole run.

```
[0] system     the agent's system prompt from the roster
[1] user       first message: documents, rules, primary files, idea, brief
[2] user       turn input        ┐
[3] assistant  applied reply     ┘ one pair per accepted turn
[4] user       turn input
[5] assistant  applied reply
...
```

- **It only grows.** No message is ever edited, trimmed or reordered, so every call's prompt starts with the previous call's prompt and the provider's prompt cache stays valid. A test checks after every turn that the old pool is an exact prefix of the new one.
- **The first message** is built at the agent's first turn. The documents come first, so the cached prefix (system prompt + documents) is the same for this agent in every run that uses the same roster:
  1. `## Documents`: every document of the run, as `<file path="...">` blocks: the environment and the prompt's attachments. Until 13.12 that was the whole bentonite data pack (18 files, 120K characters, about 40K tokens, half of it Cyrillic), the inputs included; now it is the environment only: raw material, equipment and market (see [environment-and-prompt.md](environment-and-prompt.md)).
  2. `## Rules`: as today, minus "stay in your area; leave other areas to the agents who own them". That rule moves into the system prompts, without mentioning other agents.
  3. `## Your primary files`: the agent's `sources` (its own area). The other documents are background.
  4. For the chair and the critic only, `## The team`: every agent's id, name and role.
  5. `## The idea`: the raw input, and `## Brief` if intake has finished. Experts and the critic first speak after intake, so their first message always contains the brief. The chair writes the brief itself, so for the chair it is in the pool as its own reply.
- **The inbox (D6).** Everything sent to an agent between two of its turns is queued and delivered in the user message of its next turn: chair notes, answers to its questions, and, for the chair and critic, other agents' turns. The pool then keeps strict user/assistant alternation, which every provider accepts, and it changes only when the agent itself speaks.
- **The stored reply is the applied reply,** with ledger ids (`t012.n1`) and issue ids (`I4`) instead of the local `n1`, so the agent's later turns cite correctly. It is stored as compact JSON.
- **Retries never touch the pool.** A rejected attempt is retried on a temporary copy: pool + turn input + bad reply + the list of problems. Only the accepted reply is appended, as one pair. Rejected replies stay in `TurnRecord.rejected` for the audit.

### The per-turn message

```
# Turn t034: phase `debate`, step `rounds` (pass 2 of 3)

## Task
<the step's task text, plus any code `extra`>

## From the chair
<every note the chair wrote for this agent since its last turn, oldest first>

### Issues the chair cited
- I4 [blocking, open, about your work] Price has no source: ...

### Numbers the chair cited
- t012.n1: Fe2O3 content = 4.5 % (fact; data/02_raw_material.md)

## Answer to your question Q2
<the answer, word for word, delivered as a message from the chair (D3)>

## Issue changes since your last turn
- I4 is now `answered`: ...                (only issues about this agent or opened by it)

## Issues raised in other areas since your last turn      (experts only, since 15.12)
- I7 [blocking, open] Payback cannot be judged

## Numbers recorded since your last turn                  (experts only, since 15.12)
- t009.n1: PL-0001 turnkey line capacity = 1 t/h (fact; data/03_equipment/production_lines.csv, PL-0001)

## Turns since your last turn              (chair and critic only)
### t033 `market_pricing` (debate/rounds)
<summary, claims with number ids, new issues, payload: a compact rendering, not raw JSON>
```

Code fills `Issues the chair cited` and `Numbers the chair cited` from the ids in the chair's note, word for word from the state: id, label, value, unit, kind and source. The chair writes only the note text and the ids, so it cannot alter a number or drop its source. Sections with nothing in them are left out. The header's phase line is the phase's purpose for the chair and the critic. Experts get a short phase text instead, because the purposes name the other agents.

## Flow per phase

```
intake:  chair normalize
screen:  chair open
         -> screeners' checks, in creator order (concurrently if screen.parallel is set)
         -> critic review (always): confirm or reject each fail; may open issues on passes for the debate
         -> confirmed fail: verdict, D1 path

debate:  chair open
         for pass in 1..max_rounds:                    (pass 1 = step `openings`, later = `rounds`)
             for agent in creator order, minus skipped agents:
                 agent turn
                 chair moderation
                 while the last turn asked the chair and depth allows:
                     route the question (decision model, else the moderation turn's `route`)
                     target answers (step `answer`) -> chair moderation
                     answer goes into the asker's inbox -> asker continues -> chair moderation
                     (the asker is told which issues its first reply opened; a repeat becomes a note)
                 apply the moderation's `next`
                     continue | call_critic (critic turn + chair moderation) | skip_agent | end_phase
             stop when end_phase was accepted, nobody is left, or a cap is reached

verdict: D1 path:  chair explain (the label is forced to not_valid by code)
         else:     critic final opinion
                   -> chair final question (optional)
                   -> debate experts answer it, at the same time (independent answers)
                   -> code sets the label from the issue list -> chair writes reasons, changes, positions

plan:    (skipped when the label is not_valid)
         chair open
         -> planners draft in creator order, each turn followed by chair moderation (questions as in debate;
            the critic cannot be called while drafting, because its review comes next)
         -> critic review of all drafts -> chair moderation (assigns the critic's issues)
         -> revise: only planners with open plan-phase issues against them, in order, with moderation
         -> critic re-review of the revised sections
         -> chair writes the summary; code assembles plan.json from the planners' fields
```

Notes on the flow:

- **No moderation in screen (D12).** The screen is a cheap gate: screeners check in the creator's order (`screen.parallel: true` runs them at once; it was the default from the first smoke runs until the determinism review on 13.12 turned it off), and then the critic reviews. Code derives each screener's result from its checks: any `fail` check, which must cite a fact or inference, fails it. The critic now always runs at the end of the screen, because decision 11 says code calls it at the end of every phase. It confirms or rejects every fail, and it may open issues on passes, which carry into the debate.
- **The critic's final opinion is its end-of-debate call (D7).** The debate ends and the verdict phase begins with the critic's final opinion. One critic turn does both jobs: it updates issue statuses and recommends a label. Two critic turns in a row would repeat each other.
- **`end_phase`** is accepted only when no blocking issue has status `open`. In the debate it is also rejected until every debater who was not skipped has spoken at least once (D17). A reached cap ends the phase whatever the chair says.
- **`next` is applied only when no question is pending.** During a question chain, a `next` other than `continue` is ignored and logged.
- **In the plan phase,** `end_phase` during drafting means "stop drafting" and moves on to the critic review. The later plan steps are fixed.
- **Room for closing turns.** Code stops the open-ended part of a phase early enough that the closing turns (the plan's critic review, re-review and assemble) still fit under the phase cap.

## The chair's turns

The chair's steps have a reduced envelope: `summary` plus the payload. There are no `numbers` (except at intake, for the figures in the input), no `claims` and no `issues_opened`, because the chair adds no facts. A chair turn that still fails after the retries fails the run (`RunFailed`, decision 21), with `state.json` written.

### `PhaseOpening` (step `open`, in screen, debate and plan)

```
openings: [{agent, text, issue_ids, number_ids}]
```

There must be exactly one opening for each phase member other than the chair, the critic included. The texts may differ per agent, to reduce anchoring. In the debate, the chair typically passes on the brief's gaps and the screen findings that concern each agent.

### `Moderation` (step `moderate`, in debate and plan)

```
notes:        [{agent, text, issue_ids, number_ids}]   to the agents that should know; may be empty
assignments:  [{issue_id, against_agent}]              new unassigned issues -> the agent they concern
issue_updates:[{issue_id, status: data_gap, note, number_ids}]  the chair may only mark data gaps
route:        {to: <member id> | "chair", answer: str | null} | null
next:         {action: continue | call_critic | skip_agent | end_phase, agent: str | null}
```

Checks (code rejects the reply and the chair retries):

- Every `agent` and `against_agent` is a member of the phase. A note is never addressed to the chair itself.
- A note to an expert does not contain another agent's id.
- `route` is required exactly when a question is waiting for a route. Its target is a member, not the asker, and has turns left. `"chair"` needs `answer` text.
- `skip_agent` names a phase expert that has already spoken in the phase. It cannot skip the critic.
- `end_phase` is checked as described above.
- Every cited issue id and number id exists.

## Questions

- An expert or critic turn may set `ask_chair: str | null`, one question per turn. It replaces `needs` and the `Need` model.
- **One question per agent per pass (D10).** The asker's continuation turn has no `ask_chair`, so a question cannot loop.
- **Routing.** If the decision model is configured, code asks it first. The options are the phase members other than: the asker; agents waiting for an answer higher up the same question chain; and agents with no turns left. `chair` (the chair answers itself) is added as an option. If the model picks an agent with a top probability of at least the threshold, code routes there and tells the chair in its next moderation turn. If it picks `chair`, or is below the threshold, or fails or refuses, the chair's moderation turn sets `route`, and the model's note is shown to the chair. Either way code checks the target.
- **The answer** is an `answer` turn by the target. Its text goes to the asker word for word, as a message from the chair (D3). If the target fails or is out of turns, the asker is told that no answer is available, and why.
- **Nesting.** The target may itself ask the chair once (depth 2, the default `max_request_depth`). At the cap, its schema has no `ask_chair`.
- **The log.** Every question is logged in `state.questions`: id, asker, target, depth, the candidates and probabilities if the decision model was asked, who chose (`decider`, `chair` or `fallback`), the answer turn, and status.

### The decision model

- **Call.** It is called through OpenRouter, never directly: `POST https://openrouter.ai/api/alpha/decisions` with `model`, `state` and `questions`. One question of `type: "choice"` is asked, whose `criteria` map each candidate id to that agent's `role` text from the roster, plus `chair` → "procedural or scope question the chair can answer without new facts". The answer carries `choice`, `probabilities` (they sum to 1) and `confidence`. A `refusal` answer counts as no answer.
- **Configuration (D15).**
  - `TAI_ROUTER_MODEL` sets the model. The default is `perplexity/pplx-decider-v1.3:free`, which is on OpenRouter as of 13.12.2026; `off` disables routing by the model.
  - `TAI_ROUTER_THRESHOLD` sets the threshold. The default is 0.6.
- **What it sees.** Only the question and the candidates' role texts, with no documents. It routes and nothing else: it never touches an issue status or the verdict.
- **Interface.** It is added to the inference layer as an optional `DecisionModel` product next to `ChatModel`, so the provider-neutral interface stays the only way out.

## Issues

| Status | Meaning | Who may set it |
|---|---|---|
| `open` | raised, not yet addressed | set when an issue is opened; the critic may set it again on an `answered` or `data_gap` issue (reopen) |
| `answered` | addressed with evidence, not yet accepted | any expert |
| `resolved` | the answer is accepted | the critic, or the agent that opened the issue |
| `data_gap` | cannot be settled with the data in the documents | any agent, the chair included, with a note on what data would settle it and the `missing` number it lacks (since 15.12; a problem the figures already show is not a gap) |
| `infeasible` | the cited facts show that no change, test or redesign can fix it | any expert or the critic, on a blocking issue about the idea, with at least one `fact` number; not after the critic's final review. The critic may reopen it |

Every issue is also `about: idea` (the product idea) or `about: record` (how the team wrote something down: a miscited, duplicated or mislabelled number). Record issues are minor and do not affect the label. The [offline audit](harness-determinism.md#what-the-handoff-understates) found record references in the critic’s opinion.

- **Updates.** `issues_resolved` becomes `issue_updates: [{issue_id, status, note}]`. Code checks the "who may set it" column (D9). An expert cannot change an issue that is already `resolved`, and the critic does not set `answered`. Each issue records the `phase` it was opened in.
- **Assignment.** Experts cannot set `against_agent` (they know no other agents). The critic may set it, and the chair assigns it in moderation. The moderation prompt lists the unassigned issues opened since the chair's last turn, so an issue about the idea in general is not repeated in every moderation turn.
- **Blocking.** Only blocking issues with status `open` block `end_phase`. The verdict is set from the issue list (see below).

## The verdict

| Step | Agent | Payload |
|---|---|---|
| `critic_final` | critic | `final_opinion: {label, reasons: [{text, issue_ids, number_ids}]}`; first it settles every `answered` and `infeasible` issue |
| `final_question` | chair | `final_question: {question: str \| null}`; null skips the next step |
| `final_answer` | each debate expert, at the same time | `final_answer: {text, leaning}`; no issues opened or updated |
| (code) | — | `state.verdict_label = computed_label()` |
| `decide` | chair | `decision`: see below |
| `explain` (D1 path only) | chair | `explanation: {reasons}`. The label is already `not_valid` |

The labels are the brief's: `valid`, `valid_with_changes`, `not_valid`. **Code sets the label from the issue list** (D13), so the same record always gives the same verdict:

| The record (issues about the idea) | Label |
|---|---|
| a confirmed screen fail, or a blocking issue `infeasible` | `not_valid` |
| a blocking issue still `open`, `answered` or `data_gap` | `valid_with_changes` |
| no blocking issue standing | `valid` |

A missing test or quote that decides an issue is a change of type `lab_test` or `supplier_quote`, as in the brief's own example (heavy metals missing → valid with changes). `not_valid` needs facts that rule the idea out, not missing data.

`decision`:

```
reasons:    [{finding, issue_ids, number_ids}]
changes:    [{type, action, issue_ids, number_ids}]     only for valid_with_changes
positions:  [{agent, stance: valid|valid_with_changes|not_valid, statement, number_ids}]   (no issues: the reasons list them)
type:       new_capability | lab_test | pilot_trial | supplier_quote | market_data
            | regulatory_step | label_change | redesign | internal_decision
            (new_capability: a process, machine, plant or qualification the company
            does not have today; the brief counts these first, see run-lifecycle.md)
```

Checks (D13):

- **Positions.** There is one position for every debate expert that had at least one successful debate turn.
- **Citations.** Code checks that references exist and excludes record issues from decision reasons and changes.
- **Coverage.** The reasons together cite every `infeasible` blocking issue (`not_valid`) or every standing blocking issue (`valid_with_changes`). The changes together cite every standing blocking issue, and only standing issues. `not_valid` and `valid` take no changes.
- **Wording.** Findings, actions and statements are plain: no verdict words, no ids or agent names in the text, no hedging, no quantity the text does not cite, a word limit (see [turn-layer.md](turn-layer.md#checking-a-reply)).

`state.verdict_method` is `chair` or `screen_fail`. `next_phase` keeps its shape: verdict → plan unless the label is `not_valid`. The `votes` step, `VoteIn`, `Vote` and `tally_votes` are removed.

## Caps

| Setting | Old default (ceiling) | New default (ceiling) |
|---|---|---|
| `max_turns_per_agent` (per phase) | 8 (15) | 15 (30); **the chair is exempt** (D8) |
| `max_request_depth` | 2 (3) | 2 (3) |
| `intake.max_turns` | 2 (80) | 2 (10) |
| `screen.max_turns` | 8 (80) | 8 (20) |
| `screen.parallel` | n/a | false |
| `debate.max_rounds` (passes) | 3 (5) | 3 (5) |
| `debate.max_turns` | 50 (80) | 150 (250) |
| `verdict.max_turns` | 2 (80) | 12 (20) (D18) |
| `plan.max_revisions` | 1 (2) | 1 (2) |
| `plan.max_turns` | 30 (80) | 100 (200) |

Phase caps count every turn, the chair's included. The chair moderates after every other turn, so it takes about half the turns of the debate and the plan. A per-agent cap on the chair would stop the phase before the experts' caps do, so the chair is bounded by the phase cap only (D8).

## Bootstrap changes

- **Speaking order.** `Roster.order: {screen: [...], debate: [...], plan: [...]}`. The creator returns it. `validate_roster` checks that each list holds exactly that phase's experts, once each (after pinned phases are applied).
- **Documents.** Every agent gets every document. `sources` keeps its syntax but now means "this agent's primary files" (`shared_sources` went with the guided pack on 16.12). The creator prompt says so, and it drops "agents do not get the whole pack".
- **System prompts.**
  - An **expert's** prompt states its scope, tells it to leave other areas alone, and does **not** name other agents or say that other experts exist. Its questions go to the chair.
  - The **chair's** prompt describes moderation, routing, and writing the verdict's reasons, changes and positions (code sets the label).
  - The **critic's** prompt says it sees every turn and names the agent behind each problem.
- **Context check.** Code reads `context_tokens` from the catalog and rejects a roster whose chair or critic model has less than 128K tokens.
- **Catalog `rules`.** Code rewrites the catalog rules that the new model contradicts. For example, "never send the full pack to every agent; roles pull docs via tools" becomes "every agent gets all documents once, in its first message".

## Caching

- **Sticky provider (D14).** OpenRouter routes later requests of one conversation to the provider that served the earlier ones, while that provider's cached reads are cheaper. Every request carries `session_id = <run_id>:<agent_id>`, so stickiness starts with the first call. The handoff suggested pinning a provider with `provider.order`, but OpenRouter's docs say a manual provider order **turns sticky routing off**, so we don't set it.
- **Anthropic models** (Haiku in the catalog) need explicit caching. The request gets the top-level `cache_control: {type: "ephemeral"}`, which moves the breakpoint forward as the pool grows. The TTL stays at the default 5 minutes until the first runs show whether experts wait longer than that between turns.
- **Measuring.** `Usage` gains `cached_tokens` and `cache_write_tokens` from `usage.prompt_tokens_details`. They are summed per turn and per run.
- **`response_format` per step.** The schema changes between steps (for example `openings` → `rounds` → `answer`). OpenRouter's docs say nothing on whether that breaks the cache. We will measure it in the first runs (cached tokens across a step change, per provider) and report it. If it does break the cache, the fix is one schema per role for the whole run.

## Persistence and the API

- **No resume.** The run state lives in memory. `state.json` is written once, at the end of the run or when it fails. It holds the turns, issues, ledger, questions, routing log and the pools. A pool is stored without its system prompt and first message (D4): `roster.json` has the system prompt, the documents are identified by `pack_id`, and `Pool.with_brief` records whether the first message included the brief, so code can rebuild it.
- **`GET /runs/{id}`** reads the live `RunState` from an in-memory registry on `app.state` while the run is going, and falls back to `state.json` once the run has finished.
- **Outputs.** The brief's four files: `verdict.json`, `plan.json`, `agent_log.jsonl` and `brief.md`, all built by code (see [run-lifecycle.md](run-lifecycle.md#outputs)). The bare-number guard covers both JSON files.

## Risks to watch in the first runs

- **Chair cost.** The chair's pool grows the fastest, because it receives every turn. If the creator puts the chair on Haiku (the catalog's "Moderator" mapping), its prompt will pass 100K tokens in the debate, where Haiku has a price surcharge. Caching offsets most of it. Measure.
- **Turn count and wall time.** The handoff estimates about 70–80 sequential turns and 10–15 minutes per run. The moderation turns are short, but each one re-reads a long pool. Measure.
- **Free models.** The decision model's `:free` endpoint may be rate limited; a failure only means the chair routes. A free endpoint's provider may also keep prompts. The dev and smoke catalogs already send the data to `:free` models, so this adds no new exposure.

## Changed while building

These details were settled in code and differ from, or add to, the first draft of this page:

- In the plan phase the chair also moderates after the critic's review, so it can assign the critic's issues before the revise step. The critic cannot be called mid-draft.
- If the decision model picks `chair`, the chair routes the question; code never routes to the chair by itself.
- `max_request_depth` now has a minimum of 1 (top-level questions are always allowed).
- A pool is stored without its system prompt as well as without its first message.
- A rejected `end_phase` is sent back to the chair with the reason. During a question chain `next` is not checked at all, because it is ignored.

After the first smoke runs (13.12), to cut wall time and retries:

- The debaters answer the chair's final question **at the same time**. These turns are independent (no agent sees the others' answers) and change no issue, so decision 1 (no agent speaks in parallel) is relaxed only where it changes nothing an agent sees. The screen checks can run concurrently too (`screen.parallel`), but that is off by default since 13.12: a screener can update issues, and concurrent replies are checked against a state the other may change.
- Code fixes slips whose intent is clear instead of rejecting them (`normalize_message`, see [turn-layer.md](turn-layer.md#checking-a-reply)): an expert's `resolved` on an issue it did not open becomes `answered`; the critic's issue aimed at the chair is left unassigned; the chair's `call_critic` when the critic cannot be called becomes `continue`. An update that keeps an issue's status is applied as a note.
- In the critic's schema `against_agent` is an enum of the roster's experts and the critic. The roster is fixed for a run, so the schema stays the same between turns. The chair's `next` keeps all four actions in its schema: the allowed set changes every turn, and a changing `response_format` may break the prompt cache.
- Each model call has a 180 s deadline; a broken (non-JSON) reply is asked again from the clean messages; the token floors went up to 4000, 8000 and 12000.

After the analysis of the new-model runs (13.12): P01, sample A and sample B all came out `conditional` with reasons that began "Not valid on current evidence…", bookkeeping issues leaked into the conditions, and P02, almost the same case as P01, got `not_valid` on data gaps alone. The outputs also did not have the brief's format. So:

- The labels are the brief's (`valid_with_changes` replaces `conditional`), and code sets the label from the issue list; the chair no longer chooses it. A new status, `infeasible`, carries "no change can fix this", backed by facts.
- Issues are `about: idea` or `about: record`; record issues do not affect the label.
- The chair writes typed reasons and changes that must cover the standing issues, and every text that reaches the outputs passes wording checks ([run/lint.py](../src/tai/run/lint.py)).
- The plan is the brief's fields, each owned by one planner (`phases.plan.owners`); code assembles it. The chair writes only the summary.
- Code writes `agent_log.jsonl` and `brief.md`, numbers carry `how`, `why` or `what_would_resolve_it` by kind, a fact must name a document (or `prompt`), and a deliverable run writes `outputs/<input_id>/`.

## Defaults added by this page

These were not discussed with the user. They are applied unless the user objects.

| # | Default | Why |
|---|---|---|
| D6 | Messages to an agent wait in an inbox and are delivered in its next turn's user message | Keeps user/assistant alternation; the pool changes only when the agent speaks |
| D7 | The critic's final opinion also serves as its end-of-debate review | Two critic turns in a row would repeat each other |
| D8 | The chair has no per-agent turn cap; the phase cap bounds it | It moderates after every turn, so a per-agent cap would end phases early |
| D9 | Who may set each issue status (table above) | Keeps the issue list honest without a separate review step |
| D10 | One question per agent per pass; the continuation turn cannot ask again | Stops question loops from eating the turn budget |
| D11 | Code removes other agents' ids from text it inserts for experts and rejects chair notes to experts that name another agent | Decision 4: experts know only the chair |
| D12 | No moderation in screen; the critic always reviews the screen at its end | The screen is a cheap gate; decision 11 calls the critic at the end of every phase |
| D13 | Code sets the label from the issue list; the chair's reasons and changes must cover the standing issues; one position per debater | The same record always gives the same verdict, and the texts cannot contradict it |
| D14 | Sticky routing with `session_id` instead of a pinned provider order | OpenRouter: a manual provider order turns sticky routing off |
| D15 | The router is set by `TAI_ROUTER_MODEL` (default `perplexity/pplx-decider-v1.3:free`) and `TAI_ROUTER_THRESHOLD` (0.6), and sees only the question and role texts | The user confirmed the model is on OpenRouter |
| D16 | `pack.yaml` is not among the documents agents get | It names every role, and experts must not know the other agents. Moot since 16.12: `pack.yaml` was removed, and the team notes that replace it go to the creator only |
| D17 | In the debate, `end_phase` is rejected until every non-skipped debater has spoken once | Every debater gives an opening |
| D18 | `verdict.max_turns` 12 (ceiling 20); intake and screen get their own ceilings (10, 20) | The verdict phase now has up to 1 + 1 + N + 1 turns |
