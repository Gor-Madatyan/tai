# tai

## Configuration

| Env var | Meaning |
|---------|---------|
| `OPENROUTER_API_KEY` | OpenRouter key. |
| `OPENROUTER_TIMEOUT` | Seconds to wait for one model response (default 600), or `none` to wait indefinitely. Connecting always times out after 10 s. |
| `AGENT_CREATOR_MODEL` | Model that designs the expert team when a pack is pushed. |
| `AGENT_MODEL_PROFILE` | `prod` (default) uses `config/model_catalog.yaml`. `dev` uses `config/model_catalog.dev.yaml` (deepseek everywhere, free Meta model as Critic). `smoke` uses `config/model_catalog.smoke.yaml` (free Meta model only, for plumbing tests). |
| `AGENT_MODEL_CATALOG` | Explicit path to a model catalog YAML. Wins over `AGENT_MODEL_PROFILE`. Relative to the working directory. |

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

Every team has two built-in agents. Code adds them to `required_roles` even when the pack doesn't list them. A pack can list either one to reword its description, but cannot remove it. Both count toward `max_agents`.

- `chair` runs the process. It does not vote and adds no facts of its own. It writes the structured brief, explains the verdict and assembles the plan.
- `critic` does not judge the idea itself. It reviews the other agents' outputs for weak assumptions, missing data, unsourced numbers and contradictions.

The creator tags every other agent (an *expert*) with the phases it takes part in. Code checks the counts and retries on a violation, like any other roster error. Code fixes the phases of `chair` and `critic`. See [Phases](#phases).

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
  instructions: |        # free-text guidance for the creator
    Prefer an agent dedicated to raw-material quality.
```

Response:

```json
{
  "pack_id": "sha256:…", "name": "bentonite", "files": 2,
  "roster": {
    "creator_model": "…", "team_rationale": "…",
    "agents": [{ "id": "critic", "name": "…", "role": "…", "model": "…", "model_rationale": "…", "max_tokens": 4000, "reasoning_effort": "medium", "system_prompt": "…", "phases": ["screen", "debate", "plan"] }]
  }
}
```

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
| `screen`  | 1–2 tagged experts + critic | checks -> critic confirms each fail | a confirmed fail skips the debate (not_valid) | |
| `debate`  | ≥2 tagged experts + critic | openings -> up to `max_rounds` rounds -> votes | rounds stop early when no blocking issue is open | |
| `verdict` | chair | code tallies the votes, chair explains | not_valid ends the run | `verdict.json` |
| `plan`    | ≥1 tagged expert + critic + chair | drafts -> critic review -> revise (×`max_revisions`) -> chair assembles | | `plan.json` |

Verdict labels are `valid`, `conditional` and `not_valid`. Only debate experts vote. The critic and the chair do not. Code computes the label, and the chair cannot change it:

1. If any `not_valid` vote names an open blocking issue, the verdict is `not_valid`.
2. Otherwise the most common label wins. A tie goes to the more cautious label.

The caps live in an optional `phases:` section of `pack.yaml`. Code has defaults and hard ceilings. An invalid section returns `422`.

```yaml
phases:
  max_turns_per_agent: 8   # per agent per phase, default 8, ceiling 15
  max_request_depth: 2     # chain of agent-to-agent requests, default 2, ceiling 3
  intake:  { max_turns: 2 }
  screen:  { max_turns: 8 }
  debate:  { max_rounds: 3, max_turns: 50 }   # max_rounds ceiling 5
  verdict: { max_turns: 2 }
  plan:    { max_revisions: 1, max_turns: 30 } # max_revisions ceiling 2
```

The `max_turns` ceiling is 80 for every phase.

### `GET /pack`

Returns `pack_id`, `name`, the sorted list of `paths`, a short list of `agents` (`id`, `name`, `model`, `phases`) and the effective phase settings (`phases`) for the active pack. Returns `404` if no pack is loaded.

### `GET /pack/roster`

Returns the full roster of the active pack, including every system prompt. Returns `404` if no pack is loaded.
