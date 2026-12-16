# Adding an agent

**An expert needs no code change.** The team is designed per run from the documents, the team guidance and the manager's team notes. To add an expert, ask for it in prose in the team notes (`team_notes` in `POST /runs`, or `--team-notes` on the CLI). Name the role, and optionally an id, its phases (`screen`, `debate`, `plan`), its primary files and the plan fields it should own, for example:

```markdown
I want a pet-retail channel expert, id `retail_channels`, in the debate and the plan.
Its primary files are under `data/04_market/`. Give it the sales volume.
```

The creator adds the expert on top of the areas in the team guidance, never in place of one. It reports every note it did not follow, with the reason, in `team_notes_not_followed` (shown by `GET /runs/{id}` and in `roster.json`). [team_notes/general.md](../team_notes/general.md) is an example of general notes (they name no expert; to ask for one, add a line to your notes). The limits are fixed in code:

- 4 to 7 agents, the chair and the critic included;
- screen 1–2 experts, debate at least 2, plan at least 1;
- models from the catalog only.

See [environment-and-prompt.md](environment-and-prompt.md#what-the-manager-cannot-ask-for).

**To make an area mandatory for every team**, add a bullet under `## Areas every team covers` in [config/team_guidance.md](../config/team_guidance.md). No code change is needed.

**A new built-in role** (an agent like the chair or the critic, present in every run with a fixed job) needs code:

- its id in `BUILTIN_IDS` and its phases in `PHASES` ([orchestrator/phases.py](../src/tai/orchestrator/phases.py));
- its description in `BUILTIN_ROLES` ([bootstrap/roster.py](../src/tai/bootstrap/roster.py));
- its steps in `STEPS` ([run/schema.py](../src/tai/run/schema.py));
- its turns in the phase runners ([run/orchestrator.py](../src/tai/run/orchestrator.py)).

Then bump `ROSTER_CONTRACT`, and raise `MAX_AGENTS` if the team needs the room.
