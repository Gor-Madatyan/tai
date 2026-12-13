# tai: documentation

tai is a small engine that runs a team of LLM agents over one product idea and writes a verdict (`valid`, `conditional` or `not_valid`) and, unless the idea is `not_valid`, a build plan. The engine is generic. Domain knowledge lives in a *domain pack* ([domain_packs/bentonite/](../domain_packs/bentonite/)) plus the confidential data pack (`data/`, gitignored). Code runs the process as a fixed state machine. LLMs only fill in structured messages, and code checks those messages and folds them into a shared run state.

These pages describe the system **as of commit `4db158a` (13.12.2026)**. They explain how the code works and why, and what the existing runs in `outputs/dev/` show about its behaviour. The API reference stays in the root [README](../README.md). Status, the decided next change (a sequential, chair-led speaking model, not yet implemented; its design is in [speaking-model.md](speaking-model.md)) and to-do items stay in [handoff.md](handoff.md).

## Reading order

| # | Page | What you get from it |
|---|------|----------------------|
| 1 | [architecture.md](architecture.md) | Packages, what depends on what, the main objects, and the end-to-end data flow from pushing a pack to writing `verdict.json` |
| 2 | [bootstrap.md](bootstrap.md) | How the agent team is designed: pack, `team:` hints, model catalog, the creator call and its validation |
| 3 | [run-lifecycle.md](run-lifecycle.md) | What the orchestrator does in each phase, step by step: concurrency, `needs` dispatch, caps, failures, the verdict rule and the outputs |
| 4 | [turn-layer.md](turn-layer.md) | One turn in detail: the prompt an agent sees, the JSON schema it must fill, how a reply is checked, retried and applied, and the number ledger, issues and requests |
| 5 | [current-state.md](current-state.md) | Measured behaviour from the 12 smoke runs: verdicts, turns, tokens, prompt growth, a prompt broken down by section, and quality observations |
| 6 | [harness-optimization.md](harness-optimization.md) | Where the cost and quality levers are, ranked, each with evidence and the code to change. Also lists the known gaps between the docs, the config and the code |
| 7 | [speaking-model.md](speaking-model.md) | The design of the next change, not built yet: sequential turns led by the chair, a message pool per agent, question routing, and the chair's verdict |

Then read the code in the same order the pages follow:

1. [orchestrator/phases.py](../src/tai/orchestrator/phases.py): the phase table, transitions, the tally and the caps (no LLM calls)
2. [bootstrap/](../src/tai/bootstrap/): `roster.py`, then `creator.py`, then `pack.py`
3. [run/schema.py](../src/tai/run/schema.py): steps and message models
4. [run/state.py](../src/tai/run/state.py): run state, checking and applying
5. [run/context.py](../src/tai/run/context.py): what goes into the prompt
6. [run/turn.py](../src/tai/run/turn.py): one turn
7. [run/orchestrator.py](../src/tai/run/orchestrator.py): the phase runners
8. [run/outputs.py](../src/tai/run/outputs.py): output files and the bare-number guard
9. [inference/](../src/tai/inference/) and [api/](../src/tai/api/): the thin edges

[tests/test_orchestrator.py](../tests/test_orchestrator.py) is the quickest way to see a whole run with no network: a fake provider fills every schema with minimal values, and per-test scenario functions edit the reply for a given (phase, step, agent).

## Glossary

| Term | Meaning |
|------|---------|
| **pack** | A flat map of path to text: `pack.yaml`, any reference files, and `data/...` attached at push time. Identified by `pack_id` (SHA-256 of the files). |
| **roster** | The team the creator model designed for a pack: one `AgentSpec` per agent (model, token budget, reasoning effort, system prompt, phases, sources). |
| **chair / critic** | Two built-in agents. The chair writes the brief, explains the verdict and assembles the plan; it does not vote. The critic reviews other agents' output; it does not vote either. |
| **expert** | Any other agent. Experts are tagged into the `screen`, `debate` and `plan` phases. Debate experts vote. |
| **phase / step** | A phase (`intake`, `screen`, `debate`, `verdict`, `plan`) is a fixed sequence of steps (`openings`, `rounds`, `votes`, ...). A step is run by one or more agents. |
| **turn** | One agent, one step, one structured reply. Turns are numbered `t001`, `t002`, ... across the run. |
| **envelope / payload** | Every reply has the same envelope (`summary`, `claims`, `numbers`, `issues_opened`, `issues_resolved`, optionally `needs`) plus at most one step-specific payload (`brief`, `screen_check`, `vote`, `section`, ...). |
| **ledger** | Every number in the run, each with `{value, unit, kind, source}`. A local id `n3` in turn 7 becomes ledger id `t007.n3`. |
| **issue** | A problem an agent raised (`I1`, `I2`, ...), `blocking` or `minor`, open or resolved. |
| **request (`needs`)** | A question one agent asks another (`R1`, ...). Code answers it with an extra `answer` turn after the current step. |
| **cap** | A turn limit per phase or per agent per phase, from `pack.yaml` `phases:` within hard ceilings. |
| **event** | A note in `state.events` for something skipped or dropped (a capped or failed turn, a dropped request). |
| **run dir** | `outputs/<...>/<run_id>/` with `state.json`, `roster.json`, `verdict.json` and, when there is a plan, `plan.json`. |
