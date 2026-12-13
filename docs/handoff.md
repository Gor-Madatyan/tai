# Handoff: build the orchestrator loop and the output writers

Status as of 13.12.2026, at commit `a7070a6`. Deadline 16.12; we aim for 15.12.

Before you start, read [CLAUDE.md](../CLAUDE.md) for the hard rules and the [README](../README.md) for the API and pack format. The previous handoff, which describes phases, bootstrap and the turn layer in detail, is in git history at `a7070a6:docs/handoff.md`.

## Where things stand

| Layer | State | Code |
|---|---|---|
| Phases: structure, transitions, vote tally, caps | done | [orchestrator/phases.py](../src/tai/orchestrator/phases.py) |
| Bootstrap: creator, roster, phase tags, sources | done | [bootstrap/](../src/tai/bootstrap/) |
| Turn layer: message schema, run state, turn runner | done | [run/](../src/tai/run/) |
| Phase runners and orchestrator loop | **not started** | — |
| Dispatch of requests between agents (`needs`) | queued in state, **never run** | — |
| `verdict.json` and `plan.json` writers | **not started** | — |
| Run entry point (`POST /runs` or a CLI) | **not started** | — |
| Tests | **none** | — |

Single turns work live. On **Idea C** (the trap), intake, both screeners and the critic's confirm step each succeeded on the first attempt.
- Both screeners failed the idea on Fe₂O₃ ~4.5 % (grey-beige colour) against "snow-white is a must".
- The critic confirmed both fails.
- Every number came back labelled with kind and source.

What's missing is the code that runs those turns in order and writes the outputs.

## What you build on

### Run one turn

```python
from tai.run import run_turn, RunState, CapReached, TurnFailed

record = await run_turn(
    provider, pack, state, run_dir,
    agent_id, PhaseId.SCREEN, "checks",
    request_id=None,  # set this with step="answer" to answer a queued request
    extra=None,       # text added to the task, e.g. "The verdict computed from the votes is not_valid."
)
# record.message is the reply after it was applied: number ids are already ledger ids (t002.n1),
# and issues opened in this turn have ids (I3).
```

- **Before the model call:** `run_turn` raises `CapReached` if the phase or the agent has no turns left. It raises `KeyError` for an unknown agent or step.
- **On failure:** after 3 bad attempts it records the turn as failed and raises `TurnFailed` (`.record` holds the record).
- **Caps:** every turn counts against them, failed ones included.
- **Saving:** the state is written to `run_dir/state.json` after every turn.

### Read the state ([state.py](../src/tai/run/state.py))

**`RunState` fields:**
- `brief`: set by intake.
- `numbers`: ledger id → `LedgerNumber {value, unit, kind, source, by_agent, turn}`.
- `issues`: a list of `Issue`.
- `requests`: a list of `AgentRequest`.
- `turns`: a list of `TurnRecord`.
- `turn_counts`.

**Helpers:**
- `open_issues(severity=None)`
- `issue(id)`
- `queued_requests(phase)`
- `request(id)`
- `phase_turns(phase)`
- `agent_turns(phase, agent)`

### Step names and payloads ([schema.py](../src/tai/run/schema.py))

`STEPS` lists every (phase, step, role) with its task text. A turn's payload sits in its message under the key shown here.

| Phase | Step | Who | Payload key and shape |
|---|---|---|---|
| intake | `normalize` | chair | `brief` (product, markets, requirements, `number_ids`, contradictions, gaps, …) |
| screen | `checks` | each screener | `screen_check: {result: pass\|fail, checks: [{constraint, status, evidence, number_ids}]}` |
| screen | `critic_confirm` | critic | `fail_reviews: [{agent, confirmed, reason}]` |
| debate | `openings`, `rounds` | experts | `position: {leaning, reasoning}` |
| debate | `openings`, `rounds` | critic | none (issues only) |
| debate | `votes` | experts | `vote: {label, blocking_issues, reason}` |
| verdict | `explain` | chair | `explanation: {reasons: [Claim], conditions: [Claim], open_questions}` |
| plan | `drafts`, `revise` | experts | `section: {title, objective, steps: [Claim], open_points}` |
| plan | `critic_review` | critic | none (issues only) |
| plan | `assemble` | chair | `plan: {summary, section_order: [agent ids], milestones: [Claim], open_points}` |
| any phase | `answer` | expert or critic | `answer: {request_id, text}` |

A `Claim` is `{text, number_ids}`. Every reply also has the envelope fields: `summary`, `claims`, `numbers`, `issues_opened`, `issues_resolved` and `needs` (where the step allows questions).

### Phase helpers ([phases.py](../src/tai/orchestrator/phases.py))

- `PHASE_BY_ID[phase].steps`
- `pack.roster.members(phase)`: who takes part in a phase.
- `next_phase(current, screen_failed=, verdict=)`
- `Vote(agent, label, blocking_issues)` and `tally_votes(votes)`
- `pack.phases`: a `PhaseSettings`, with `max_rounds`, `max_revisions`, `max_request_depth` and the turn caps.

## To do, in order

### 1. Orchestrator loop and phase runners

Put them in a new `src/tai/run/orchestrator.py`. Write an `async def run_idea(provider, pack, idea, idea_source, run_dir) -> RunState` that loops `phase = next_phase(...)` until it returns `None`. Its "experts" are the members of the phase other than chair and critic.

- **intake:** the chair runs `normalize`.
- **screen:**
  1. Each screening expert runs `checks`.
  2. If any `screen_check.result == "fail"`, the critic runs `critic_confirm`.
  3. `screen_failed` is true if any `fail_reviews[].confirmed` is true.
- **debate:**
  1. Openings: each expert, then the critic.
  2. Rounds, up to `max_rounds`, while `open_issues("blocking")` is not empty: each expert, then the critic.
  3. Votes: each expert runs `votes`.
  4. Turn each `msg["vote"]` into a `Vote` and call `tally_votes`.
- **verdict:**
  - After a screen fail, the label is `not_valid` and no tally is needed.
  - Otherwise the label is the tally result.
  - In both cases the chair runs `explain` with `extra=` stating the label and, after a screen fail, the confirmed fails.
- **plan:**
  1. Each planner runs `drafts`.
  2. The critic runs `critic_review`.
  3. Planners with open issues against them run `revise`, for up to `max_revisions` rounds.
  4. The chair runs `assemble`.
- **Order within a step:** follow roster order. To speed things up, run independent expert turns in one step concurrently. The state is not thread-safe, but asyncio is single-threaded, so this is fine as long as `apply_turn` stays synchronous. Turn numbers come from `len(state.turns)` at the start of each turn, so two concurrent turns get the same `n`. If you run turns concurrently, take turn numbers from a counter instead.
- **`CapReached` or `TurnFailed` inside a step:** log it in the state, skip that agent and continue. Fail the whole run only if the phase can no longer produce what it must:
  - intake has no brief;
  - debate has no votes at all;
  - verdict has no explanation.

### 2. Dispatch requests between agents

After each step, run every request in `state.queued_requests(phase)` as `run_turn(..., to_agent, phase, "answer", request_id=r.id)`. Answers can queue new requests; the state already drops any deeper than `max_request_depth`. On `CapReached`, set the request's status to `dropped` and give the reason. The current rule allows any agent except the chair and the asker to be asked, even one outside the phase. Keep that rule unless it causes trouble.

### 3. Output writers

**`verdict.json`** (always written) contains:
- the label;
- how it was reached (`screen_fail` or `tally`);
- the votes;
- the explanation's reasons and conditions;
- open questions;
- open blocking issues.

**`plan.json`** (only when there is a plan): the chair's outline, with the sections it lists in `section_order`, taken from each expert's latest `section`.

Rules for both files:
- **Numbers:** replace every `number_ids` list with the full `{id, label, value, unit, kind, source}` from the ledger.
- **No bare numbers:** before writing, walk the output and fail the run if a JSON number appears anywhere outside one of those number objects. This is the hard rule in CLAUDE.md, so it is enforced in code.
- **Where they go:** real runs write to `outputs/<run_id>/`. Never hand-edit those files; if an output is wrong, fix the system and run again. Dev runs go to `outputs/dev/`, which is gitignored.

### 4. Entry point

- Add `--full` to [scripts/run_turn.py](../scripts/run_turn.py), or write a new `scripts/run_idea.py` that calls `run_idea`.
- Then add `POST /runs` with a body `{idea, idea_source?}`.
  - A run takes a reference to `app.state.pack` when it starts, so a later push cannot change a run in flight.
  - A run takes minutes, so return a `run_id` and serve `GET /runs/{id}` from `state.json`.

### 5. Acceptance

1. **Idea C:** the run stops after screen with a `not_valid` `verdict.json` whose reasons cite `t00x.n1` (Fe₂O₃, a fact from `data/02_raw_material.md`). No debate and no plan.
2. **Ideas A and B:** end to end with the smoke profile.
3. **All 9 profiles:** `--idea P01` … `P09`.
4. **Dev or prod profile:** bootstrap again with `AGENT_MODEL_PROFILE=dev` (or prod) and rerun steps 1–3 for real-quality outputs. Commit those `outputs/<run_id>/` folders as the deliverable.

Cheap wins, if there is time:
- a `tests/` directory with a fake provider (the offline checks from 13.12 can be rebuilt quickly);
- a lighter view of earlier turns in long debates.

## How to run

```bash
set -a; source .env; set +a    # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE=smoke

# Bootstrap once and save the roster, then reuse it to skip the ~40 s bootstrap
uv run python scripts/run_turn.py domain_packs/bentonite --data data --save-roster /tmp/roster.json --idea sample:C
uv run python scripts/run_turn.py domain_packs/bentonite --data data --roster /tmp/roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks

# Server
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_pack.py domain_packs/bentonite --data data
```

`--idea` takes `sample:A|B|C`, `P01`…`P09`, `@file` or plain text. Under zsh, unquoted `$VAR` command strings don't split into words, so use a bash script or arrays when you loop over turns.

## Gotchas

- **Strict schemas are not enforced by every model.** The free smoke model has left out required fields; it kept dropping the issue `title`, so `IssueIn` now fills it in. Expect more of this. Repair cosmetic fields in code and reject substantive ones; each rejected reply is kept in `TurnRecord.rejected` so you can see what was sent.
- **Rosters are not reproducible.** The seed is not honoured and the server keeps the roster in memory only, by design. `--roster` is a dev convenience for the scripts only. A roster saved before 13.12 has prompts written from the old "pull documents through tools" wording, so bootstrap again for real runs.
- **Prompt size.** Every turn includes the agent's documents plus all earlier turns. `market_pricing` gets `competitor_products.csv`, which is 64 KB. That is fine for the 1M-context smoke model, but check context limits before switching profiles.
- **Data rules.** `data/` is confidential and gitignored. It may be sent to the LLM API, but must not be put anywhere else public. Never contact the companies or suppliers named in it. Dev run state includes idea text and data excerpts, which is why `outputs/dev/` is gitignored.
- **LLM gateway.** All LLM calls go through OpenRouter. Do not use the Anthropic SDK.
