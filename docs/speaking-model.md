# The speaking model: sequential and led by the chair

This page holds the design of a run and the reasons for it. [run-lifecycle.md](run-lifecycle.md) and [turn-layer.md](turn-layer.md) describe the code that implements it.

The user's decisions 1–24 and defaults D1–D5, and the list of what changed while the model was built, are in [history/1312-design.md](history/1312-design.md). The defaults D6–D18 below were chosen while writing this design; they are listed under [Defaults](#defaults) so the user can object to any of them.

## In one paragraph

Code runs the phases (`intake → screen → debate → verdict → plan`). Inside a phase, agents speak **one at a time**, in an order the agent creator fixed at bootstrap. The chair opens each phase with a separate note for every agent. After every expert or critic turn the chair takes a short **moderation turn**: it tells each agent what it needs to know, assigns new issues, routes a question if there is one, and chooses what happens next. Experts know only the chair. Each agent has its own **message pool** that only grows: the documents once at the start, then one user message and one reply per turn. The critic and the chair see every turn. **Code sets the verdict label from the issue list**; the chair writes the reasons, the changes and every expert's final position around it.

## Who knows what

| Agent | Knows the roster | What its pool receives |
|---|---|---|
| expert | no; it knows only the chair | the documents, its own turns, what the chair sends it, answers to its questions, and the numbers and other areas' issues recorded since its last turn |
| critic | yes | the documents, the roster, its own turns, **every other agent's turn** (the chair's included) |
| chair | yes | the documents, the roster, its own turns, **every other agent's turn** |

Code removes other agents' ids from every piece of text it puts into an expert's message: issue texts, number labels and sources, and the chair's notes (D11).

## Message pools

An agent's pool is a list of chat messages, kept in memory for the whole run.

```
[0] system     the agent's system prompt from the roster
[1] user       first message: documents, rules, primary files, prompt, brief
[2] user       turn input        ┐
[3] assistant  applied reply     ┘ one pair per accepted turn
...
```

- **It only grows.** No message is ever edited, trimmed or reordered, so every call's prompt starts with the previous call's prompt and the provider's prompt cache stays valid. A test checks after every turn that the old pool is an exact prefix of the new one.
- **The first message** is built at the agent's first turn: every document of the run (environment and attachments), the shared rules, the agent's primary files, the team (chair and critic only), the prompt, and the brief if intake has finished. The documents come first, so the cached prefix (system prompt + documents) is the same for this agent in every run that uses the same roster. "Stay in your area" is in each system prompt, not in the shared rules, so it never mentions other agents. Experts and the critic first speak after intake, so their first message always holds the brief; the chair has it in its pool as its own reply. Exact sections: [turn-layer.md](turn-layer.md#pools-and-the-turn-message).
- **The inbox (D6).** Everything sent to an agent between two of its turns is queued and delivered in the user message of its next turn: chair notes, answers to its questions, and, for the chair and critic, other agents' turns. The pool keeps strict user/assistant alternation, which every provider accepts, and changes only when the agent itself speaks.
- **The stored reply is the applied reply,** with ledger ids (`t012.n1`) and issue ids (`I4`) instead of the local `n1`, so the agent's later turns cite correctly. It is stored as compact JSON.
- **Retries never touch the pool.** A rejected attempt is retried on a temporary copy: pool + turn input + bad reply + the list of problems. Only the accepted reply is appended, as one pair. Rejected replies stay in `TurnRecord.rejected` for the audit.

### The per-turn message

Each turn's user message gives the task, then the agent's inbox: the chair's notes, with the issues and numbers they cite rendered by code word for word from the state (so the chair cannot alter a number or drop its source); answers to its questions; for experts, its own issue changes and the numbers and other areas' issues recorded since its last turn, so it cites them instead of recording them again; for the chair and the critic, every other agent's turn in compact form. Experts get a phase text that names no other agents. The exact layout: [turn-layer.md](turn-layer.md#pools-and-the-turn-message).

## Flow per phase

```
intake:  chair normalize
screen:  chair open
         -> screeners' checks, in creator order (concurrently only if screen.parallel is set; it is off)
         -> code opens one issue per failed or unknown check
         -> critic review (always): confirm or reject each fail that would stop the idea; merge duplicates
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
         else:     critic final opinion (settles issues, merges duplicates)
                   -> chair final question (optional)
                   -> debate experts answer it, at the same time (independent answers)
                   -> code sets the label from the issue list -> chair writes reasons, changes, positions

plan:    (skipped when the label is not_valid)
         chair open
         -> planners draft their plan fields in creator order, each turn followed by chair moderation
            (questions as in debate; the critic cannot be called while drafting, because its review comes next)
         -> critic review of all drafts -> chair moderation (assigns the critic's issues)
         -> revise: only planners with open plan-phase issues against them, in order, with moderation
         -> critic re-review of the revised sections
         -> chair writes the summary; code assembles plan.json from the planners' fields
```

Notes on the flow:

- **No moderation in screen (D12).** The screen is a cheap gate: screeners check in the creator's order, then the critic reviews. A screener fails only on a `fail` check that cites a fact or inference and that it marks as stopping the idea; the critic confirms such a fail only when no change the company controls would meet it. Any other fail stays a blocking issue for the debate. The critic always runs at the end of the screen (decision 11: code calls it at the end of every phase), and it may open issues on passes, which carry into the debate. Details: [run-lifecycle.md](run-lifecycle.md#screen).
- **Concurrency.** Only the debaters' answers to the chair's final question run at the same time: they are independent and change no issue, so decision 1 (no agent speaks in parallel) is relaxed only where it changes nothing an agent sees. `screen.parallel` exists but is off: a screener's reply is checked against a state another screener may change.
- **The critic's final opinion is its end-of-debate call (D7).** One critic turn updates issue statuses and recommends a label; two critic turns in a row would repeat each other.
- **`end_phase`** is accepted only when no blocking issue has status `open`. In the debate it is also rejected until every debater who was not skipped has spoken at least once (D17). A rejected `end_phase` goes back to the chair with the reason. A reached cap ends the phase whatever the chair says.
- **`next` is applied only when no question is pending.** During a question chain, `next` is ignored (not checked) and logged.
- **In the plan phase,** `end_phase` during drafting means "stop drafting" and moves on to the critic review. The chair also moderates after the critic's review, so it can assign the critic's issues before `revise`. The later plan steps are fixed.
- **Room for closing turns.** Code stops the open-ended part of a phase early enough that the closing turns (the plan's critic review, re-review and assemble) still fit under the phase cap.

## The chair's turns

The chair's steps have a reduced envelope: `summary` plus the payload. There are no `numbers` (except at intake, for the figures in the prompt), no `claims` and no `issues_opened`, because the chair adds no facts. A chair turn that still fails after the retries fails the run (`RunFailed`, decision 21), with `state.json` written.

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

Code rejects, and the chair retries: a note or assignment to a non-member (or a note to the chair itself); a note to an expert that contains another agent's id; a missing or invalid `route` when a question waits (the target is a member other than the asker, with turns left, or `"chair"` with `answer` text); `skip_agent` on the critic or on an expert that has not spoken in the phase; a premature `end_phase`; an unknown issue or number id.

Slips with a clear intent are fixed instead of rejected: a `call_critic` when the critic cannot be called becomes `continue` (see [checks.md](checks.md)). The chair's `next` keeps all four actions in its schema even though the allowed set changes every turn, because a changing `response_format` may break the prompt cache.

## Questions

- An expert or critic turn may set `ask_chair: str | null`, one question per turn.
- **One question per agent per pass (D10).** The asker's continuation turn has no `ask_chair`, so a question cannot loop.
- **Routing.** If the decision model is configured, code asks it first. The options are the phase members other than: the asker; agents waiting for an answer higher up the same question chain; and agents with no turns left. `chair` (the chair answers itself) is added as an option. If the model picks an agent with a top probability of at least the threshold, code routes there and tells the chair in its next moderation turn. If it picks `chair`, or is below the threshold, or fails or refuses, the chair's moderation turn sets `route`, and the model's note is shown to the chair. Code never routes to the chair by itself. Either way code checks the target.
- **The answer** is an `answer` turn by the target. Its text goes to the asker word for word, as a message from the chair (D3). If the target fails or is out of turns, the asker is told that no answer is available, and why.
- **Nesting.** The target may itself ask the chair once (depth 2, the default `max_request_depth`; its minimum is 1, so top-level questions are always allowed). At the cap, its schema has no `ask_chair`.
- **The log.** Every question is logged in `state.questions`: id, asker, target, depth, the candidates and probabilities if the decision model was asked, who chose (`decider`, `chair` or `fallback`), the answer turn, and status.

### The decision model

- **Call.** Through OpenRouter, never directly: `POST https://openrouter.ai/api/alpha/decisions` with `model`, `state` and `questions`. One question of `type: "choice"` is asked, whose `criteria` map each candidate id to that agent's `role` text from the roster, plus `chair` → "procedural or scope question the chair can answer without new facts". The answer carries `choice`, `probabilities` (they sum to 1) and `confidence`. A `refusal` answer counts as no answer.
- **Configuration (D15).** `TAI_ROUTER_MODEL` sets the model (default `perplexity/pplx-decider-v1.3:free`; `off` disables routing by the model). `TAI_ROUTER_THRESHOLD` sets the threshold (default 0.6).
- **What it sees.** Only the question and the candidates' role texts, with no documents. It routes and nothing else: it never touches an issue status or the verdict.
- **Interface.** An optional `DecisionModel` next to `ChatModel` in the inference layer. The `:free` endpoint may be rate limited; a failure only means the chair routes.

## Issues

| Status | Meaning | Who may set it |
|---|---|---|
| `open` | raised, not yet addressed | set when an issue is opened; the critic may set it again on an `answered`, `data_gap` or `infeasible` issue (reopen) |
| `answered` | addressed with evidence, not yet accepted | any expert |
| `resolved` | the answer is accepted | the critic, or the agent that opened the issue |
| `data_gap` | cannot be settled with the data in the documents | any agent, the chair included, with a note on what data would settle it and the `missing` number it lacks (a problem the figures already show is not a gap) |
| `infeasible` | the cited facts show that no change, test or redesign can fix it | any expert or the critic, on a blocking issue about the idea, with at least one `fact` number; not after the critic's final review |
| `duplicate` | merged into another issue that states the same finding | code only, from the critic's `duplicates` |

Every issue is also `about: idea` (the product idea) or `about: record` (how the team wrote something down: a miscited, duplicated or mislabelled number). Record issues are minor and do not affect the label.

- **Updates.** `issue_updates: [{issue_id, status, note, number_ids}]`. Code checks the "who may set it" column (D9). An expert cannot change an issue that is already `resolved`, and the critic does not set `answered`. Each issue records the `phase` it was opened in. The full rules: [checks.md](checks.md).
- **Assignment.** Experts cannot set `against_agent` (they know no other agents). The critic may set it, and the chair assigns it in moderation. The moderation prompt lists the unassigned issues opened since the chair's last turn, so an issue about the idea in general is not repeated in every moderation turn.
- **Blocking.** Only blocking issues with status `open` block `end_phase`. The verdict is set from the issue list (see below).

## The verdict

| Step | Agent | Payload |
|---|---|---|
| `critic_final` | critic | `final_opinion: {label, reasons: [{text, issue_ids, number_ids}]}` and `duplicates`; first it settles every `answered` and `infeasible` issue |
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

A missing test or quote that decides an issue is a change of type `lab_test` or `supplier_quote`, as in the brief's own example (heavy metals missing → valid with changes). `not_valid` needs facts that rule the idea out, not missing data. There are no votes.

`decision`:

```
reasons:    [{finding, issue_ids, number_ids}]
changes:    [{type, action, issue_ids, number_ids}]     only for valid_with_changes
positions:  [{agent, stance: valid|valid_with_changes|not_valid, statement, number_ids}]   (no issues: the reasons list them)
type:       new_capability | lab_test | pilot_trial | supplier_quote | market_data
            | regulatory_step | label_change | redesign | internal_decision
```

`new_capability` is a process, machine, plant or qualification the company does not have today. It does not change the label (user decision 15.12); `brief.md` counts these first in its line on how far the company is from making the product (see [outputs.md](outputs.md)).

Checks (D13):

- **Positions.** One position for every debate expert that had at least one successful debate turn.
- **Citations.** References exist; record issues are excluded from reasons and changes.
- **Coverage.** The reasons together cite every `infeasible` blocking issue (`not_valid`) or every standing blocking issue (`valid_with_changes`). The changes together cite every standing blocking issue, and only standing issues. `not_valid` and `valid` take no changes.
- **Wording.** Findings, actions and statements are plain: no verdict words, no ids or agent names in the text, no hedging, no quantity the text does not cite, a word limit (see [checks.md](checks.md)).

`state.verdict_method` is `chair` or `screen_fail`. The next phase is `plan` unless the label is `not_valid`.

## Caps and bootstrap

- **Caps** are code defaults within hard ceilings (`PhaseSettings`; table in [run-lifecycle.md](run-lifecycle.md#caps)). The chair has no per-agent cap (D8): it moderates after every other turn, so it takes about half the turns of the debate and the plan, and the phase cap bounds it instead.
- **Bootstrap** gives each phase's speaking `order`; an expert's system prompt states its scope and never names other agents (see [bootstrap.md](bootstrap.md)).

## Caching

- **Sticky provider (D14).** OpenRouter routes later requests of one conversation to the provider that served the earlier ones, while that provider's cached reads are cheaper. Every request carries `session_id = <run_id>:<agent_id>`, so stickiness starts with the first call. A manual provider order (`provider.order`) **turns sticky routing off**, so it is never set.
- **Anthropic models** need explicit caching. The request gets the top-level `cache_control: {type: "ephemeral"}`, which moves the breakpoint forward as the pool grows. The TTL stays at the default 5 minutes.
- **Measuring.** `Usage` carries `cached_tokens` and `cache_write_tokens`, summed per turn and per run.
- **`response_format` per step.** The schema changes between steps (for example `openings` → `rounds` → `answer`). Whether that breaks the cache is not yet measured on a paid profile; if it does, the fix is one schema per role for the whole run. Schemas that stay fixed for the run (the critic's `against_agent` enum, each planner's section) already avoid it.
- The chair's pool grows fastest (past 100K tokens in a long debate); caching offsets most of it.

## Persistence

No resume: the run state lives in memory, and `state.json` is written once, at the end of the run or when it fails; `turns.jsonl` gets each finished turn as the run goes. A pool is stored without its system prompt and first message (D4): `roster.json` has the system prompt, the documents are identified by `pack_id`, and `Pool.with_brief` records whether the first message included the brief, so code can rebuild it. `GET /runs/{id}` reads a live run from memory and a finished one from `state.json`. The four output files are built by code (see [outputs.md](outputs.md)).

## Defaults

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
| D16 | No team configuration reaches the agents; the team notes go to the creator only | Experts must not know the other agents |
| D17 | In the debate, `end_phase` is rejected until every non-skipped debater has spoken once | Every debater gives an opening |
| D18 | `verdict.max_turns` 12 (ceiling 20); intake and screen get their own ceilings (10, 20) | The verdict phase has up to 1 + 1 + N + 1 turns |
