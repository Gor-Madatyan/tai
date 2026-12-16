"""PUT /environment stores the documents every run is judged against; GET /environment shows them.

The environment is the company's reference documents (text only: .md, .csv, .txt). Pushing it
calls no model: the team is bootstrapped per run, from the environment and the manager's prompt
and team notes (see tai.api.runs). The inputs to be judged (product profiles, test ideas, anything that says what a good answer is) do not
belong here: a run whose prompt is found in an environment document is refused.
"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from tai.bootstrap.pack import TEXT_SUFFIXES, Environment, PackError, build_environment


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
            f"Relative path -> file contents. Documents must end in {', '.join(TEXT_SUFFIXES)}. Paths use "
            "`/`, must be relative, have no `..` segments and may not start with `attachments/`."
        )
    )


router = APIRouter(prefix="/environment", tags=["environment"])


@router.put("")
def put_environment(body: EnvironmentIn, request: Request) -> dict:
    """Check and activate an environment, replacing the previous one. No model is called.
    Runs already started keep the environment they started with.

    `environment_id` is a SHA-256 of the canonical JSON of `files` (keys sorted). No documents, or
    a path that is not a safe relative path to a text document, get 422."""
    try:
        env = build_environment(body.name, body.files)
    except PackError as e:
        raise HTTPException(422, str(e)) from None
    request.app.state.environment = env
    return {"environment_id": env.environment_id, "name": env.name, "files": len(env.files)}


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
    }
