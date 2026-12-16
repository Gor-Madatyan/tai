"""PUT /environment stores the documents every run is judged against; GET /environment shows them.

The environment is the company's reference documents (text only: .md, .csv, .txt) and, for a
guided setup, an optional `pack.yaml` at the root. Pushing it calls no model: the team is
bootstrapped per run, from the environment and the manager's prompt (see tai.api.runs). The inputs
to be judged (product profiles, test ideas, anything that says what a good answer is) do not
belong here: a run whose prompt is found in an environment document is refused.
"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from tai.bootstrap.pack import PACK_ENTRY, TEXT_SUFFIXES, Environment, PackError, build_environment


class EnvironmentIn(BaseModel):
    """The environment as a flat map from relative path to UTF-8 text. Directories are implied by
    the paths; there are no directory entries and no binary files."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "bentonite",
                    "files": {
                        "data/02_raw_material.md": "# Raw material\n...",
                        "data/04_market/markets.csv": "market,size,...\n...",
                    },
                }
            ]
        }
    )

    name: str = Field(description="Human-readable name. Not part of `environment_id`.")
    files: dict[str, str] = Field(
        description=(
            f"Relative path -> file contents. Documents must end in {', '.join(TEXT_SUFFIXES)}; "
            f"an optional `{PACK_ENTRY}` at the root makes the setup guided. Paths use `/`, must be "
            "relative, have no `..` segments and may not start with `attachments/`."
        )
    )


router = APIRouter(prefix="/environment", tags=["environment"])


@router.put("")
def put_environment(body: EnvironmentIn, request: Request) -> dict:
    """Check and activate an environment, replacing the previous one. No model is called.
    Runs already started keep the environment they started with.

    `environment_id` is a SHA-256 of the canonical JSON of `files` (keys sorted). A path that is
    not a text document, an invalid `team:` or `phases:` section in pack.yaml, or a `sources`
    pattern that matches no file get 422."""
    try:
        env = build_environment(body.name, body.files)
    except PackError as e:
        raise HTTPException(422, str(e)) from None
    request.app.state.environment = env
    return {"environment_id": env.environment_id, "name": env.name, "files": len(env.files), "guided": env.guided}


def active(request: Request) -> Environment:
    env = request.app.state.environment
    if env is None:
        raise HTTPException(404, "no environment loaded: PUT /environment first")
    return env


@router.get("")
def get_environment(request: Request) -> dict:
    env = active(request)
    return {
        "environment_id": env.environment_id,
        "name": env.name,
        "paths": sorted(env.files),
        "guided": env.guided,
        "required_roles": [r.id for r in env.team.required_roles],
        "team_size": [env.team.min_agents, env.team.max_agents],
        "fixed_plan_owners": env.phases.plan.owners,
    }
