# Mission 2: AI team that judges bentonite product ideas

This is an internship selection task (Analysed.ai × ACT College). AI use is explicitly allowed. Deadline: **16.12.2026** (we aim for 15.12).

The agreed core, in short:

- OpenRouter is the only LLM gateway.
- A generic engine plus a domain pack (`domain_packs/bentonite/`).
- Bootstrap creates a fixed set of experts.
- The orchestrator is code (a state machine).

## Hard rules (from the brief)

- The data pack is in `data/` (gitignored). Never commit it and never put it anywhere public. Sending it to an LLM API is fine.
- Never hand-edit anything in `outputs/`. Fix the system and run it again.
- No bare numbers in `verdict.json` or `plan.json`. Every number is `{value, unit, kind, source}` with kind fact, inference, assumption or missing.
- Never contact the companies or suppliers named in the data.
- LLM access goes through OpenRouter (OpenAI-compatible API), not the Anthropic SDK. The `claude-api` skill does not apply.
