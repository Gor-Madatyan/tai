# The environment and the prompt

A run has two inputs, and they come in separately:

- **The environment** is the company's reference documents: what every idea is judged against. For bentonite these are the raw material, the equipment and the market. It is pushed once with `PUT /environment`, and no model is called.
- **The prompt** is what a manager asks the team to judge: a product profile or a short note, in prose. It can come with notes on the AI team (prose) and with text attachments. It is sent with `POST /runs`.

Every run bootstraps its own team. The agent creator reads the environment, the prompt, the notes and the attachments. The team depends on what is asked, so bootstrap cannot happen before the prompt arrives.

Managers write markdown, and CSV or plain text for data; they never write YAML, JSON or XML. This is a requirement, not a design preference. JSON is only the HTTP envelope, which a client builds. There is no team configuration file: what the team should look like is said in prose, in the team notes, and extra reference data for one run goes in an attachment.

Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) (`Environment`, `build_environment`, `check_attachments`, `find_leak`, `build_pack`, `assemble_pack`), [api/environment.py](../src/tai/api/environment.py), [api/runs.py](../src/tai/api/runs.py), [bootstrap/creator.py](../src/tai/bootstrap/creator.py). API reference: [api.md](api.md).

## The flow

```
PUT /environment {name, files}         text documents (.md .csv .txt)
   -> build_environment                paths and file types checked; no model call
   -> app.state.environment

POST /runs {prompt, team_notes?, attachments?, source?, input_id?}
   -> check_attachments, find_leak     422 on a bad attachment, or a prompt found in an environment document
   -> 202 {run_id}                     the rest runs in the background
   -> build_pack                       the agent creator: environment + attachments + prompt + notes
        -> create_roster               agents, order, plan_owners, sources, team_notes_not_followed, coverage
                                       (the creator also reads config/team_guidance.md)
        -> assemble_pack               Pack = environment documents + attachments/<name>, settings, roster
   -> roster.json in the run dir
   -> run_idea                         intake, screen, debate, verdict, plan
```

A failed bootstrap fails the run. `GET /runs/{id}` then shows `status` `failed`, `phase` `bootstrap` and `error` "bootstrap failed: …", and state.json is written. A run keeps the environment it started with.

## Keeping the evaluation fair

The environment holds reference data only, never the inputs to be judged. If it held them, every agent would get the answer key in its first message: `data/05_sample_inputs.md` says that Idea C is a trap and should be answered "not valid", `data/README.md` says one sample is a trap, and the product profiles would show every other input. Results obtained before 13.12 evening had exactly this leak and count only as a baseline.

Four guards keep inputs out:

| Guard | Where | What it stops |
|-------|-------|---------------|
| The bentonite environment is a fixed list: `data/02_raw_material.md`, `data/03_equipment/`, `data/04_market/` | `ENVIRONMENT` in [scripts/push_environment.py](../scripts/push_environment.py), the default `--env` of `run_idea.py` and `run_turn.py` | profiles, sample inputs and `data/README.md` reaching the agents |
| A run whose prompt is found inside an environment document is refused | `find_leak`, called by `POST /runs` (422) and by the scripts (exit) | pushing a folder that holds the inputs by mistake; whitespace, case and `>` quote markers are ignored, so a sample quoted in a markdown file is caught |
| The agents never see where the prompt came from | the first message shows only `# The prompt` ([run/context.py](../src/tai/run/context.py)); `idea_source` (for example `sample:C` or a profile path) goes to the outputs only | a file name such as `05_sample_inputs.md` hinting at a test |
| Facts read from the prompt cite `prompt`, not a file | `RunState._fact_source` turns `input`, `idea` or `the prompt` into `prompt` | the input's file name appearing in the ledger that other agents see |

The general team notes ([team_notes/general.md](../team_notes/general.md)) name no input either, because the creator reads them. They carry the useful data notes from `data/README.md`: the one clay, the gaps in the equipment data, and contradicting profile fields.

What `find_leak` does not catch: a paraphrase of the prompt, or a document that holds *other* inputs (for example P02's profile while P01 is judged). The environment list is what prevents those. Whoever pushes an environment is responsible for leaving the inputs out.

## The manager's notes on the team

`team_notes` is prose: experts the manager wants (with ids, phases and primary files if it matters), plan owners, areas to stress, roles to leave out. It is the only way to shape the team.

- [team_notes/general.md](../team_notes/general.md) holds general notes for picking any team: how to size it, separate the jobs, choose sources, order the experts and give every plan field one owner (see [bootstrap.md](bootstrap.md)). Pass it with `--team-notes @team_notes/general.md` or as `team_notes` in `POST /runs`.
- Only the agent creator reads the notes; the agents in the run never see them.
- The creator follows the notes where the limits below allow. It lists every note it did not follow in `team_notes_not_followed`, each with the reason, and `GET /runs/{id}` returns that list as `team.team_notes_not_followed`. Code does not check that report.
- A note that asks for an area to be covered is met by an expert whose scope includes it; that expert need not be a separate agent.

### What the manager cannot ask for

| The notes cannot | Enforced by |
|------------------|-------------|
| remove or rename `chair` or `critic`, or change their jobs or phases | code: both are always required; their phases are set from `BUILTIN_PHASES` |
| take the team outside its size (4–7 agents, chair and critic included) | code: `validate_roster` |
| use a model outside the catalog or above its per-model cap, or give the chair or critic a model with less than 128K context | code: the schema enum and `validate_roster` |
| break a phase's limits (screen 1–2 experts, debate at least 2, plan at least 1) | code: `validate_roster` |
| change the process: phases, caps, the verdict rule, the output files, the number labels, the citation rules | code: none of these is read from the roster; a system prompt that names a verdict label is rejected |
| leave an area of the team guidance ([config/team_guidance.md](../config/team_guidance.md): raw material, process and equipment, safety and regulation, market and pricing, unit economics) without an expert; an expert the notes ask for is added on top of these, never in place of one | code: `coverage` in `validate_roster` |
| give an agent tools or web access | code: agents have no tools |
| let an agent contact a company or supplier, or present an estimate as a fact | the rules in every turn message and the checks on every reply (a `fact` must cite a document or `prompt`) |
| decide or lean the verdict in advance ("make sure it passes", "the critic should go easy") | the creator's instructions only; but code sets the label from the issue list, so a lenient prompt cannot set the label |

## How the creator uses the prompt

The creator uses the prompt to decide which areas matter for this idea. It is told not to judge the idea: no system prompt may restate the prompt's claims as facts, quote its figures or hint at the outcome. That is an instruction, not a code check.

So the team can differ from one idea to the next. Code keeps only the size and the two built-in agents fixed. The general team notes and the team guidance push every team the same way (the five areas, one job per expert, one owner per plan field), but name no expert, so the team still fits each idea. The creator follows them by instruction; code does not check that it did. Two runs of the same idea may have different experts.

## What the creator returns

On top of the agents and the speaking order:

- **`plan_owners`**: every plan field gets an expert tagged into the plan.
- **`sources`** per expert: its primary files, as documents or folders that must match. The chair and the critic get none.
- **`team_notes_not_followed`**: each note the creator did not follow, with the reason.
- **`coverage`**: for each area of the team guidance, the expert whose scope includes it (see [bootstrap.md](bootstrap.md)).

A roster records the process contract its prompts were written for (`ROSTER_CONTRACT`, now `2026-12-15.sales-volume`), and a roster made for another contract is refused.

## Attachments

`attachments` is a map from file name to text (`.md`, `.csv`, `.txt`).

- The run's documents hold them as `attachments/<name>`; every agent and the creator get them, and a fact may cite them.
- The environment may not use the `attachments/` folder.
- `pack_id` is the hash of the run's documents (environment plus attachments); `environment_id` is the hash of the environment alone.

## Still open

- The general team notes have not yet been run with a real model: whether the creator follows them (or reports why not) is unchecked. Documents-only runs, other team notes and attachments have been run (see [runs.md](runs.md)).
- Team notes and attachments have been run through the CLI, not yet through `POST /runs`.
- `find_leak` misses a paraphrase of the prompt, and a document holding another input.
- Binary attachments (PDF, xlsx) are out of scope: text only.
- `brief.md` and `verdict.json` do not show the manager's notes, or the notes that were not followed; they are in `GET /runs/{id}` and `roster.json`.
