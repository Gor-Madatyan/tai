# tai

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `OPENROUTER_TIMEOUT` | Seconds to wait for one model response (default 600), or `none` to wait indefinitely. Connecting always times out after 10 s. |
| `AGENT_CREATOR_MODEL` | Model that designs the expert team when a pack is pushed. |
| `AGENT_MODEL_CATALOG` | Path to the model catalog YAML. Default `config/model_catalog.yaml`, relative to the working directory. |

The model catalog ([config/model_catalog.yaml](config/model_catalog.yaml)) has no fixed schema. Code reads only the ids under `models:`, which become the only models the creator can assign. The creator gets the whole file word for word: per-model notes, `rules`, `default_mapping` and `fallback_chain`. You can add notes or rules without changing code.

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

Code checks the result: the agent count, unique snake_case ids, required roles present, models in the catalog, `max_tokens` at most 32000, and prompts that are not too short. If a check fails, the errors go back to the creator, up to 3 attempts. An empty or cut-off creator response (its output is capped at 32K tokens) is retried with a new seed. Because reasoning tokens count toward `max_tokens`, code raises any agent's `max_tokens` to a floor for its reasoning effort: 1000 for low, 2000 for medium, 4000 for high. If bootstrap still fails, the request returns `502` and the previous pack stays active. The roster is kept in memory with the pack, so every push runs bootstrap again.

Every team always has an agent with id `critic`. It does not judge the idea itself; it reviews the other agents' outputs for weak assumptions, missing data, unsourced numbers and contradictions. Code adds it to `required_roles` even when the pack doesn't list it. A pack can list `critic` to reword its description, but cannot remove it. It counts toward `max_agents`.

`pack.yaml` can have an optional `team:` section. An invalid section returns `422`.

```yaml
team:
  min_agents: 3          # default 3
  max_agents: 7          # default 7, hard cap 12
  required_roles:        # agents that must exist with exactly these ids
    - id: critic
      description: Finds weak assumptions and missing data
  instructions: |        # free-text guidance for the creator
    Prefer an agent dedicated to raw-material quality.
```

Response:

```json
{
  "pack_id": "sha256:…", "name": "bentonite", "files": 2,
  "roster": {
    "creator_model": "…", "team_rationale": "…",
    "agents": [{ "id": "critic", "name": "…", "role": "…", "model": "…", "model_rationale": "…", "max_tokens": 4000, "reasoning_effort": "medium", "system_prompt": "…" }]
  }
}
```

`pack_id` is the SHA-256 of `files` serialised as canonical JSON (sorted keys, no whitespace). The same files always give the same id.

### `GET /pack`

Returns `pack_id`, `name`, the sorted list of `paths` and a short list of `agents` (`id`, `name`, `model`) for the active pack. Returns `404` if no pack is loaded.

### `GET /pack/roster`

Returns the full roster of the active pack, including every system prompt. Returns `404` if no pack is loaded.
