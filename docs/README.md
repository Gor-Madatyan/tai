# tai: documentation

tai runs a team of LLM agents over one product idea and writes four files:

- a verdict: `valid`, `valid_with_changes` or `not_valid`;
- a build plan, unless the idea is `not_valid`;
- the log of every message;
- a one-page brief.

The engine is generic. A run has two inputs:

- the **environment**: the company's reference documents, pushed once;
- the manager's **prompt**: the idea in prose, with optional team notes and text attachments.

Every run bootstraps its own team from both. Code runs the process as a fixed state machine: the phases, the speaking order, the caps and the checks. Inside a phase the chair (an LLM) moderates, and code checks each of its choices. Code sets the verdict label from the issue list. All LLMs fill in structured messages, which code checks and folds into the run state.

These pages describe `main` as of commit `8f7e0c6` (the web interface of 16.12.2026, the Docker image, the compose file and the run and stop scripts), plus the commit after it (16.12): a no-text cut-off retried at a lower reasoning effort with its reasoning kept, the turn journal `turns.jsonl`, and the creator's rule that each expert's system prompt gives a method instead of restating the shared rules, plus the commit after that (16.12): the run scripts' `--profile` option (default `dev`), `.env.example` and the usage-focused root README, plus the commit after that (18.12): fresh retries keep the last rejection's problems as a note, and code fixes three plan-section slips (competitor prices cited as derived figures, equipment ids that are not single row ids, ledger numbers copied into `numbers`).

## Reading order

| # | Page | What you get from it |
|---|------|----------------------|
| 0 | [handoff.md](handoff.md) | Where the work stands, open decisions, what to do next (**start here**) |
| 1 | [architecture.md](architecture.md) | Packages, dependencies, main objects, the end-to-end data flow |
| 2 | [environment-and-prompt.md](environment-and-prompt.md) | The two inputs, the team notes and their limits, keeping the inputs out of the agents' documents |
| 3 | [speaking-model.md](speaking-model.md) | The design of a run: who knows what, pools, moderation, questions, issues, the verdict rule, and the defaults chosen |
| 4 | [bootstrap.md](bootstrap.md) | How a run's team is designed: limits, model catalog, team guidance, the creator call, validation |
| 5 | [run-lifecycle.md](run-lifecycle.md) | What the orchestrator does in each phase, the caps and the failure rules |
| 6 | [turn-layer.md](turn-layer.md) | One turn: steps, the message schema, pools, retries, applying a reply |
| 7 | [checks.md](checks.md) | How a reply is checked: slips fixed in code, rejections, wording rules |
| 8 | [outputs.md](outputs.md) | The four output files, the number objects, where the files go |
| 9 | [runs.md](runs.md) | Every run so far and its result |

Reference:

- [REPORT.md](../REPORT.md): the one-page submission report (design, what worked, what did not, cost per run)
- [glossary.md](glossary.md)
- [api.md](api.md): the HTTP API
- [web.md](web.md): the web interface
- [running.md](running.md): the CLI, dev and deliverable runs, Docker, tests
- [configuration.md](configuration.md): every environment variable, the editable model catalog and team guidance
- [adding-an-agent.md](adding-an-agent.md): getting an extra expert on a team, and adding a built-in role
- [history/](history/README.md): the dated log of decisions, runs and fixes, and archived proposals

## Reading the code

Read the code in the same order:

1. [orchestrator/phases.py](../src/tai/orchestrator/phases.py): the phase table, transitions and caps (no LLM calls)
2. [bootstrap/](../src/tai/bootstrap/): `roster.py`, then `creator.py`, then `pack.py` (environment, leak check, the run's pack)
3. [run/schema.py](../src/tai/run/schema.py): steps and message models
4. [run/state.py](../src/tai/run/state.py): run state, pools and inboxes, checking and applying
5. [run/context.py](../src/tai/run/context.py): the first message and the turn message
6. [run/turn.py](../src/tai/run/turn.py): one turn
7. [run/router.py](../src/tai/run/router.py) and [run/orchestrator.py](../src/tai/run/orchestrator.py): question routing and the phase runners
8. [run/lint.py](../src/tai/run/lint.py) and [run/money.py](../src/tai/run/money.py): wording checks and the plan's money chain
9. [run/outputs.py](../src/tai/run/outputs.py): the output files and the bare-number guard
10. [inference/](../src/tai/inference/) and [api/](../src/tai/api/): the thin edges

[tests/test_orchestrator.py](../tests/test_orchestrator.py) is the quickest way to see a whole run with no network.
