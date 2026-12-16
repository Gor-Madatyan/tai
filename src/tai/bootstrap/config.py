"""Bootstrap settings.

AGENT_CREATOR_MODEL   OpenRouter model id that designs the agent team.
AGENT_MODEL_PROFILE   Picks a catalog by profile: prod (default) = config/model_catalog.yaml,
                      otherwise config/model_catalog.<profile>.yaml (dev, smoke).
AGENT_MODEL_CATALOG   Explicit path to the model catalog YAML. Wins over AGENT_MODEL_PROFILE.
AGENT_TEAM_GUIDANCE   Path to the team guidance (markdown) the creator reads at every bootstrap;
                      default config/team_guidance.md. Required: a bootstrap without it fails.

The catalog has no fixed schema. Code reads only the ids under `models:` (the allowlist), each
model's optional `context_tokens` (the chair and the critic need at least 128K) and the
optional `max_agents_per_model:` mapping (model id -> hard cap on agents using it).
The creator gets the whole file word for word: per-model notes, the model for each job
(`assign_by_job`) and rules, so you can extend the catalog without code changes.

The team guidance is markdown, also given to the creator word for word. Code reads one thing from
it: the bullets `- **area**: ...` under the heading `## Areas every team covers`. The creator must
name the expert covering each area (`coverage`), and the roster is checked against them.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CATALOG_DIR = "config"
DEFAULT_CATALOG_PATH = f"{CATALOG_DIR}/model_catalog.yaml"
PROD_PROFILE = "prod"
DEFAULT_GUIDANCE_PATH = f"{CATALOG_DIR}/team_guidance.md"
AREAS_HEADING = "Areas every team covers"


def catalog_path_from_env() -> str:
    if explicit := os.environ.get("AGENT_MODEL_CATALOG", "").strip():
        return explicit
    profile = os.environ.get("AGENT_MODEL_PROFILE", "").strip().lower()
    if not profile or profile == PROD_PROFILE:
        return DEFAULT_CATALOG_PATH
    if not profile.isidentifier():
        raise BootstrapConfigError(f"AGENT_MODEL_PROFILE {profile!r} is not a valid profile name")
    return f"{CATALOG_DIR}/model_catalog.{profile}.yaml"


class BootstrapConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ModelCatalog:
    text: str  # the file as written, shown to the creator
    model_ids: tuple[str, ...]
    max_agents_per_model: dict[str, int] = field(default_factory=dict)
    context_tokens: dict[str, int] = field(default_factory=dict)  # model id -> context window, where given

    @classmethod
    def parse(cls, text: str) -> "ModelCatalog":
        try:
            doc: Any = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise BootstrapConfigError(f"model catalog is not valid YAML: {e}") from None
        models = doc.get("models") if isinstance(doc, dict) else None
        if not isinstance(models, dict) or not models:
            raise BootstrapConfigError("model catalog needs a non-empty `models:` mapping of model id -> notes")
        if not all(isinstance(k, str) and k for k in models):
            raise BootstrapConfigError("model catalog `models:` keys must be model id strings")
        caps = doc.get("max_agents_per_model") or {}
        if not isinstance(caps, dict) or not all(
            k in models and isinstance(v, int) and not isinstance(v, bool) and v >= 0 for k, v in caps.items()
        ):
            raise BootstrapConfigError(
                "model catalog `max_agents_per_model:` must map catalog model ids to integers >= 0"
            )
        context: dict[str, int] = {}
        for model_id, notes in models.items():
            value = notes.get("context_tokens") if isinstance(notes, dict) else None
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise BootstrapConfigError(f"model catalog: `context_tokens` of {model_id} must be a positive integer")
            context[model_id] = value
        return cls(text=text, model_ids=tuple(models), max_agents_per_model=dict(caps), context_tokens=context)

    @classmethod
    def load(cls, path: str | Path) -> "ModelCatalog":
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as e:
            raise BootstrapConfigError(f"cannot read model catalog {str(path)!r}: {e}") from None
        return cls.parse(text)


@dataclass(frozen=True)
class TeamGuidance:
    """What the creator is told about picking the specialists (config/team_guidance.md)."""

    text: str = ""  # the file as written, shown to the creator
    areas: tuple[str, ...] = ()  # the areas every team covers, from the `## Areas every team covers` bullets

    @classmethod
    def parse(cls, text: str) -> "TeamGuidance":
        section = re.search(rf"^##\s+{AREAS_HEADING}\s*$(.*?)(?=^##\s|\Z)", text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
        if section is None:
            raise BootstrapConfigError(f"team guidance needs a `## {AREAS_HEADING}` section")
        areas = tuple(" ".join(m.group(1).split()).casefold()
                      for m in re.finditer(r"^\s*[-*]\s+\*\*(.+?)\*\*", section.group(1), re.MULTILINE))
        if not areas:
            raise BootstrapConfigError(f"team guidance: `## {AREAS_HEADING}` lists no `- **area**: ...` bullets")
        if len(set(areas)) != len(areas):
            raise BootstrapConfigError(f"team guidance: an area is listed twice in {list(areas)}")
        return cls(text=text, areas=areas)

    @classmethod
    def load(cls, path: str | Path) -> "TeamGuidance":
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as e:
            raise BootstrapConfigError(f"cannot read team guidance {str(path)!r}: {e}") from None
        return cls.parse(text)


def guidance_path_from_env() -> str:
    return os.environ.get("AGENT_TEAM_GUIDANCE", "").strip() or DEFAULT_GUIDANCE_PATH


@dataclass(frozen=True)
class BootstrapConfig:
    creator_model: str
    catalog: ModelCatalog
    guidance: TeamGuidance = field(default_factory=TeamGuidance)

    def __post_init__(self) -> None:
        if not self.creator_model:
            raise BootstrapConfigError("AGENT_CREATOR_MODEL is empty")

    @property
    def model_ids(self) -> list[str]:
        return list(self.catalog.model_ids)

    @classmethod
    def from_env(cls) -> "BootstrapConfig":
        creator = os.environ.get("AGENT_CREATOR_MODEL", "")
        if not creator:
            raise BootstrapConfigError("AGENT_CREATOR_MODEL is not set")
        return cls(creator, ModelCatalog.load(catalog_path_from_env()), TeamGuidance.load(guidance_path_from_env()))
