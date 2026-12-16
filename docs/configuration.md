# Configuration

The settings are environment variables, kept in `.env` (copy [.env.example](../.env.example)). The [README](../README.md#settings) lists the ones needed to start; this page lists all of them.

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `AGENT_CREATOR_MODEL` | Model that designs the team at the start of every run. Required. |
| `AGENT_MODEL_PROFILE` | `prod` (default for the server and the CLI; the Docker run scripts default to `dev` and set it themselves, see [running.md](running.md#docker)): `config/model_catalog.yaml`. `dev`: `config/model_catalog.dev.yaml` (deepseek, with the paid `meta/muse-ember-1.1` as chair and critic). `smoke`: `config/model_catalog.smoke.yaml` (the free NVIDIA model `nvidia/nemotron-3.5-super-vl:free`, with the paid `meta/muse-ember-1.1` as chair and critic, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog. Takes precedence over `AGENT_MODEL_PROFILE`. |
| `AGENT_TEAM_GUIDANCE` | Path to the team guidance (default `config/team_guidance.md`). |
| `OPENROUTER_TIMEOUT` | Read timeout in seconds for one HTTP response (default 600; `none` waits indefinitely). Bootstrap relies on it. |
| `TAI_TURN_TIMEOUT` | Wall-clock limit in seconds for one model call in a turn, HTTP retries included (default 180). |
| `TAI_ROUTER_MODEL` | Decision model that routes agents' questions (default `perplexity/pplx-decider-v1.3:free`; `off`: the chair always routes). |
| `TAI_ROUTER_THRESHOLD` | Minimum top probability for the router's choice (default 0.6). |
| `TAI_RUNS_DIR` | Where the server writes runs (default `outputs/dev/`). |
| `TAI_WEB_DIR` | The web interface's folder, served at `/ui/` (default `web/`; not served when the folder is missing). |
| `TAI_INFERENCE_PROVIDER` | Provider implementation (default and only value: `openrouter`). |

The server refuses to start if `AGENT_CREATOR_MODEL` is missing or the catalog cannot be read. Relative paths are resolved against the working directory.

Two files can be edited without changing code:

- **The model catalog.** Code reads only the model ids under `models:` (the creator can assign no other model), their `context_tokens` and `max_agents_per_model`. The creator gets the whole file word for word, so notes and rules can be added as plain text. Code does not enforce them.
- **The team guidance.** Code reads the bullets under `## Areas every team covers`, and every roster must name an expert for each area. The rest is advice to the creator.

See [bootstrap.md](bootstrap.md).
