# Handoff: deliverable runs and verdict quality

Status as of 13.12.2026. Deadline 16.12; we aim for 15.12.

Before you start, read [CLAUDE.md](../CLAUDE.md) for the hard rules and the [README](../README.md) for the API, the run commands and the pack format. For how the system works and the measured behaviour of the runs, see the [docs index](README.md). Earlier handoffs are in git history (`a7070a6:docs/handoff.md` covers phases, bootstrap and the turn layer in detail).

## Where things stand

| Layer | State | Code |
|---|---|---|
| Phases, bootstrap, turn layer | done | [orchestrator/](../src/tai/orchestrator/), [bootstrap/](../src/tai/bootstrap/), [run/](../src/tai/run/) |
| Orchestrator loop and phase runners | done | [run/orchestrator.py](../src/tai/run/orchestrator.py) |
| Dispatch of requests between agents (`needs`) | done | same file, `_Run.dispatch` |
| `verdict.json` and `plan.json` writers, bare-number guard | done | [run/outputs.py](../src/tai/run/outputs.py) |
| CLI and `POST /runs`, `GET /runs/{id}` | done | [scripts/run_idea.py](../scripts/run_idea.py), [api/runs.py](../src/tai/api/runs.py) |
| Offline tests (fake provider) | done, 7 tests | [tests/test_orchestrator.py](../tests/test_orchestrator.py) |
| Deliverable runs (dev or prod profile, `outputs/<run_id>/`) | **not started** | — |

Smoke acceptance (free model, one roster for all runs) passed. Every run finished, with no failed or skipped turns:

| Idea | Verdict | How | Turns |
|---|---|---|---|
| C (the trap) | not_valid | screen fail on Fe₂O₃ `t002.n1` (4.5 %, fact) | 5 |
| P02 | not_valid | screen fail | 5 |
| P01 | not_valid | tally: 2 sourced not_valid vetoes | 39 |
| A, B, P03–P09 | conditional | tally, every vote conditional | 47–55 |

A full run takes about 4.5 minutes and 1.3–2.1M tokens; the largest single prompt was 86K tokens.

## Fixed in this round

- **The real cause of the missing issue `title`.** `strict_json_schema` dropped every key named `title`, including *properties* called `title`, so the schema sent to the model had no `title` field (and `additionalProperties: false` forbade adding one). The model was obeying the schema. This would also have failed every plan `Section`. Property names are now kept; `IssueIn.fill_title` stays as a safety net.
- **Turn numbers under concurrency.** Numbers came from `len(state.turns)`, so concurrent turns would share `n` and overwrite each other's ledger ids (`t004.n1`) silently. `RunState.start_turn()` now hands them out.
- **Resolve races.** Two concurrent turns resolving the same issue no longer get the second reply rejected; resolving an already-resolved issue is a no-op.
- **Inference errors.** `run_turn` caught only `InferenceResponseError`; a rate limit or 5xx still failing after retries crashed the run. Every `InferenceError` except auth now counts as a failed attempt.
- **`needs` to `chair`.** Agents kept asking the chair; the field description now says who may be asked.

## To do, in order

### 1. Decide what `conditional` means (needs a human call)

9 of 12 smoke runs are `conditional`, each with 10–16 blocking issues still open, and every expert voted conditional. Agents mark missing data (no prices, no lab tests) as blocking, the debate never closes those, and the experts then vote "conditional on getting the data". That is defensible, since the data pack is incomplete on purpose, but it means the verdict barely separates ideas. Options, cheapest first:
- Tighten the step texts: `blocking` only for a problem that more data cannot fix; missing data is `minor` plus a `missing` number. Votes: conditional only when the conditions are concrete and reachable.
- Rerun on the dev profile first. The smoke model may be the cause.
- Change the tally (for example, unresolved blocking issues count against conditional). This changes code rules in `tally_votes`, so agree it first.

### 2. Deliverable runs

1. Bootstrap once with `AGENT_MODEL_PROFILE=dev` (or prod). Check context limits first: prompts reach about 90K tokens late in a run.
2. Run Ideas A, B, C and P01–P09 with `--out outputs`. Each run saves the `roster.json` it used.
3. **Before committing `outputs/<run_id>/`**, decide what goes in. `state.json` holds the idea text, the agents' quotes from `data/` and the rejected raw replies. `data/` must never be made public (CLAUDE.md). The safe default is to commit `verdict.json`, `plan.json` and `roster.json` only, and to check whether the repo will be public.

### 3. Cheap wins, if there is time

- A lighter view of earlier turns. Every turn includes every earlier turn in full, which is most of the 1.3–2.1M tokens per run. Showing the last round in full and only summaries before that would cut cost and time on paid profiles.
- The critic does not review revised plan sections. Add a second `critic_review` after `revise` if plans come out weak.

## How to run

```bash
set -a; source .env; set +a    # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE

uv run pytest                  # offline, no API calls
uv run python scripts/run_idea.py domain_packs/bentonite --data data --save-roster /tmp/roster.json --idea sample:C
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster /tmp/roster.json --idea P01

# Server: runs go to TAI_RUNS_DIR (default outputs/dev)
uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_pack.py domain_packs/bentonite --data data
curl -X POST localhost:8000/runs -H 'content-type: application/json' -d '{"idea": "...", "idea_source": "note"}'
```

## Gotchas

- **Strict schemas are not enforced by every model.** Fill in cosmetic fields in code and reject substantive ones. Each rejected reply is kept in `TurnRecord.rejected`.
- **Rosters are not reproducible.** Keep the `roster.json` of the runs you deliver; the script writes it into each run directory.
- **Concurrency.** Expert turns in one step run concurrently on one asyncio loop. Keep `apply_turn` and `check_message` synchronous (no `await` between checking and applying a reply), or concurrent turns can apply conflicting changes.
- **Data rules.** `data/` is confidential and gitignored. It may be sent to the LLM API only. Never contact the companies or suppliers named in it.
- **LLM gateway.** All LLM calls go through OpenRouter. Do not use the Anthropic SDK.
