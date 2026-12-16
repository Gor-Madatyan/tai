# Handoff

Status as of **16.12.2026**, deadline **16.12.2026**. This is the starting point for whoever works on the system next, a person or a new session. Read [CLAUDE.md](../CLAUDE.md) first: its hard rules apply to everything below.

- How the system works: [docs/README.md](README.md).
- What the runs showed: [runs.md](runs.md).
- Why things are as they are: [history/](history/README.md).

## Where we are

**The engine works end to end and passes 84 offline tests (`uv run pytest`). No deliverable exists yet**: the four files per idea in `outputs/<input_id>/` are still to be generated and committed.

- **Interface.** The environment is pushed once (`PUT /environment`). The manager's prompt, team notes and attachments come with each run (`POST /runs`). There is no team configuration file: the guided `pack.yaml` was removed on 16.12, and its content survives as optional notes in [team_notes/bentonite.md](../team_notes/bentonite.md).
- **Team.** Every run bootstraps its own team. Code fixes only the size (4–7), the chair and the critic, and the areas of [config/team_guidance.md](../config/team_guidance.md) that must be covered. `ROSTER_CONTRACT` is `2026-12-15.sales-volume`.
- **Process.** Agents speak one at a time: intake, screen, debate, verdict, plan. The chair moderates, and code checks each of its choices. **Code sets the verdict label from the issue list.** Code works out the payback from the plan's price, sales volume, cost and CAPEX.
- **Models.** Every run so far used the free smoke profile, on the Meta model. Since 16.12 smoke uses the free `nvidia/nemotron-3.5-super-vl:free` for the experts and the paid `meta/muse-ember-1.1` for the chair and the critic, so smoke runs are no longer entirely free; dev uses deepseek for the experts and `meta/muse-ember-1.1` for the chair and the critic. The local web server has since run two ideas on dev (P05, finished `valid_with_changes`; P02, started 15:51, still in the debate when the retry change below was made); neither is recorded in [runs.md](runs.md) yet.

### Commit state

`main` holds everything up to and including the domain-pack removal, the docs clean-up, the web interface with resubmitting a failed run, and the clearer sections of the web interface. It also holds removable reference documents (`PATCH`/`DELETE /environment` and the editable list) and the context-file list clean-up, the Docker files and scripts, and the lower-effort cut-off retry with the turn journal and the creator's method rule. The user asks before every commit, so ask before committing.

## Latest changes (16.12)

- **A no-text cut-off is retried with less reasoning, and turns are journalled.** In dev web run `20261216-155108-p02-hair-scalp-clay-md`, the `market_pricing` opening (`deepseek/deepseek-v4.1-flash-1214`, medium effort) reasoned through 8K, 16K and 32K tokens and never answered, so the doubling from the item below did not help. The reasoning text was not kept, so why it looped is not known, and `state.json` did not exist yet, so nothing on disk showed the failed turn. Changes:
  - The retry after a no-text cut-off still doubles the budget, but also reasons one effort level lower (high → medium → low), or, already at low, sends `reasoning.max_tokens` at half the new budget instead of the effort. The turn message gets a note that the last attempt ran out before answering. A cut-off with some text only doubles the budget, as before. Each error line names the effort or cap the attempt ran with.
  - `ChatResponse.reasoning` keeps the reasoning text OpenRouter returns; `TurnRecord.cut_off_reasoning` keeps its last 8K characters for each no-text cut-off.
  - Every finished turn is appended to `turns.jsonl` beside `state.json` as the run goes (`RunState.journal_to`, `add_turn`). It quotes the data like `state.json`.
  - Prompts: the creator is told to give each expert a **method** (three to five checks that decide its area, the rows they rest on, what would settle each where the data falls short) and no longer to restate the shared rules, which code gives in every turn; earlier system prompts were mostly those rules. The shared rules get a "be brief and decisive" rule (a figure the data lacks goes in as `missing` or a labelled assumption, and the agent moves on). The debate's `openings` task asks for at most five issues, related problems merged. `ROSTER_CONTRACT` is unchanged: older role prompts are not wrong, only repetitive.
  - Covered by three new tests (84 in all); not yet checked on a real run. See [turn-layer.md](turn-layer.md#retries), [bootstrap.md](bootstrap.md).
- **Root README rewritten around usage (16.12).** It now walks through setup, starting the server (Docker or local), loading the reference documents, where to open what (web interface, `/docs`, `outputs/`), using it (web interface, CLI, API), reading a result and common problems. The full environment-variable table and the editable catalog and guidance moved to the new [configuration.md](configuration.md), and "Adding an agent" to [adding-an-agent.md](adding-an-agent.md); nothing was dropped. Links checked; the commands were not re-run beyond the Docker scripts checked earlier.
- **`.env.example` (16.12).** Tracked template for `.env` with placeholders for `OPENROUTER_API_KEY`, `AGENT_CREATOR_MODEL` and `AGENT_MODEL_PROFILE`; `.env` stays gitignored. Linked from the README and [running.md](running.md).
- **Profile option in the run scripts (16.12).** `scripts/run.sh --profile NAME` (`run.ps1 -Profile NAME`, `run.cmd --profile NAME`) starts the server with that model profile (prod, dev, smoke), **dev by default**: the script checks the catalog file exists, sets `AGENT_MODEL_PROFILE`, and [compose.yaml](../compose.yaml) passes it into the container, overriding `.env` (the server's own default stays prod; a plain `docker compose up` follows `.env`). Checked on macOS with `run.sh` in a separate compose project and port: `--profile smoke`, `--profile=PROD`, no option (dev) and an unknown profile (refused). `run.ps1` and `run.cmd` were not run (no Windows or `pwsh` here). See [running.md](running.md#docker).
- **Docker run and stop scripts.** New `scripts/run.sh` / `stop.sh` (sh, bash, zsh on macOS, Linux, WSL, Git Bash), `run.ps1` / `stop.ps1` (PowerShell) and `run.cmd` / `stop.cmd` (cmd). The run script checks Docker and `.env`, creates `outputs/`, builds `tai:latest` only if the image is missing (or with `--build` / `-Build`), then `docker compose up -d`; the stop script runs `docker compose down`. New `.gitattributes` (LF for `.sh`, CRLF for `.cmd`); `.dockerignore` keeps the scripts out of the image. Checked on macOS: `run.sh --build` builds and starts a healthy container that answers on `/ui/`, `run.sh` skips the build when the image exists, `stop.sh` removes the container. The PowerShell and cmd scripts were not run (no Windows or `pwsh` here). See [running.md](running.md#docker).
- **Docker.** New [Dockerfile](../Dockerfile), [.dockerignore](../.dockerignore) and [compose.yaml](../compose.yaml): `docker compose up -d --build` serves the API and web interface on port 8000. The image holds no `data/`, `.env` or `outputs/`; compose reads `.env`, mounts `data/` read-only and `outputs/` read-write. Checked: the image builds, the container is healthy, `/ui/` answers, `push_environment.py` inside the container pushes the bentonite environment, `GET /runs` answers and `outputs/` is writable. No run was started in the container. See [running.md](running.md#docker).

- **Web interface: a run in progress no longer looks finished.** `verdict.json` is written when the verdict phase ends, but the plan, `plan.json`'s rewrite of the verdict, `brief.md` and `agent_log.jsonl` come minutes later, and the page showed a large verdict badge and an enabled Verdict tab as if the run were over. Now, while a run is running: the header badge reads "Running · <phase>" and the verdict badge is dashed and reads "Verdict so far: …"; a banner says the run is not finished, what it is doing now and that the verdict is a draft, with a row of the four files (Verdict, Plan, Brief, Log) each marked written, being drafted, to come, not needed (an idea that is not valid gets no plan) or not written (a failed run); the Verdict tab is "Verdict (draft)" with a notice, and the tabs for files still to come pulse and say when they are written; the phase bar gets a final "done" step (the plan step is struck through for a not-valid idea); the sidebar shows "running · <phase>" instead of the verdict until the run is done. A finished run shows a green "Run finished" banner, a failed or interrupted one a red banner saying the files are not a finished result. Front end only (`web/app.js`, `index.html`, `style.css`); no API change. Checked in a browser against a stub API for running, done, not-valid and failed runs; not against a real run.
- **Model catalogs rewritten (prod, dev, smoke).** A review found the prod catalog misleading the creator. (1) The `-1214` DeepSeek entry still carried the 1017 price; OpenRouter (16.12) lists `deepseek/deepseek-v4.1-flash-1214` at $0.15/$0.60 per Mtok, not $0.02/$0.20. So DeepSeek is no longer the cheapest: Haiku ($0.10/$0.50) is cheaper on input and Nemotron ($0.15/$0.47) on output, and the `relative_cost` multipliers were wrong. (2) `work_types`, `default_mapping` and `fallback_chain` are never read by code, and the "code fallback" rules described behaviour that does not exist. (3) `default_mapping` used old role names (Materials Scientist, Moderator) instead of the team guidance's areas and the ids `chair` and `critic`. (4) Haiku was both the moderator model and `avoid_for` prompts over 100K tokens, which the chair always has; `tools`, `strict_json_schema`, "pack documents" and an undefined "flagged ambiguous" added noise. Now `config/model_catalog.yaml` has: models in three cost ranks with prices re-checked on 16.12; one `assign_by_job` table (chair → Haiku, critic → Hydrogen, raw material and safety and regulation → Sol only if the escalation criteria hold, else Qwen; process and equipment and market and pricing → Qwen; unit economics and intake → DeepSeek; packaging and spec lookup → Nemotron); the escalation criteria; the Sol cap of 2; three short rules. Nemotron (prod and smoke) now carries a warning that it reasons at length (see the cut-off item below). The chair stays on Haiku and its price surcharge above 100K tokens is accepted (decision taken here, not by the user). Dev and smoke keep their assignments with the same `assign_by_job` shape; dev's DeepSeek price is fixed. `crew_picker` was removed from all three: the creator model comes from `AGENT_CREATOR_MODEL`, not the catalog. The creator prompt now says "take the model `assign_by_job` names" instead of mentioning `avoid_for` and the default mapping. Offline tests pass; not run against a real bootstrap, so check that the creator's `model_rationale` entries stay short and sensible. The `-1017` to `-1214` id change (at the user's request) is part of this; the local `.env` creator (`AGENT_CREATOR_MODEL`) was moved to the same id, and the server on port 8000 runs the **dev** profile (`TAI_RUNS_DIR=outputs/dev/web-dev`). Earlier run records in `docs/runs.md` and `docs/history/` keep `-1017`, because that is the model those runs used.
- **A cut-off reply with no text now gets a bigger budget.** In web run `20261216-132900-02-raw-material-md` (smoke), the `raw_material` opening failed three times: the free Nemotron spent its whole 12,000-token budget reasoning and returned no text (`finish_reason=length`, `content: null`). The provider raised that as an error, so the turn retried with the same budget. Now `OpenRouterChatModel.complete` returns it as an empty cut-off reply with its usage and cost, so the turn layer's doubling applies (12K, 24K, then 32K). Any other empty reply is still an error. Bootstrap retries a cut-off fresh either way. Covered by `tests/test_openrouter.py` and a turn-layer test, not yet checked on a real run. See [turn-layer.md](turn-layer.md).
- **Chair and critic on the paid Meta model (dev and smoke).** At the user's request, after the Nemotron swap below, the dev and smoke catalogs assign `chair` and `critic` to the paid `meta/muse-ember-1.1` ($0.07/$0.35 per Mtok, 1,048,576-token context, tools and structured outputs; OpenRouter /models, 16.12). Experts stay on deepseek (dev) and the free Nemotron (smoke). In dev the critic is still a different family from the experts. The catalog only guides the creator; code checks only the allowlist and the 128K context. The prod catalog assigns the critic `google/gemini-4-hydrogen` and the chair `anthropic/claude-haiku-5.5` (see the catalog rewrite above). Not yet run.
- **Meta model replaced by NVIDIA Nemotron.** `meta/muse-ember-1.1:free` is gone from OpenRouter (only the paid `meta/muse-ember-1.1` remains). At the user's request the Meta model is replaced everywhere: smoke and dev first moved to `nvidia/nemotron-3.5-super-vl:free` (then the chair and the critic moved to the paid Meta model, above); prod uses the paid `nvidia/nemotron-3.5-super-vl` ($0.15/$0.47 per Mtok, 1,048,576-token context) where it had `meta/muse-ember` (document extraction, Equipment Planner, Packaging & Claims, default fallback). The free variant has a 1,000,000-token context; both support tools and structured outputs (OpenRouter /models, 16.12). Not yet run; the prod entry keeps Ember's strengths text, which is unchecked for Nemotron.
- **Web interface: remove reference documents.** Until now the loaded documents were a read-only list and the only way to drop one was to load the whole set again. The Reference documents page is now one editable list: loaded and newly added documents, each with a status and a **Remove** button (**Undo** to take it back), **Remove all**, **Discard changes**, and **Unload all reference documents**. Nothing changes on the server until **Save changes**. New `PATCH /environment` (add, replace or remove documents by path, rename) and `DELETE /environment` (unload); `GET /environment` also returns `sizes`. The New run page's context files already had Remove per file and Remove folder, and both worked in a browser check; the list now also has a count with total size and **Remove all**, and after each add a notice says what was added, replaced (same path) or skipped, instead of a note at the bottom of the page. The page's Name and "Put new files under" (path prefix) fields were removed as unneeded: the set is shown by its file count, `name` is now optional in `PUT /environment` (default `reference documents`), and a folder keeps its own name in the paths. A CSS rule makes `hidden` always hide, which fixes the Unload button showing with nothing loaded. Note that the server started with `--reload` reloads on every code change and so loses the loaded environment. Covered by `tests/test_api_environment.py`; checked in a browser against a local server with placeholder settings and a three-file test environment (remove, add, replace, remove all and save), no run started. See [api.md](api.md), [web.md](web.md).
- **Web interface: clearer sections.** The sidebar lists three sections, Reference documents, New run and Runs, each with a line on what it does; a new home page describes them as cards. They are separate sections, not numbered steps (a numbered-step layout was committed in `6fe794f` and replaced the same day). The sidebar marks the open section and shows whether reference documents are loaded. Until some are, the new-run page says so, links to their page and disables Start. The reference documents page sets out what goes there and what goes in context files. The context card is now "Context for this idea only", with a hint that company documents belong in the reference documents, and its drop zone is smaller. Checked in a browser against a local server with a placeholder key, with no documents and with a one-file test environment; no run was started. See [web.md](web.md#sections).
- **Web interface: status badge alignment.** The status badge in a run's header was stretched to the height of the Resubmit button with its text at the top; the badges row now centres its items. CSS only (`web/style.css`), not checked in a browser.
- **Resubmit a failed run.** Every server run now writes `input.json` (its prompt, team notes, attachments with their text, source and input id) when it starts. New `POST /runs/{run_id}/rerun` starts a new run on those inputs for a `failed` or `interrupted` run (409 for a running or done one), against the environment loaded now, and returns `rerun_of`. The web interface shows a **Resubmit** button on a failed run and on an interrupted one, so the form need not be filled again. Runs from before this change resubmit only if they had no attachments. Covered by `tests/test_api_rerun.py` (stub bootstrap) and checked with a browser click against a stub server, not on a real run. See [api.md](api.md), [web.md](web.md).

- **Web interface.** The server now serves a page at `/ui/` (`/` redirects there) from `web/`: push the environment, start a run, follow it, and read the verdict, plan, brief, log and team. New `GET /runs` lists the runs; `GET /runs/{id}` also returns the run's `prompt`, `team_notes`, `attachments`, `input_id`, `source` and `created`. New env var `TAI_WEB_DIR`. The new-run form explains each input; attachments are shown as "context for this idea" with a large drop zone that takes files or whole folders (paths kept, such as `attachments/quotes/q1.csv`). "Choose a folder" uses `showDirectoryPicker` where the browser has it (Chrome, Edge) and otherwise the upload input, whose browser warning the page cannot change; there it suggests dragging folders in. Folder picking and dropping were checked only with simulated input, not a real folder from Finder. Checked in a browser against the tests' fake provider only, not on a real run. See [web.md](web.md).
- **Domain packs removed.** `pack.yaml`, `domain_packs/` and their parsing are gone (`PACK_ENTRY`, `parse_pack`, `TeamHints`, pinned phases, pack sources, fixed owners). A `pack.yaml` pushed now is refused (422), and the `--pack` option is gone. The run's bundle is still called `Pack` (`pack_id`, `pack.py`). Not yet run with real models. Details: [history/1512-1612.md](history/1512-1612.md).
- **Docs clean-up.**
  - The API reference moved from the root README to [api.md](api.md), the CLI to [running.md](running.md), the glossary to [glossary.md](glossary.md), the output files to [outputs.md](outputs.md), the reply checks to [checks.md](checks.md) and the run table to [runs.md](runs.md).
  - The root README gained the section on adding an agent that the brief requires.
  - The old running log is split by date under [history/](history/README.md), and the retry-free plan is archived there.
  - Fixed where the docs disagreed with the code: architecture.md said the chair decides the verdict (code does); speaking-model.md said code rewrites the catalog's rules (it does not); the files written when a run fails, the plan summary's shape and the reason effects are now described as the code does them.
  - Removed as obsolete: `current-state.md` and `harness-optimization.md` (both measured the old speaking model) and `harness-problems.md` (its open points are in the lists below).

## Decisions waiting for the user

0. **A manager's limit at the screen.** P07 with the board note "no wet chemistry before 2028" ends `not_valid` at the screen: the critic confirmed the limit as a hard constraint. There are two options:
   - accept it, so that a limit the manager states is a hard constraint, like sample C's snow-white must-have;
   - keep such limits out of the screen, as standing issues that the brief's "how far the company is" line shows.
1. **Deliverable setup.**
   - Which model profile: smoke is free but weak, dev is paid.
   - Whether to pass the bentonite team notes or run on the documents only.
2. **Skipping the chair's moderation after a quiet turn.** This saves wall time but changes the design: the chair would no longer see every turn as it happens.

Already decided:

- `price_per_unit` is the producer (ex-works) price (13.12).
- A plan-phase blocker does not change the label (13.12). It shows in `plan_blocking_issues` and the brief.
- No seed is used (13.12).
- The label means "can the idea work"; the brief's "how far" line carries "is it for this company" (15.12, option C).
- No `pack.yaml` (16.12).

## Still to do

In order. Every real run needs the user's approval.

1. Get decisions 0 and 1.
2. **One real run with the team notes**: bootstrap with `--team-notes @team_notes/bentonite.md`. Check that the creator gives the five experts with their phases, sources and plan owners, or reports why not in `team_notes_not_followed`.
3. **Deliverable runs**: ideas A, B, C and P01–P09 with `--deliver`, on the chosen profile. `outputs/` is gitignored as a whole, so nothing in it is committed; hand the deliverable files over outside git.
4. **Repeatability**: run one idea twice and list what differs (label, blocking issues, change types). The brief asks the report to explain the difference. Without the pack, only the team notes keep the team the same between runs.
5. Before delivery, check that `GET /environment` lists no input file and that `data/` is not committed.
6. If time allows: optimizations 1–3 below.
7. **Check the cut-off retry and the prompt changes on a real run** (dev): that a no-text cut-off now answers on its retry, what `cut_off_reasoning` shows the model was stuck on, that the creator's system prompts carry a method, and whether openings with at most five issues still catch the blockers.
8. **Model selection.** The user will revisit how models are chosen per profile. Nemotron replaced the Meta model as a straight swap (16.12); its strengths in the prod catalog are carried over from Ember, not checked.

## Checks after every run

- `TurnRecord.warnings` in `state.json`: a wording problem accepted on the last attempt can reach the outputs.
- `blocking_issues` and `minor_issues` for findings that are still the same. The critic merges only what it notices.
- Number kinds in fields code does not check, such as a cost per unit or a step's temperature.
- The roster of a new team: read the role prompts once, because paraphrased process rules can slip in.
- `brief.md` fits one page when printed. This has never been checked on paper.

Open items seen in runs:

- P06's payback of 0.7 months (bench-1512b) rested on a CAPEX assumed for one machine, and nobody challenged it.
- The screen merge has only been seen on an idea that fails the screen. The final-review merge has only been seen on P06.
- A capacity target first given in `t` costs 1–2 retries per run.
- The cost unit can be named differently from the price unit (`USD/bag` next to `USD/5 kg bag`). Code accepts the same last word.
- A consequence is sometimes raised as its own blocking issue ("payback cannot be assessed" next to the cost gap).
- One assumption can be recorded twice across the debate and the plan.

## Optimizations

Ordered by value.

1. **Fewer blocking issues per verdict.** Runs list 10–20, and several share one root cause, such as "no target market named" behind market size, price and certification. Options:
   - group the issues by cause in `brief.md` (code only);
   - ask the critic to fold consequences into their cause;
   - tighten `would_stop_idea` and the debate's severity rule.
2. **Retries.** There are 3–11 per debated run, mostly wording: ids or uncited figures in texts, the word "pack", an invented `data_id`, a premature `end_phase`, a cut-off reply. Most of these could be normalized in code. Drop the turn retry only once runs show 0–1 retries. The full design is the [retry-free plan](history/1312-retry-free-plan.md), steps 1–6, none built.
3. **Publish only complete runs.** Today a run can finish `done` after losing a screener or the critic's final opinion. A failed run can also leave `verdict.json` and `brief.md` on disk. Define which reviews and owners are required, and write the deliverable files as a set after the final checks.
4. **Code checks numbers.** Check each `fact` value against the cited file row, read competitor prices from the CSV, and do currency conversion in code. The payback is already computed by code.
5. **Wall time.** A debated run takes 10–14 minutes, and about a third of its turns are moderations. Options:
   - skip moderation after a quiet turn (decision 2);
   - measure prompt-cache hits on a paid profile, including whether a step change drops the cache;
   - revisit the caps.
6. **Shorter response schemas.** A debate opening's schema is about 6,600 characters, and its field descriptions repeat rules the shared rules already give (no ids in texts, what a number is). Say each rule once, in the shared rules, and keep the descriptions to what the field holds. Not started; it touches the wording checks' tests.
7. **Cost reporting.** The brief shows `$0.0000` on the free profile. Report an unknown cost as unknown, and count the bootstrap and routing calls.
8. **Roster hygiene.** Bind a saved roster to the environment hash and the catalog.
9. **Smaller items.**
   - `missing_data` in `verdict.json` lists only the missing numbers that reasons cite.
   - `brief.md` has no section for open minor issues.
   - Binary attachments are not supported.
   - The leak check catches only the prompt itself, not a paraphrase.
   - `brief.md` and `verdict.json` do not show the team notes.
   - `pyproject.toml` still has the placeholder description and relies on fastapi for `pydantic`.

## Gotchas

- **Never put the inputs into the environment**: `data/01_product_profiles/`, `data/05_sample_inputs.md`, `data/README.md`. The server catches the prompt itself, but not another input next to it.
- **A failing chair turn fails the run.** A failing expert or critic turn is skipped. Watch the chair's rejected attempts in `TurnRecord.errors`.
- **Bump `ROSTER_CONTRACT`** in [roster.py](../src/tai/bootstrap/roster.py) when a process change makes older role prompts wrong. Older rosters are then refused.
- **Message pools only grow.** Editing an earlier message breaks prompt caching.
- **The free endpoint stalls.** It can hold a call for minutes and then return a 504 inside a 200. The 180 s turn deadline bounds this.
- **Old `state.json` files** (before 13.12) do not load. Read them as plain JSON.
- **Two servers can share port 8000.** The Docker container listens on all interfaces and a local `uvicorn` on `127.0.0.1`; the browser's `localhost` reached the local one. On 16.12 the container ran the smoke profile and the local server the dev profile (`TAI_RUNS_DIR=outputs/dev/web-dev`), so check which one answers before reading a run's profile. Stop the one you do not use.
- **Never hand-edit `outputs/`**, keep no bare numbers in `verdict.json` or `plan.json`, use OpenRouter only, and never contact the companies or suppliers named in the data.

How to run: [running.md](running.md).
