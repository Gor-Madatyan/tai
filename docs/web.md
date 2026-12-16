# Web interface

The server serves a small web interface: open http://localhost:8000/ (it redirects to `/ui/`). It is a client of the [HTTP API](api.md) and nothing more. It does what `push_environment.py` and `curl` do, in a browser, and shows a run's outputs in a readable form. It needs no build step and no extra dependency.

Code: [web/](../web/) (`index.html`, `app.js`, `style.css`). The app mounts the folder named by `TAI_WEB_DIR` (default `web`, relative to the working directory) when it exists; [api/app.py](../src/tai/api/app.py).

## Sections

The page has three sections, not a sequence of steps. The sidebar lists them, each with a line on what it does, and the home page (`#/`) describes them as cards:

- **Reference documents** (the environment): the company's standing material that every run reads, managed on its own page. The sidebar shows whether any are loaded, with a red border when none are. The page opens with "Load here" and "Not here" boxes (company documents here, facts about one idea as context files), then one list of the documents where each can be removed, and after a save it links to New run.
- **New run**: submit one idea, with context files for facts about that idea only. A banner names the reference documents the run will read, with a Manage link, or says none are loaded and links to their page. Without them the Start button is disabled, since `POST /runs` would refuse with a 404 anyway. The context card says it holds facts about this one idea only, with a hint that company documents belong in the reference documents.
- **Runs**: every run, listed under the sections; open one to read its outputs.

## Views

| View | Address | What it does |
|------|---------|--------------|
| Reference documents | `#/environment` | One editable list: the loaded documents (`GET /environment`) and any added since, each with its size, a status (Loaded, New, Replaces loaded, Will be removed) and a **Remove** button (**Undo** on a row marked for removal); **Remove all** marks every row. **Add files** and **Add a folder** add documents (only `.md`, `.csv` and `.txt`; hidden files skipped); a folder's files keep their path under the folder, such as `data/04_market/markets.csv`. The page has no name field and shows the set by its file count; it sends no `name`, so the API's default applies. Nothing reaches the server until **Save changes**, which sends `PATCH /environment` (the additions and the removals), or `PUT` when nothing loaded is kept; removing every document unloads them (`DELETE`, after a confirm). **Discard changes** drops unsaved edits, and **Unload all reference documents** at the bottom unloads them after a confirm. |
| Home | `#/` | The three sections above as cards, each with what it does, and whether reference documents are loaded. |
| New run | `#/new` | The banner on the reference documents, then three numbered inputs, each with a line on what it does: **the idea to judge** (`prompt`, required), **context for this idea only** (`attachments`: a drop zone for files the agents read next to the reference documents and may cite as facts, for this run only; files or whole folders can be chosen or dropped, several folders at once, and a folder's `.md`, `.csv` and `.txt` files are added with their path under it, such as `quotes/2026/q1.csv`; folders are listed collapsed, each with a Remove button, and loose files each have one; a line above the list gives the file count and total size, with **Remove all**. After each add a notice says how many files were added, which were replaced (a file added again under the same path replaces the earlier copy) and how many were skipped. "Choose a folder" uses the browser's folder picker API (`showDirectoryPicker`) where it exists, which reads the folder without an upload warning; elsewhere it falls back to `<input webkitdirectory>`, where Chromium asks "Upload N files to this site?", and the page then shows a tip to drag folders in instead, which never asks) and **notes on the team** (`team_notes`, read only by the step that designs the team). `source` and `input_id` sit under a collapsed "Run labels". The prompt and notes can be typed or loaded from a file. Sent to `POST /runs`; the API's errors, such as the leak check's 422, are shown under the form. |
| Run | `#/runs/<run_id>` | Status, phase bar and tabs, read from `GET /runs/{run_id}` and polled every 3 s while the run is running. A failed run has a **Resubmit** button next to its status, and an interrupted run (cut short, no state) shows one in place of the tabs: it calls `POST /runs/{run_id}/rerun`, which starts a new run on the same inputs without the form, and opens it. |

The page calls the environment "reference documents" and attachments "context files"; the API names are unchanged. The sidebar lists every run (`GET /runs`, refreshed every 10 s) with its status or verdict, and shows whether an environment is loaded.

## A run's tabs

- **Overview**: status, phase, turns, questions, verdict ("so far" while running) and method, the last turn, the verdict's reasons and the run's events.
- **Prompt**: the prompt, team notes and context file names the run was given.
- **Verdict**: `verdict.json` as cards (reasons with their effect, changes needed, blocking issues, plan blocking issues, minor issues, positions), the remaining fields as a tree, the agents, and the table of every cited number.
- **Plan**: `plan.json` as a tree.
- **Brief**: `brief.md` rendered as markdown (headings, lists, tables, bold and italics; the text is escaped first).
- **Log**: `agent_log.jsonl`, filtered by phase, by agent (as sender or recipient) and by text.
- **Team**: the agents and their phases, the coverage of the team guidance, the team notes not followed, and each agent's system prompt (`GET /runs/{run_id}/roster`).

A tab is greyed out until its file exists; while the run is still going, a tab for a file still to come pulses and its tooltip says when it is written.

**A run in progress is marked as unfinished.** `verdict.json` is written when the verdict phase ends, long before the plan, the brief and the log. So while `status` is `running`: the header shows "Running · <phase>" and the verdict as a dashed "Verdict so far: …" badge; a banner under the phase bar says the run is not finished, what it is doing now, and that the verdict is a draft (the Verdict tab is "Verdict (draft)" and says so); and a row of the four files shows each as written, being drafted, to come, not needed (a not-valid idea gets no plan) or, in a failed run, not written. The phase bar ends with a "done" step, and the plan step is struck through for a not-valid idea. The sidebar shows "running · <phase>" instead of the verdict until the run is done. A finished run gets a green "Run finished" banner; a failed or interrupted one a red banner saying its files are not a finished result. Every number object is shown as a chip with its value and unit, coloured by kind (fact, inference, assumption, missing). Hovering it shows its id, label, source and its `how`, `why` or `what_would_resolve_it`.

## Limits

- Starting a run from the page calls models through OpenRouter like any other run, so it costs what a run costs.
- The environment still lives only in the server's memory; after a restart, load it again from the Reference documents page.
- There is no cancel button, because the API has no cancel endpoint.
- The page does not check which files go into the environment. Remove the inputs to be judged (product profiles, sample ideas, `data/README.md`) from the list before saving.
