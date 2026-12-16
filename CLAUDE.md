# Mission 2: AI team that judges bentonite product ideas

This is an internship selection task (Analysed.ai × ACT College). AI use is explicitly allowed. Deadline: **16.12.2026** (we aim for 15.12).

The agreed core, in short:

- OpenRouter is the only LLM gateway.
- A generic engine. Two inputs: the environment (reference documents, pushed once) and the manager's prompt (prose, with optional team notes and text attachments). People write only markdown or CSV. There are no domain packs: no `pack.yaml` or other team configuration file.
- Bootstrap creates the set of experts per run, from the environment and the prompt. What must stay stable about the team is asked for in the team notes (`team_notes/general.md`: general notes for picking any team, not a fixed roster); code fixes only the team size and the built-in chair and critic.
- The inputs to be judged (product profiles, sample ideas, `data/README.md`) never go into the environment, so the evaluation stays fair.
- The orchestrator is code (a state machine).

## Hard rules (from the brief)

- The data pack is in `data/` (gitignored). Never commit it and never put it anywhere public. Sending it to an LLM API is fine.
- Never hand-edit anything in `outputs/`. Fix the system and run it again.
- No bare numbers in `verdict.json` or `plan.json`. Every number is `{value, unit, kind, source}` with kind fact, inference, assumption or missing.
- Never contact the companies or suppliers named in the data.
- LLM access goes through OpenRouter (OpenAI-compatible API), not the Anthropic SDK. The `claude-api` skill does not apply.

## Docs and handoff rule

- Always keep `docs/` and `docs/handoff.md` up to date and consistent with the code and with each other. Any change to code, config, the team guidance or team notes, the API, the run outputs or the to-do list is not done until the docs say the same thing.
- In the same change, update every affected page: the `docs/` page that explains the behaviour, `docs/README.md` (reading order, the "as of commit" line), `docs/glossary.md`, and the root [README](README.md), `docs/api.md` or `docs/running.md` if the API, configuration or run commands changed. Keep each doc short; split a page rather than let it grow, and put dated narrative (runs, findings, reasons) in `docs/history/`, not in the live pages.
- `docs/handoff.md` holds status, what was fixed, and the to-do list. Move finished items out of "To do", record what changed, and update the status date.
- Keep names, numbers and verdicts identical across all docs and the handoff. If a measured number changes, update every place that quotes it.
- Before reporting a task as finished, check the docs against the change. If something cannot be updated yet, say so in the handoff's to-do list rather than leaving the docs silently wrong.
