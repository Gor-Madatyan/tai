# The environment and the prompt

A run has two inputs, and they come in separately:

- **The environment** is the company's reference documents: what every idea is judged against. For bentonite these are the raw material, the equipment and the market. It is pushed once with `PUT /environment`, and no model is called.
- **The prompt** is what a manager asks the team to judge: a product profile or a short note, in prose. It can come with notes on the AI team (prose) and with text attachments. It is sent with `POST /runs`.

Every run bootstraps its own team. The agent creator reads the environment, the prompt, the notes and the attachments. The team depends on what is asked, so bootstrap cannot happen before the prompt arrives.

This is a requirement, not a design preference: managers write markdown, and CSV or plain text for data. They never write YAML, JSON or XML. JSON is only the HTTP envelope, which a client builds. There is no team configuration file: the guided `pack.yaml` that could fix the team was removed on 16.12. What the team should look like is said in prose, in the team notes; extra reference data for one run goes in an attachment.

Code: [bootstrap/pack.py](../src/tai/bootstrap/pack.py) (`Environment`, `build_environment`, `find_leak`, `build_pack`, `assemble_pack`), [api/environment.py](../src/tai/api/environment.py), [api/runs.py](../src/tai/api/runs.py), [bootstrap/creator.py](../src/tai/bootstrap/creator.py). API reference: the root [README](../README.md#api).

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
   -> run_idea                         intake, screen, debate, verdict, plan (unchanged)
```

A failed bootstrap fails the run. `GET /runs/{id}` then shows `status` `failed`, `phase` `bootstrap` and `error` "bootstrap failed: …", and state.json is written. A run keeps the environment it started with.

## Keeping the evaluation fair

The environment must hold reference data only, never the inputs to be judged. Until this change, every agent saw the whole `data/` folder:

- `data/05_sample_inputs.md`, which says that Idea C is a trap and that a good system should answer "not valid";
- all nine product profiles, whichever one was being judged;
- `data/README.md`, which lists the inputs and says that one sample is a trap.

So every smoke run up to `outputs/dev/money-1312/`, sample C's `not_valid` included, was judged with the answer key in every agent's first message. Now four guards keep inputs out:

| Guard | Where | What it stops |
|-------|-------|---------------|
| The bentonite environment is a fixed list: `data/02_raw_material.md`, `data/03_equipment/`, `data/04_market/` | `ENVIRONMENT` in [scripts/push_environment.py](../scripts/push_environment.py), the default `--env` of `run_idea.py` and `run_turn.py` | profiles, sample inputs and `data/README.md` reaching the agents |
| A run whose prompt is found inside an environment document is refused | `find_leak`, called by `POST /runs` (422) and by the scripts (exit) | pushing a folder that holds the inputs by mistake; whitespace, case and `>` quote markers are ignored, so a sample quoted in a markdown file is caught |
| The agents never see where the prompt came from | the first message shows only `# The prompt` ([run/context.py](../src/tai/run/context.py)); `idea_source` (for example `sample:C` or a profile path) goes to the outputs only | a file name such as `05_sample_inputs.md` hinting at a test |
| Facts read from the prompt cite `prompt`, not a file | `RunState._fact_source` turns `input`, `idea` or `the prompt` into `prompt` | the input's file name appearing in the ledger that other agents see |

The bentonite team notes ([team_notes/bentonite.md](../team_notes/bentonite.md)) name no input either, because the creator reads them. The data notes that were useful in `data/README.md` are in them (they were the old pack's `instructions`): the one clay, the gaps in the equipment data, and contradicting profile fields.

What `find_leak` does not catch: a paraphrase of the prompt, or a document that holds *other* inputs (for example P02's profile while P01 is judged). The environment list is what prevents those. Whoever pushes an environment is responsible for leaving the inputs out.

## The manager's notes on the team

`team_notes` is prose: experts the manager wants (with ids, phases and primary files if it matters), plan owners, areas to stress, roles to leave out. It is the only way to shape the team. For the bentonite environment, [team_notes/bentonite.md](../team_notes/bentonite.md) asks for the five experts and plan owners the removed guided pack used to fix; pass it with `--team-notes @team_notes/bentonite.md` or as `team_notes` in `POST /runs`. Only the agent creator reads it; the agents in the run never see it. The creator follows the notes where the limits below allow. It lists every note it did not follow in `team_notes_not_followed`, each with the reason, and `GET /runs/{id}` returns that list as `team.team_notes_not_followed`. A note that asks for an area to be covered is met by an expert whose scope includes it; that expert need not be a separate agent.

### What the manager cannot ask for

| The notes cannot | Enforced by |
|------------------|-------------|
| remove or rename `chair` or `critic`, or change their jobs or phases | code: both are always required; their phases are set from `BUILTIN_PHASES` |
| take the team outside its size (4–7 agents, chair and critic included) | code: `validate_roster` |
| use a model outside the catalog or above its per-model cap, or give the chair or critic a model with less than 128K context | code: the schema enum and `validate_roster` |
| break a phase's limits (screen 1–2 experts, debate at least 2, plan at least 1) | code: `validate_roster` |
| change the process: phases, caps, the verdict rule, the output files, the number labels, the citation rules | code: none of these is read from the roster; a system prompt that names a verdict label is rejected |
| leave an area of the team guidance ([config/team_guidance.md](../config/team_guidance.md): raw material, process and equipment, safety and regulation, market and pricing, unit economics) without an expert; an expert the notes ask for is added on top of these, never in place of one | code: `coverage` in `validate_roster` (since 15.12) |
| give an agent tools or web access | code: agents have no tools |
| let an agent contact a company or supplier, or present an estimate as a fact | the rules in every turn message and the checks on every reply (a `fact` must cite a document or `prompt`) |
| decide or lean the verdict in advance ("make sure it passes", "the critic should go easy") | the creator's instructions only; but code sets the label from the issue list, so a lenient prompt cannot set the label |

The creator itself reports which notes it did not follow; code does not check that report.

## The creator now sees the prompt

The creator uses the prompt to decide which areas matter for this idea. It is told not to judge the idea: no system prompt may restate the prompt's claims as facts, quote its figures or hint at the outcome. That is an instruction, not a code check.

The team can now differ from one idea to the next. Code keeps only the size and the two built-in agents fixed. Team notes that name the experts keep it stable where that matters: the bentonite notes ask for 7 agents, the five experts' ids, phases and primary files, and every plan owner. The creator follows them by instruction; code does not check that it did. Without notes, two runs of P01 and P02 may have different experts.

## What the creator returns now

On top of the agents and the speaking order:

- **`plan_owners`**: every plan field gets an expert tagged into the plan. Before this change, owners came only from `pack.yaml`; without one, no plan field would have had an owner.
- **`sources`** per expert: its primary files, as documents or folders that must match. The chair and the critic get none.
- **`team_notes_not_followed`**.
- **`coverage`** (since 15.12): for each area of the team guidance, the expert whose scope includes it (see [bootstrap.md](bootstrap.md#2b-the-team-guidance)).

These changed the role prompts' contract, so `ROSTER_CONTRACT` became `2026-12-13.prompt-and-environment`, and every older roster is refused. (It is now `2026-12-15.sales-volume`: see [bootstrap.md](bootstrap.md).)

## Attachments

`attachments` is a map from file name to text (`.md`, `.csv`, `.txt`). The run's documents hold them as `attachments/<name>`; every agent and the creator get them, and a fact may cite them. The environment may not use the `attachments/` folder. `pack_id` is the hash of the run's documents (environment plus attachments); `environment_id` is the hash of the environment alone.

## Not done yet

- The first run with real models on this interface was sample C through `POST /runs`, which stayed `not_valid` (screen fail on the iron oxide and the colour) with no input in the agents' documents (see [handoff.md](handoff-history.md#first-run-of-the-split-sample-c-1312)). Runs without `pack.yaml` (documents only), with team notes and with attachments have since been run (bench-1512 runs, see [handoff.md](handoff.md)); the bentonite team notes that replaced the pack (16.12) have not.
- Every other result up to `outputs/dev/money-1312/` was obtained with the inputs visible (see [Keeping the evaluation fair](#keeping-the-evaluation-fair)), so it needs a rerun before it counts.
- Binary attachments (PDF, xlsx) are out of scope: text only.
- brief.md and verdict.json do not show the manager's notes, or the notes that were not followed; they are in `GET /runs/{id}` and `roster.json`.
