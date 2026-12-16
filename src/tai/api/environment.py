"""PUT /environment stores the documents every run is judged against; GET shows them, PATCH adds or
removes documents, DELETE unloads them.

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

    name: str = Field(default="reference documents", description="Optional display label. Not part of `environment_id`.")
    files: dict[str, str] = Field(
        description=(
            f"Relative path -> file contents. Documents must end in {', '.join(TEXT_SUFFIXES)}. Paths use "
            "`/`, must be relative, have no `..` segments and may not start with `attachments/`."
        )
    )


class EnvironmentPatch(BaseModel):
    """Changes to the active environment: documents to add or replace, documents to remove, a new name."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"files": {"data/new_quote.md": "# Quote\n..."}, "remove": ["data/old.md"]}]}
    )

    name: str | None = Field(default=None, description="New display name; omitted keeps the current one.")
    files: dict[str, str] = Field(default_factory=dict, description="Documents to add, or to replace if the path exists.")
    remove: list[str] = Field(default_factory=list, description="Paths to remove. Each must be in the active environment.")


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


@router.patch("")
def patch_environment(body: EnvironmentPatch, request: Request) -> dict:
    """Change the active environment without sending it all again: remove documents by path, add or
    replace others, rename it. The result is checked like a PUT and gets a new `environment_id`.
    Runs already started keep the environment they started with. 404 if none is loaded; 422 for a
    path to remove that is not loaded, a bad new path, or a result with no documents (use DELETE)."""
    env = active(request)
    unknown = [p for p in body.remove if p not in env.files]
    if unknown:
        raise HTTPException(422, f"not in the environment: {', '.join(unknown)}")
    files = {p: t for p, t in env.files.items() if p not in body.remove} | body.files
    try:
        new = build_environment(body.name or env.name, files)
    except PackError as e:
        raise HTTPException(422, str(e)) from None
    request.app.state.environment = new
    return {"environment_id": new.environment_id, "name": new.name, "files": len(new.files)}


@router.delete("", status_code=204)
def delete_environment(request: Request) -> None:
    """Unload the environment. Runs already started keep theirs; new runs get 404 until one is loaded."""
    active(request)
    request.app.state.environment = None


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
        "sizes": {p: len(t.encode()) for p, t in sorted(env.files.items())},
    }
