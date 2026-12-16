# HTTP API

Run the server (`uv run uvicorn tai.api.app:app --port 8000`) and open `/docs` for the full OpenAPI schema, or `/` for the web interface ([web.md](web.md)). Code: [api/](../src/tai/api/).

There are two inputs and two endpoints. The **environment** is pushed once and kept. A **run** takes the manager's prompt. People write only text: markdown, and CSV or plain text for data. JSON is only the HTTP envelope. The design: [environment-and-prompt.md](environment-and-prompt.md).

## `PUT /environment`

Loads the reference documents every run is judged against. The server keeps one active environment in memory. A new push replaces it, and runs already started keep theirs. It does not survive a restart, so push it again. No model is called.

```json
{
  "name": "bentonite",
  "files": {
    "data/02_raw_material.md": "# Raw material\n...",
    "data/04_market/markets.csv": "market,size,...\n..."
  }
}
```

| Field | Rules |
|-------|-------|
| `name` | Optional display label (default `reference documents`). It does not affect `environment_id`, and no agent or output reads it. The web interface does not send it. |
| `files` | Path → full UTF-8 text. Documents end in `.md`, `.csv` or `.txt`, and at least one is required. |

A path that breaks these rules returns `422`:

- relative, with `/` as the separator (no leading `/`, no backslashes);
- no `..` segments and not empty;
- not under `attachments/`, which is reserved for a prompt's attachments.

A non-text file (a `pack.yaml`, for example) is refused too.

Response: `{"environment_id": "sha256:…", "name": "bentonite", "files": 7}`. `environment_id` is the SHA-256 of `files` as canonical JSON (sorted keys, no whitespace).

`GET /environment` returns `environment_id`, `name`, the sorted `paths` and `sizes` (path → size in bytes), or `404` if none is loaded.

## `PATCH /environment` and `DELETE /environment`

`PATCH` changes the active environment without sending it all again: `{"name": "…", "files": {path: text}, "remove": [path, …]}`, every field optional. `files` adds documents or replaces those with the same path; `remove` drops loaded documents by path. The result is checked like a `PUT`, gets a new `environment_id`, and answers like `PUT`. Runs already started keep theirs. `404` if none is loaded; `422` for a path to remove that is not loaded, a bad new path, or a result with no documents.

`DELETE` unloads the environment (`204`; `404` if none is loaded). New runs then get `404` until one is loaded.

**The environment must not hold the inputs to be judged.** Product profiles, sample ideas and anything that says what a good answer is would reach every agent as reference data. To push the bentonite environment, which leaves the inputs out: `uv run python scripts/push_environment.py --name bentonite` (see [running.md](running.md)).

## `POST /runs`

Starts a run on the active environment. It returns `202` at once with `run_id`, `status` (`running`), `environment_id` and `pack_id`. `pack_id` is the SHA-256 of the run's documents: the environment's plus the attachments.

```json
{
  "prompt": "Can we make clumping cat litter from our clay and sell it in Armenia and Georgia? ...",
  "team_notes": "I want someone who knows pet-retail channels in the Caucasus.",
  "attachments": { "supplier_quote.csv": "item,price_usd\n..." },
  "source": "sample:B",
  "input_id": "IDEA-B"
}
```

| Field | Rules |
|-------|-------|
| `prompt` | Required. What the manager asks, in prose (markdown), in any language: a product profile or a short note. |
| `team_notes` | Optional prose on the team: experts wanted, areas to stress, roles to leave out. Only the creator reads it. See [environment-and-prompt.md](environment-and-prompt.md#what-the-manager-cannot-ask-for). |
| `attachments` | Optional: file name → text (`.md`, `.csv`, `.txt`). A name may hold folders (`quotes/q1.csv`), under the same path rules as the environment. Agents see them as `attachments/<name>` and may cite them as facts. |
| `source` | Optional label for where the prompt came from (default `api`). Recorded in the outputs and never shown to the agents. |
| `input_id` | Optional input id from the brief. Derived from `source` by default: `P01`, `IDEA-B` for `sample:B`, else `IDEA`. |

Errors:

| Code | When |
|------|------|
| `404` | no environment is loaded |
| `422` | a bad attachment name or type, or a **prompt found inside an environment document** (whitespace, case and `>` quote markers are ignored) |
| `409` | the run directory already exists |

The run id is `YYYYmmdd-HHMMSS-<slug of source>`. A background task first bootstraps the team (30–90 s, see [bootstrap.md](bootstrap.md)), writes `roster.json`, then runs the phases ([run-lifecycle.md](run-lifecycle.md)). A run takes several minutes. A failed bootstrap sets `status` to `failed`, with `phase` `bootstrap` and `error` "bootstrap failed: …".

## `POST /runs/{run_id}/rerun`

Resubmits a `failed` or `interrupted` run: starts a new run on the same `prompt`, `team_notes`, `attachments`, `source` and `input_id`, read from the old run's `input.json`, against the environment active **now**. No body. It answers like `POST /runs` (same checks and errors), plus `rerun_of` (the old run id). The old run is left as it is.

| Code | When |
|------|------|
| `404` | no such run |
| `409` | the run is `running` or `done`, or it predates `input.json` and had attachments (their text was not kept; a run without attachments is rebuilt from its `state.json`) |

## `GET /runs`

Lists every run in `TAI_RUNS_DIR` and every run in memory, newest first. Each entry has `run_id`, `status`, `phase` (`bootstrap` until the team exists), `verdict`, `input_id`, `source` and `created`. A run directory with no `state.json` and no run in memory was cut short, for example by a restart: its `status` is `interrupted` and the other fields are null. `GET /runs/{run_id}` answers `404` for such a run.

## `GET /runs/{run_id}`

Returns:

- `input_id`, `source`, `created`, and what the run was given: `prompt`, `team_notes` and the `attachments`' names;
- `status` (`running`, `done` or `failed`), `error` and `phase` (`bootstrap` until the team exists);
- `team`: each agent's id, name, model and phases, plus `team_notes_not_followed` and `coverage` (the expert covering each area of the team guidance). Null before bootstrap ends;
- the turn count, the last turn, the number of questions and the events (skipped turns, unanswered questions);
- the verdict and its method;
- once written, the output files, inlined: `verdict.json` and `plan.json` parsed, `agent_log.jsonl` as a list of lines, `brief.md` as text.

`GET /runs/{run_id}/roster` returns the full team, with every system prompt and the plan owners (`404` before bootstrap ends).

## Server behaviour

- A run in flight is registered in `app.state.live_runs`, and its task in `app.state.runs`. `GET` reads a running run from memory. Once `state.json` exists (it is written once, at the end), the run leaves the registry and `GET` reads it from disk, which also works after a restart.
- Handlers are `async`, so they run on the event loop and never read a state in the middle of an update.
- `run_id` is checked against a regex, so there is no path traversal.
- Runs are written to `TAI_RUNS_DIR` (default `outputs/dev/`; `outputs/` is gitignored), with `roster.json` and `input.json` next to the outputs. See [outputs.md](outputs.md).
- `/` redirects to the web interface at `/ui/`, which serves the static files in `TAI_WEB_DIR` (default `web/`). Without that folder neither path exists.
- There is no cancel endpoint and no limit on concurrent runs. The router comes from `TAI_ROUTER_MODEL`.
