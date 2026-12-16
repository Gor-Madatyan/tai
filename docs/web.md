# Web interface

The server serves a small web interface: open http://localhost:8000/ (it redirects to `/ui/`). It is a client of the [HTTP API](api.md) and nothing more. It does what `push_environment.py` and `curl` do, in a browser, and shows a run's outputs in a readable form. It needs no build step and no extra dependency.

Code: [web/](../web/) (`index.html`, `app.js`, `style.css`). The app mounts the folder named by `TAI_WEB_DIR` (default `web`, relative to the working directory) when it exists; [api/app.py](../src/tai/api/app.py).

## The workflow

The page is laid out as three numbered steps so that the two kinds of input do not get mixed up. The sidebar shows the steps with their state, and the home page (`#/`) explains them:

1. **Reference documents** (the environment): the company's own documents, loaded once and shared by every run. Until they are loaded, step 1 is highlighted as "Not loaded yet: start here", step 2 is dimmed, and the home page's first card is the one to act on.
2. **New run**: the idea to judge, with context files for facts about that idea only. The page opens with a banner: green "Step 1 done" naming the loaded documents with a Change link, or red "Load the reference documents first" with a link to step 1. Without documents the Start button is disabled, since `POST /runs` would refuse with a 404 anyway.
3. **Results**: a run's outputs, picked from the run list.

The reference documents page opens with "Load here" and "Not here" boxes (company documents here, facts about one idea as context files), and after a load it shows "Step 2: New run →". The context card says it holds facts about this one idea only, with a hint that company documents belong in the reference documents.

## Views

| View | Address | What it does |
|------|---------|--------------|
| Reference documents | `#/environment` | Shows the active environment (`GET /environment`). Pushes a new one (`PUT /environment`) from a chosen folder or files: only `.md`, `.csv` and `.txt` are kept, hidden files are skipped, each file can be unticked, and an optional prefix (such as `data/`) goes in front of every path. |
| Home | `#/` | The three steps above, each with what it is for, and the step to take now highlighted. |
| New run | `#/new` | The banner on the reference documents, then three numbered inputs, each with a line on what it does: **the idea to judge** (`prompt`, required), **context for this idea only** (`attachments`: a drop zone for files the agents read next to the reference documents and may cite as facts, for this run only; files or whole folders can be chosen or dropped, several folders at once, and a folder's `.md`, `.csv` and `.txt` files are added with their path under it, such as `quotes/2026/q1.csv`; folders are listed collapsed, each with a Remove button. "Choose a folder" uses the browser's folder picker API (`showDirectoryPicker`) where it exists, which reads the folder without an upload warning; elsewhere it falls back to `<input webkitdirectory>`, where Chromium asks "Upload N files to this site?", and the page then shows a tip to drag folders in instead, which never asks) and **notes on the team** (`team_notes`, read only by the step that designs the team). `source` and `input_id` sit under a collapsed "Run labels". The prompt and notes can be typed or loaded from a file. Sent to `POST /runs`; the API's errors, such as the leak check's 422, are shown under the form. |
| Run | `#/runs/<run_id>` | Status, phase bar and tabs, read from `GET /runs/{run_id}` and polled every 3 s while the run is running. A failed run has a **Resubmit** button next to its status, and an interrupted run (cut short, no state) shows one in place of the tabs: it calls `POST /runs/{run_id}/rerun`, which starts a new run on the same inputs without the form, and opens it. |

The page calls the environment "reference documents" and attachments "context files"; the API names are unchanged. The sidebar lists every run (`GET /runs`, refreshed every 10 s) with its status or verdict, and shows whether an environment is loaded.

## A run's tabs

- **Overview**: status, phase, turns, questions, verdict and method, the last turn, the verdict's reasons and the run's events.
- **Prompt**: the prompt, team notes and context file names the run was given.
- **Verdict**: `verdict.json` as cards (reasons with their effect, changes needed, blocking issues, plan blocking issues, minor issues, positions), the remaining fields as a tree, the agents, and the table of every cited number.
- **Plan**: `plan.json` as a tree.
- **Brief**: `brief.md` rendered as markdown (headings, lists, tables, bold and italics; the text is escaped first).
- **Log**: `agent_log.jsonl`, filtered by phase, by agent (as sender or recipient) and by text.
- **Team**: the agents and their phases, the coverage of the team guidance, the team notes not followed, and each agent's system prompt (`GET /runs/{run_id}/roster`).

A tab is greyed out until its file exists. Every number object is shown as a chip with its value and unit, coloured by kind (fact, inference, assumption, missing). Hovering it shows its id, label, source and its `how`, `why` or `what_would_resolve_it`.

## Limits

- Starting a run from the page calls models through OpenRouter like any other run, so it costs what a run costs.
- The environment still lives only in the server's memory; after a restart, load it again from the Reference documents page (step 1).
- There is no cancel button, because the API has no cancel endpoint.
- The page does not check which files go into the environment. Untick the inputs to be judged (product profiles, sample ideas, `data/README.md`) before pushing.
