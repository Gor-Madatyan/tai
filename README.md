# tai

How the system works, what the runs show and where to optimise it: [docs/README.md](docs/README.md). This file is the API and configuration reference.

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `OPENROUTER_TIMEOUT` | Read timeout in seconds for one HTTP response (default 600), or `none` to wait indefinitely. Connecting always times out after 10 s. Bootstrap calls rely on it. |
| `TAI_TURN_TIMEOUT` | Hard wall-clock limit in seconds for one model call in a run turn, retries included (default 180). A stalled call fails and the turn tries again. |
| `AGENT_CREATOR_MODEL` | Model that designs the expert team when a pack is pushed. |
| `AGENT_MODEL_PROFILE` | `prod` (default) uses `config/model_catalog.yaml`. `dev` uses `config/model_catalog.dev.yaml` (deepseek everywhere, free Meta model as Critic). `smoke` uses `config/model_catalog.smoke.yaml` (free Meta model only, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog YAML. Wins over `AGENT_MODEL_PROFILE`. Relative to the working directory. |
| `TAI_ROUTER_MODEL` | Decision model on OpenRouter that routes the questions agents ask the chair (default `perplexity/pplx-decider-v1.3:free`). `off`: the chair always routes. |
| `TAI_ROUTER_THRESHOLD` | Minimum top probability for the decision model's choice to be used (default 0.6). Below it, the chair routes. |
| `TAI_RUNS_DIR` | Where the server writes runs (default `outputs/dev/`). |

The model catalog ([config/model_catalog.yaml](config/model_catalog.yaml)) has no fixed schema. Code reads only the ids under `models:`, which become the only models the creator can assign, their `context_tokens` (the chair's and the critic's models need at least 128K) and `max_agents_per_model`. The creator gets the whole file word for word: per-model notes, `rules`, `default_mapping` and `fallback_chain`. You can add notes or rules without changing code.

The server will not start if `AGENT_CREATOR_MODEL` is missing or the catalog cannot be read.

## API

Run the server and open `/docs` for the full OpenAPI schema.

### `PUT /pack`: load a domain pack

The server keeps one active pack in memory. Pushing a pack replaces the old one. The pack does not survive a restart, so the client has to push it again.

The request body is the pack as a flat virtual filesystem:

```json
{
  "name": "bentonite",
  "files": {
    "pack.yaml": "name: bentonite\n...",
    "prompts/expert.md": "You are ..."
  }
}
```

| Field   | Type                     | Rules |
|---------|--------------------------|-------|
| `name`  | string                   | Display name. It does not affect `pack_id`. |
| `files` | object: path -> contents | Each value is the file's full UTF-8 text. It must include `pack.yaml` at the root. |

Path rules (any violation returns `422`):

- relative, with `/` as the separator (no leading `/`, no backslashes)
- no `..` segments
- not empty

Directories are implied by the paths. Binary files are not supported.

#### Bootstrap

Before activation, `AGENT_CREATOR_MODEL` reads every pack file and designs the expert team. For each agent it picks an id, a name, a role, a model from the catalog, `max_tokens`, `reasoning_effort` (low, medium or high) and a self-contained system prompt. The request blocks until this is done, usually 30–90 s.

Code checks the result: the agent count, unique snake_case ids, required roles present, models in the catalog, `max_tokens` at most 32000, prompts that are not too short, the speaking order, and at least 128K context for the chair's and the critic's models. If a check fails, the errors go back to the creator, up to 3 attempts. An empty or cut-off creator response (its output is capped at 32K tokens) is retried with a new seed. Because reasoning tokens count toward `max_tokens`, code raises any agent's `max_tokens` to a floor for its reasoning effort: 1000 for low, 2000 for medium, 4000 for high. If bootstrap still fails, the request returns `502` and the previous pack stays active. The roster is kept in memory with the pack, so every push runs bootstrap again.

Every team has two built-in agents. Code adds them to `required_roles` even when the pack doesn't list them. A pack can list either one to reword its description, but cannot remove it. Both count toward `max_agents`.

- `chair` runs the process and adds no facts of its own. It writes the structured brief, opens every phase, moderates the debate and the plan after every turn (what each agent is told, who answers a question, whom to skip, when a phase ends), decides the verdict and assembles the plan.
- `critic` does not judge the idea itself. It sees every turn and reviews the other agents' outputs for weak assumptions, missing data, unsourced numbers and contradictions, and gives a final opinion on the verdict.

The creator tags every other agent (an *expert*) with the phases it takes part in, and gives the order in which the experts speak in each phase (`order` in the roster). Code checks the counts and the orders and retries on a violation, like any other roster error. Code fixes the phases of `chair` and `critic`. See [Phases](#phases).

`pack.yaml` can have an optional `team:` section. An invalid section returns `422`.

```yaml
team:
  min_agents: 4          # default 4, and at least 4 (chair + critic + 2 debaters)
  max_agents: 7          # default 7, hard cap 12
  required_roles:        # agents that must exist with exactly these ids
    - id: critic
      description: Finds weak assumptions and missing data
    - id: raw_material
      description: Judges whether our clay can meet the product's properties
      phases: [screen, debate, plan]   # optional: pins its phases; chair/critic cannot be pinned
      sources: [data/02_raw_material.md, data/03_equipment/]  # optional: its primary files
  shared_sources: [data/README.md]     # optional: primary files of every agent
  instructions: |        # free-text guidance for the creator
    Prefer an agent dedicated to raw-material quality.
```

Response:

```json
{
  "pack_id": "sha256:…", "name": "bentonite", "files": 2,
  "roster": {
    "creator_model": "…", "team_rationale": "…",
    "agents": [{ "id": "critic", "name": "…", "role": "…", "model": "…", "model_rationale": "…", "max_tokens": 4000, "reasoning_effort": "medium", "system_prompt": "…", "phases": ["screen", "debate", "verdict", "plan"], "sources": [] }],
    "order": { "screen": ["raw_material"], "debate": ["raw_material", "market_pricing"], "plan": ["raw_material"] }
  }
}
```

Agents have no tools. Every agent gets every pack file except `pack.yaml`, once, in the first message of its conversation. `shared_sources` and the agent's own `sources` (exact paths, or directory prefixes ending in `/`) name its **primary files**, its own area. A pattern that matches no file returns `422`. The resolved paths appear as `sources` on each agent in the roster.

`pack_id` is the SHA-256 of `files` serialised as canonical JSON (sorted keys, no whitespace). The same files always give the same id.

Every push runs the creator, and the roster is kept in memory only (it is not saved to disk). The creator is not deterministic, so the experts' prompts and models can differ between pushes. The pack's `team:` section is what keeps the team stable: agent count, required role ids and pinned phases are enforced in code.

#### Pushing a pack

```
uv run python scripts/push_pack.py domain_packs/bentonite --data data [--server URL]
```

The script sends every file in the pack directory, plus the confidential `data/` folder under `data/`. That folder is never stored in the pack or in git.

#### Phases

Every run goes through the same phases, defined in code ([src/tai/orchestrator/phases.py](src/tai/orchestrator/phases.py)):

```
intake -> screen -+-> debate -> verdict -+-> plan -> end
                  +--(confirmed fail)--> verdict  +--(not_valid)--> end
```

| Phase | Members | Steps | Exit / skip | Writes |
|-------|---------|-------|-------------|--------|
| `intake`  | chair | normalize the raw idea into a brief | always to screen | |
| `screen`  | chair + 1–2 tagged experts + critic | chair opens -> checks in order -> critic reviews (confirms or rejects each fail) | a confirmed fail skips the debate (code fixes not_valid) | |
| `debate`  | chair + ≥2 tagged experts + critic | chair opens -> up to `max_rounds` passes over the experts in order, the chair moderating after every turn | the chair ends it when no blocking issue is open, or a cap does | |
| `verdict` | chair + critic (+ debate experts for the final question) | critic's final opinion -> chair's final question -> experts answer -> chair decides | not_valid ends the run | `verdict.json` |
| `plan`    | chair + ≥1 tagged expert + critic | chair opens -> drafts in order (moderated) -> critic review -> revise (×`max_revisions`) -> critic re-review -> chair assembles | | `plan.json` |

Agents speak one at a time, except the screen checks and the answers to the chair's final question, which are independent and run at the same time. Experts know only the chair: they ask it questions (`ask_chair`), and it routes each question to the agent best placed to answer, with the decision model above the threshold. Verdict labels are `valid`, `conditional` and `not_valid`. There are no votes: the chair decides the label from the record and states every debate expert's final position with the issues and numbers it relies on. Code checks the decision (for example, no `valid` while a blocking issue is open). After a confirmed screen fail, code fixes the label at `not_valid` and the chair only explains it. See [docs/speaking-model.md](docs/speaking-model.md).

The caps live in an optional `phases:` section of `pack.yaml`. Code has defaults and hard ceilings. An invalid section returns `422`.

```yaml
phases:
  max_turns_per_agent: 15  # per agent per phase (the chair is exempt), default 15, ceiling 30
  max_request_depth: 2     # questions to the chair: 1 = no nested question; default 2, ceiling 3
  intake:  { max_turns: 2 }                     # ceiling 10
  screen:  { max_turns: 8, parallel: true }     # ceiling 20; false runs the checks one by one
  debate:  { max_rounds: 3, max_turns: 150 }    # passes ceiling 5, turns ceiling 250
  verdict: { max_turns: 12 }                    # ceiling 20
  plan:    { max_revisions: 1, max_turns: 100 } # revisions ceiling 2, turns ceiling 200
```

Phase caps count every turn, the chair's moderation turns included.

### Runs: `POST /runs` and `GET /runs/{run_id}`

`POST /runs` with `{"idea": "...", "idea_source": "P01"}` starts a run of the active pack and returns `202` with a `run_id` at once. A run takes several minutes. It keeps the pack it started with, so a later `PUT /pack` does not change it. `GET /runs/{run_id}` returns the status (`running`, `done` or `failed`), the current phase, the turn count, the last turn, the number of questions, events (skipped turns, unanswered questions), the verdict and its method, and, once they are written, the contents of `verdict.json` and `plan.json`. A run keeps its state in memory and writes `state.json` only when it ends, so `GET` reads a running run from memory and a finished one from disk. Runs are written to `TAI_RUNS_DIR` (default `outputs/dev/`, which is gitignored). Without a pack loaded, `POST /runs` returns `404`.

The orchestrator ([src/tai/run/orchestrator.py](src/tai/run/orchestrator.py)) runs the phases in order: intake, screen, then debate or (after a confirmed screen fail) straight to verdict, then plan unless the verdict is `not_valid`. One agent speaks at a time. A chair turn that fails fails the run. An expert or critic turn that fails or hits a cap is logged and skipped. See [docs/run-lifecycle.md](docs/run-lifecycle.md).

`verdict.json` has these fields:

- `verdict` and `method` (`chair` or `screen_fail`), and `screen_fails`;
- `reasons`, `conditions` and `open_questions`;
- `positions`: every debate expert's final stance, with the issues and numbers it relies on;
- `critic_final_opinion` and `final_question`;
- `open_blocking_issues`, and `issues`: every issue with its phase, status and last note.

Code adds to `conditions` every issue still `open`, and to `open_questions` every `data_gap` issue, that the chair did not cite.

In `verdict.json` and `plan.json`, every `number_ids` list becomes `numbers`, the full ledger entries `{id, label, value, unit, kind, source}`. Before a file is written, code refuses any JSON number outside such an entry.

From the command line:

```
uv run python scripts/run_idea.py domain_packs/bentonite --data data --idea sample:C                 # bootstrap, then run
uv run python scripts/run_idea.py domain_packs/bentonite --data data --roster roster.json --idea P01 # reuse a roster
uv run python scripts/run_idea.py domain_packs/bentonite --data data --out outputs --idea P01        # a deliverable run
```

Each run directory holds `state.json` (the full record, including every agent's message pool; written once, at the end of the run or when it fails), `roster.json` (the team that ran), `verdict.json` and, when there is a plan, `plan.json`. The script prints turns, prompt and cached tokens, cost, issues by status, and how questions were routed.

#### Single turns

In one turn, one agent speaks once and returns a JSON message: a summary, claims, labelled numbers, issues it opens or updates, at most one question for the chair (`ask_chair`), and a payload for the step, such as `brief`, `screen_check` or `position`. The chair's turns carry only a payload (an opening, a moderation, a decision...). Code checks the message against the run state, gives numbers ledger ids (`t003.n1`) and issues ids (`I2`), and appends the turn to the agent's message pool. To run one turn by hand (the script saves `state.json` after the turn):

```
uv run python scripts/run_turn.py domain_packs/bentonite --data data --save-roster roster.json --idea sample:C
uv run python scripts/run_turn.py domain_packs/bentonite --data data --roster roster.json \
    --run outputs/dev/<run_id> --agent raw_material --phase screen --step checks
```

`--idea` takes `sample:A|B|C`, a profile id (`P01`), `@file` or text. `--roster` reuses a saved roster so you don't bootstrap again; it is a dev convenience, and the server still keeps rosters in memory only.

### Tests

`uv run pytest` runs offline checks of the orchestrator (order, moderation, questions and routing, skipping, caps, the chair's verdict, pools), the roster checks, the output writers and `POST /runs`, with a scripted fake provider and a fake decision model (no API calls).

### `GET /pack`

Returns `pack_id`, `name`, the sorted list of `paths`, a short list of `agents` (`id`, `name`, `model`, `phases`) and the effective phase settings (`phases`) for the active pack. Returns `404` if no pack is loaded.

### `GET /pack/roster`

Returns the full roster of the active pack, including every system prompt. Returns `404` if no pack is loaded.
