"""Bootstrap: AGENT_CREATOR_MODEL designs the expert team for one run.

It runs at the start of every run, because the team depends on what is asked: the creator reads
the environment (the company's reference documents and, in a guided setup, pack.yaml), the
manager's prompt, the manager's notes on the team (prose, optional) and the files attached to the
prompt. It returns the agents, the speaking order, the owner of every plan field, each expert's
primary files, and the team notes it did not follow with the reasons.

One structured-output call. The JSON schema restricts `model` to the catalog's ids; everything
the schema cannot express (agent count, unique ids, required roles) is checked in code.
On a failed check the errors go back to the creator, up to MAX_ATTEMPTS calls in total.
An empty or cut-off completion (e.g. a reasoning runaway) is retried fresh with a new seed.
Agent max_tokens below the floor for their reasoning effort are raised in code, not rejected.

The creator also tags every expert with the phases it takes part in (screen, debate, plan) and
gives the order in which the experts speak in each of them; code checks the per-phase counts and
the orders, then sets the fixed phases of the built-in chair and critic. Code also checks that
the chair's and the critic's models have a context window of at least 128K tokens.
"""

import json
import logging
import re
from typing import Any

from pydantic import ValidationError

from tai.bootstrap.config import BootstrapConfig
from tai.bootstrap.roster import (
    ROSTER_CONTRACT,
    MAX_MAX_TOKENS,
    MAX_TOKENS_FLOOR_BY_EFFORT,
    MIN_BUILTIN_CONTEXT_TOKENS,
    MIN_MAX_TOKENS,
    REASONING_EFFORTS,
    SLUG,
    AgentSpec,
    Roster,
    TeamHints,
)
from tai.inference import ChatRequest, InferenceProvider, InferenceResponseError, JsonSchema, Message
from tai.orchestrator.phases import (
    PLAN_FIELDS,
    BUILTIN_IDS,
    CHAIR_ID,
    CRITIC_ID,
    BUILTIN_PHASES,
    PHASES,
    TAGGABLE_PHASES,
    PhaseId,
    describe_phases_for_creator,
)

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
TEMPERATURE = 0.2
SEED = 7  # attempt n uses SEED + n - 1, so a fresh retry does not repeat a runaway
# Output budget for the creator call (reasoning + roster JSON). A 9-agent roster is ~6-8K tokens;
# the rest is room for reasoning. Without a cap, one run reasoned for 8 minutes and returned nothing.
CREATOR_MAX_TOKENS = 32_000

CREATOR_SYSTEM = """\
You design a team of AI expert agents. The team will judge one product idea, sent by a manager \
as a prompt, against the environment (the company's reference documents), and produce a verdict \
and a plan. A deterministic orchestrator (code, not an LLM) runs the idea through fixed phases, \
one agent turn at a time. Agents have no tools. Each agent has one conversation for the whole \
run: your system prompt, then a first message with ALL the documents (the environment and any \
files attached to the prompt, with the agent's own primary files named), the rules and the \
prompt; then one message per turn with the task and what the chair passed on to it.

How the team talks:
- The `chair` runs the process. It opens every phase with a note for each member, and after \
every turn it moderates: it tells each agent what concerns it, assigns issues, routes questions, \
calls the critic, skips experts that have said enough, and ends a phase when no blocking issue \
is open. At the end of the debate code sets the verdict from the issue list (there are no \
votes) and the chair writes the reasons, the changes needed and each expert's final position.
- Experts know only the chair. An expert does not know that other experts or the critic exist; \
it sees the documents, its own turns and what the chair sends it. When it needs something from \
outside its area, it asks the chair, who finds an answer.
- The `critic` sees every turn and knows the whole team.

The phases, in order:
PHASES_TABLE

You get the team guidance (how to pick the specialists, and the areas every team covers), the \
environment's documents (in a guided setup also its pack.yaml, whose constraints are restated \
under "Team constraints"), the manager's prompt, the manager's notes on the team, the files \
attached to the prompt, and a model catalog.

The prompt is what the team will judge. Use it to decide which areas matter for this idea. Do \
not judge the idea yourself: no system prompt may restate the prompt's claims as facts, quote its \
figures or hint at the outcome; the experts judge it during the run.

The manager's notes on the team are preferences in prose: experts they want, areas to stress, \
roles to leave out. Follow them where the rules below allow, and list every note you did not \
follow in `team_notes_not_followed`, each with the reason (empty when there are no notes or all \
were followed). A note that asks for an area to be covered is met by an expert whose scope \
includes it; it need not get its own agent. The notes cannot:
- remove or rename `chair` or `critic`, change their jobs or their phases;
- take the team outside the size given under "Team constraints", use a model outside the \
catalog or above its per-model limits, or break a phase's limits;
- drop or change a role listed under required agents, or a plan field owner fixed there;
- leave an area of the team guidance uncovered;
- change the process: the phases, the caps, how the verdict label is set, the output files, \
the rule that every number is labelled, or the citation rules;
- give an agent tools or web access, let it contact a company or supplier, or let it present \
an estimate as a fact;
- decide or lean the verdict in advance (for example "make sure it passes" or "the critic \
should go easy"): system prompts never favour or oppose the idea.

Design the team:
- Follow the team guidance. `coverage` names, for every area it lists, the id of the expert \
whose scope includes it (never `chair` or `critic`); that expert's `role` and `system_prompt` \
name the area, and it takes part in the screen or the debate. The manager's notes cannot drop \
an area of the guidance.
- Each agent has one clear area of expertise that matters for judging ideas in this domain \
(for example technical feasibility, raw material, equipment and process, market and pricing, \
regulation, unit economics). Avoid overlap. Leave no important area uncovered.
- The team always includes the agent with id `chair` (listed under required agents). It adds \
no facts of its own: it writes the structured brief at intake, moderates every phase as \
described above, writes the verdict's reasons, changes and positions from the record (code sets \
the label), and writes the plan summary (code assembles the plan from the experts' plan fields). \
Its system prompt must say all of this, that it must never name one expert to another, and that \
its texts are short plain findings without hedging.
- System prompts describe the role, scope and expertise. Code gives the process rules in every \
turn (the verdict labels, issue statuses, how to cite, wording limits), so no system prompt may \
name a verdict label or restate those rules: they would go stale when the process changes.
- The team always includes the agent with id `critic` (it is listed under required agents). \
It does not judge the idea itself; it reviews every other agent's turns and finds weak \
assumptions, missing data, unsourced or mislabelled numbers, contradictions between agents and \
unsupported conclusions, attributing each problem to the agent it comes from; at the end of the \
debate it gives its final opinion on the verdict. Follow any catalog rules about the critic's model.
- `phases`: tag every agent other than `chair` and `critic` (the experts) with the phases it \
takes part in, from: TAGGABLE. Code sets the phases of `chair` and `critic`; give them an \
empty list. Every expert needs at least one phase and must meet each phase's limits above. \
Screeners are the experts whose area holds the hard constraints that can sink an idea outright \
(for example raw-material properties or mandatory regulation). Debaters are the experts whose \
judgement the verdict depends on. Planners are the experts who fill plan fields (see \
`plan_owners`; an owner is always a planner). One expert can be in several phases.
- `plan_owners`: for every plan field, the id of the expert that fills it in the plan. The \
owner must be tagged into `plan`. Give each field to the expert whose area produces it (for \
example price, competitor prices and sales volume to market and pricing; cost per unit and CAPEX \
to unit economics; process, equipment and capacity to process and equipment). Code works the \
payback out from the price, sales volume, cost and CAPEX. Owners fixed under \
"Team constraints" are returned as given.
- `sources`: for each expert, its primary files: the documents of its own area, as exact paths \
or folders ending in `/`, each matching at least one document. Empty for `chair` and `critic`. \
For a required agent whose primary files are fixed under "Team constraints", return those.
- `order`: for each of TAGGABLE, the ids of exactly the experts tagged into that phase, each \
once, in the order they should speak. Put first the experts whose findings the others build on \
(for example raw material and process before unit economics, which uses their figures).
- `id` is a short snake_case slug, unique in the team.
- `model` must be an id from the catalog's `models:` section, verbatim. Follow the catalog: \
its per-model notes, prices and every rule in it. Decide the roles first, from what this \
domain needs, then pick each role's model by the kind of work it does: start from the \
cheapest model whose strengths fit and whose weaknesses and avoid_for do not apply. \
Use a default-mapping entry only when the role really does that job; a similar name in \
another domain is not a match. Assign the strongest tier only when the catalog's \
escalation criteria are met, and fewer strong agents is better. The chair and the critic read \
every turn of a run, so their prompts grow the largest; their models need at least \
MIN_CONTEXT tokens of context. In `model_rationale`, name the kind of work, why no cheaper \
model fits, and (for the strongest tier) which escalation criteria hold.
- Set `max_tokens` (MIN_TOKENS to MAX_TOKENS) and `reasoning_effort` (low, medium or high) \
per agent, sized to its work and model; respect any catalog notes on verbosity or limits. \
Reasoning tokens count toward `max_tokens`, so the budget must cover thinking plus the answer: \
at least FLOOR_LOW for low, FLOOR_MEDIUM for medium and FLOOR_HIGH for high effort.

Each `system_prompt` must stand on its own (the agent sees nothing else from you) and must:
- set the agent's role and scope explicitly, and tell it to leave everything outside that \
scope alone; for an expert, do this WITHOUT naming other agents or saying that other experts \
exist (say "outside your area", not "the market analyst covers this"),
- name the agent's primary files (its `sources`), and the domain facts, constraints and data \
it should rely on; it gets every document, but should use the others only as background,
- for an expert, say that it works with the chair only, and asks the chair when it needs \
something outside its area,
- require that every number the agent states carries value, unit, kind and source, \
where kind is one of: fact (from the provided data, with the source cited), inference \
(derived, with the derivation stated), assumption (stated as such) or missing (needed but not available),
- forbid inventing facts or suppliers (a fact comes only from the documents or the idea; a \
figure the data lacks is a labelled assumption with its basis, which may be general industry \
knowledge stated as such, or missing), and forbid \
contacting any company or supplier,
- tell the agent to answer in the structure the orchestrator asks for in each turn message.
Write the prompts in English, concise but complete (roughly 150 to 400 words each).
"""
for _k, _v in {
    "MIN_TOKENS": MIN_MAX_TOKENS,
    "MAX_TOKENS": MAX_MAX_TOKENS,
    "FLOOR_LOW": MAX_TOKENS_FLOOR_BY_EFFORT["low"],
    "FLOOR_MEDIUM": MAX_TOKENS_FLOOR_BY_EFFORT["medium"],
    "FLOOR_HIGH": MAX_TOKENS_FLOOR_BY_EFFORT["high"],
    "PHASES_TABLE": describe_phases_for_creator(),
    "TAGGABLE": ", ".join(f"`{p}`" for p in TAGGABLE_PHASES),
    "MIN_CONTEXT": f"{MIN_BUILTIN_CONTEXT_TOKENS:,}",
}.items():
    CREATOR_SYSTEM = CREATOR_SYSTEM.replace(_k, str(_v))


def roster_schema(config: BootstrapConfig) -> dict[str, Any]:
    agent = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "snake_case slug, unique in the team"},
            "name": {"type": "string", "description": "short human-readable title"},
            "role": {"type": "string", "description": "one or two sentences: what this agent judges"},
            "model": {"type": "string", "enum": config.model_ids},
            "model_rationale": {"type": "string"},
            "max_tokens": {"type": "integer"},
            "reasoning_effort": {"type": "string", "enum": list(REASONING_EFFORTS)},
            "system_prompt": {"type": "string"},
            "phases": {
                "type": "array",
                "items": {"type": "string", "enum": [str(p) for p in TAGGABLE_PHASES]},
                "description": "phases this expert takes part in; empty for chair and critic",
            },
            "sources": {
                "type": "array",
                "items": {"type": "string"},
                "description": "this expert's primary files: document paths, or folders ending in `/`; empty for chair and critic",
            },
        },
        "required": [
            "id", "name", "role", "model", "model_rationale", "max_tokens", "reasoning_effort", "system_prompt",
            "phases", "sources",
        ],
        "additionalProperties": False,
    }
    order = {
        "type": "object",
        "description": "per phase: the ids of exactly the experts tagged into it, in speaking order",
        "properties": {str(p): {"type": "array", "items": {"type": "string"}} for p in TAGGABLE_PHASES},
        "required": [str(p) for p in TAGGABLE_PHASES],
        "additionalProperties": False,
    }
    owners = {
        "type": "object",
        "description": "plan field -> id of the expert (tagged into plan) that fills it",
        "properties": {f: {"type": "string"} for f in PLAN_FIELDS},
        "required": list(PLAN_FIELDS),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "team_rationale": {"type": "string", "description": "why this set of agents covers what the prompt needs judged"},
            "agents": {"type": "array", "items": agent},
            "order": order,
            "plan_owners": owners,
            "team_notes_not_followed": {
                "type": "array",
                "items": {"type": "string"},
                "description": "each manager's note on the team that was not followed, with the reason",
            },
            "coverage": {
                "type": "object",
                "description": "area of the team guidance -> id of the expert whose scope includes it",
                "properties": {area: {"type": "string"} for area in config.guidance.areas},
                "required": list(config.guidance.areas),
                "additionalProperties": False,
            },
        },
        "required": ["team_rationale", "agents", "order", "plan_owners", "team_notes_not_followed", "coverage"],
        "additionalProperties": False,
    }


def _user_message(
    config: BootstrapConfig, files: dict[str, str], hints: TeamHints, prompt: str, team_notes: str,
    fixed_owners: dict[str, str],
) -> str:
    if hints.required_roles:
        required = "\n".join(
            f"- id `{r.id}`: {r.description}"
            + (f" [phases fixed by the pack: {', '.join(r.phases)}; return exactly these]" if r.phases else "")
            + (f" [its primary files: {', '.join(r.sources)}]" if r.sources else "")
            for r in hints.required_roles
        )
    else:
        required = "(none)"
    documents = "\n\n".join(f'<file path="{p}">\n{files[p]}\n</file>' for p in sorted(files))
    owners = ", ".join(f"`{f}` -> `{a}`" for f, a in fixed_owners.items()) or "(none: you set every owner)"
    return f"""\
## Team guidance
<team_guidance>
{config.guidance.text.strip() or "(none)"}
</team_guidance>

## Model catalog
<model_catalog>
{config.catalog.text.strip()}
</model_catalog>

## Team constraints
- Number of agents: between {hints.min_agents} and {hints.max_agents}, inclusive.
- Agents that must exist, with exactly these ids:
{required}
- Primary files of every agent (all agents get all documents): {", ".join(hints.shared_sources) or "(none)"}
- Extra instructions from the pack author: {hints.instructions.strip() or "(none)"}
- Plan fields, each needing one owner: {", ".join(f"`{f}`" for f in PLAN_FIELDS)}
- Plan field owners fixed by the pack: {owners}

## Documents
Files under `attachments/` came with the prompt; the rest is the environment.

{documents}

## The manager's prompt (the idea to judge)
<prompt>
{prompt.strip()}
</prompt>

## The manager's notes on the team
<team_notes>
{team_notes.strip() or "(none)"}
</team_notes>
"""


# Verdict labels in a role prompt go stale when the process changes; code supplies them per turn.
_PROCESS_WORDS = re.compile(r"\b(?:valid_with_changes|not_valid|valid with changes|not valid|conditional(?:ly)?)\b", re.IGNORECASE)


def validate_roster(
    data: Any, config: BootstrapConfig, hints: TeamHints, files: dict[str, str] | None = None,
    fixed_owners: dict[str, str] | None = None,
) -> list[str]:
    """Return human-readable problems; empty means the roster is acceptable. `files`: the run's
    documents, to check the experts' `sources` (None: not checked). `fixed_owners`: plan field
    owners the pack fixes, which the creator's `plan_owners` need not match."""
    if not isinstance(data, dict) or not isinstance(data.get("agents"), list):
        return ["top level must be an object with an `agents` array"]
    errors: list[str] = []
    agents = data["agents"]
    if not (hints.min_agents <= len(agents) <= hints.max_agents):
        errors.append(f"team has {len(agents)} agents; need {hints.min_agents} to {hints.max_agents}")
    ids: list[str] = []
    allowed = set(config.model_ids)
    for i, a in enumerate(agents):
        try:
            spec = AgentSpec.model_validate(a)
        except ValidationError as e:
            errors.append(f"agents[{i}] is malformed: {e}")
            continue
        ids.append(spec.id)
        if not SLUG.match(spec.id):
            errors.append(f"agents[{i}].id {spec.id!r} is not a snake_case slug (2-40 chars, starts with a letter)")
        if spec.model not in allowed:
            errors.append(f"agent {spec.id!r} uses model {spec.model!r}, which is not in the catalog")
        if not (MIN_MAX_TOKENS <= spec.max_tokens <= MAX_MAX_TOKENS):
            errors.append(
                f"agent {spec.id!r} max_tokens {spec.max_tokens} is outside {MIN_MAX_TOKENS}..{MAX_MAX_TOKENS}"
            )
        if len(spec.system_prompt.split()) < 50:
            errors.append(f"agent {spec.id!r} has a system_prompt that is too short to stand on its own")
        if m := _PROCESS_WORDS.search(spec.system_prompt):
            errors.append(
                f"agent {spec.id!r}: its system_prompt names {m.group(0)!r}. Code sets the verdict label and gives the "
                "process rules in every turn; describe the role, scope and expertise only"
            )
    used = [a.get("model") for a in agents if isinstance(a, dict)]
    for model_id, cap in config.catalog.max_agents_per_model.items():
        if used.count(model_id) > cap:
            errors.append(f"{used.count(model_id)} agents use {model_id}; the catalog allows at most {cap}")
    dupes = sorted({x for x in ids if ids.count(x) > 1})
    if dupes:
        errors.append(f"duplicate agent ids: {dupes}")
    missing = [r.id for r in hints.required_roles if r.id not in ids]
    if missing:
        errors.append(f"required agent ids are missing: {missing}")
    errors += _phase_errors(agents, hints.pinned_phases())
    errors += _order_errors(data.get("order"), agents, hints.pinned_phases())
    errors += _owner_errors(data.get("plan_owners"), agents, hints.pinned_phases(), fixed_owners or {})
    errors += _coverage_errors(data.get("coverage"), agents, config.guidance.areas, hints.pinned_phases())
    if files is not None:
        errors += _source_errors(agents, files, hints)
    for a in agents:
        if isinstance(a, dict) and a.get("id") in (CHAIR_ID, CRITIC_ID) and a.get("model") in allowed:
            ctx = config.catalog.context_tokens.get(a["model"])
            if ctx is None:
                errors.append(f"agent {a['id']!r}: the catalog gives no context_tokens for {a['model']}; pick a model that states it")
            elif ctx < MIN_BUILTIN_CONTEXT_TOKENS:
                errors.append(
                    f"agent {a['id']!r} uses {a['model']} with {ctx} context tokens; the chair and the critic "
                    f"need at least {MIN_BUILTIN_CONTEXT_TOKENS}"
                )
    return errors


def _coverage_errors(
    coverage: Any, agents: list[Any], areas: tuple[str, ...], pinned: dict[str, list[PhaseId]]
) -> list[str]:
    """Every area of the team guidance is covered by an expert of the team that judges it (screen or
    debate) and is told so: its role or system prompt names the area. Bench 1512e had no one for
    safety and regulation (the creator chose a market-access and a channel expert), and nobody
    examined heavy metals or dust."""
    if not areas:
        return []
    if not isinstance(coverage, dict):
        return [f"`coverage` must map each area of the team guidance to an expert id: {list(areas)}"]
    tagged = _tagged(agents, pinned)
    judging = set(tagged.get(str(PhaseId.SCREEN), [])) | set(tagged.get(str(PhaseId.DEBATE), []))
    by_id = {a["id"]: a for a in agents if isinstance(a, dict) and isinstance(a.get("id"), str)}
    errors = []
    for area in areas:
        who = coverage.get(area)
        if not who:
            errors.append(f"coverage: no expert covers {area!r}; every area of the team guidance needs one")
        elif who not in by_id or who in BUILTIN_IDS:
            errors.append(f"coverage[{area!r}] = {who!r} is not an expert of the team")
        elif who not in judging:
            errors.append(f"coverage[{area!r}] = {who!r}, which takes part in neither the screen nor the debate")
        elif not _names_area(area, f"{by_id[who].get('role', '')} {by_id[who].get('system_prompt', '')}"):
            errors.append(f"coverage[{area!r}] = {who!r}, but its role and system_prompt do not name {area!r}; "
                          "say in them that the area is its own")
    return errors


def _names_area(area: str, text: str) -> bool:
    """Whether `text` names some word of `area` (a word of four letters or more, matched on its first
    six letters, so 'regulation' is named by 'regulatory')."""
    words = [w for w in re.findall(r"[a-z]+", area.casefold()) if len(w) >= 4]
    return not words or any(re.search(rf"\b{re.escape(w[:6])}", text, re.IGNORECASE) for w in words)


def _tagged(agents: list[Any], pinned: dict[str, list[PhaseId]]) -> dict[str, list[str]]:
    """Taggable phase -> experts tagged into it (pack-pinned tags win over the creator's)."""
    tagged: dict[str, list[str]] = {str(p): [] for p in TAGGABLE_PHASES}
    for a in agents:
        if not isinstance(a, dict) or a.get("id") in BUILTIN_IDS:
            continue
        phases = [str(ph) for ph in pinned[a["id"]]] if a.get("id") in pinned else a.get("phases")
        for ph in set(phases or []) if isinstance(phases, list) else ():
            if ph in tagged:
                tagged[ph].append(a.get("id"))
    return tagged


def _owner_errors(
    owners: Any, agents: list[Any], pinned: dict[str, list[PhaseId]], fixed: dict[str, str]
) -> list[str]:
    if not isinstance(owners, dict):
        return ["`plan_owners` must be an object with one expert id per plan field: " + ", ".join(PLAN_FIELDS)]
    planners = set(_tagged(agents, pinned)[str(PhaseId.PLAN)])
    bad = [f"{f}={owners.get(f)!r}" for f in PLAN_FIELDS if f not in fixed and owners.get(f) not in planners]
    if bad:
        return [f"plan_owners: {', '.join(bad)}; every owner must be an expert tagged into `plan`: {sorted(planners)}"]
    return []


def _source_errors(agents: list[Any], files: dict[str, str], hints: TeamHints) -> list[str]:
    fixed = hints.role_sources()
    errors = []
    for a in agents:
        if not isinstance(a, dict) or a.get("id") in BUILTIN_IDS or a.get("id") in fixed:
            continue  # code sets these agents' primary files
        for pat in a.get("sources") or []:
            if not any(p == pat or (pat.endswith("/") and p.startswith(pat)) for p in files):
                errors.append(f"agent {a.get('id')!r}: source {pat!r} matches no document; use a path from the documents")
    return errors


def _order_errors(order: Any, agents: list[Any], pinned: dict[str, list[PhaseId]]) -> list[str]:
    if not isinstance(order, dict):
        return ["`order` must be an object with one list per phase: " + ", ".join(str(p) for p in TAGGABLE_PHASES)]
    errors = []
    for phase, experts in _tagged(agents, pinned).items():
        got = order.get(phase)
        if not isinstance(got, list) or sorted(map(str, got)) != sorted(experts):
            errors.append(
                f"order.{phase} must list exactly the experts tagged into `{phase}`, each once: "
                f"{sorted(experts)}; you gave {got}"
            )
    return errors


def _phase_errors(agents: list[Any], pinned: dict[str, list[PhaseId]]) -> list[str]:
    """Check expert phase tags (pack-pinned tags win over the creator's) against each phase's limits."""
    errors: list[str] = []
    tagged: dict[str, list[str]] = {str(p): [] for p in TAGGABLE_PHASES}
    for a in agents:
        if not isinstance(a, dict) or a.get("id") in BUILTIN_IDS:
            continue  # built-in phases are set by code; malformed agents are reported above
        phases = [str(ph) for ph in pinned[a["id"]]] if a.get("id") in pinned else a.get("phases")
        if not isinstance(phases, list) or not phases:
            errors.append(f"expert {a.get('id')!r} has no phases; tag it with at least one of {list(tagged)}")
            continue
        for ph in set(phases):
            if ph in tagged:
                tagged[ph].append(a.get("id"))
    for spec in PHASES:
        if spec.tagging is None:
            continue
        n = len(tagged[spec.id])
        if n < spec.tagging.min:
            errors.append(f"phase `{spec.id}` has {n} expert(s) tagged; it needs at least {spec.tagging.min}")
        if spec.tagging.max is not None and n > spec.tagging.max:
            errors.append(
                f"phase `{spec.id}` has {n} experts tagged ({tagged[spec.id]}); it allows at most {spec.tagging.max}"
            )
    return errors


def assign_phases(agents: list[AgentSpec], pinned: dict[str, list[PhaseId]] | None = None) -> list[AgentSpec]:
    """Set the fixed phases of chair and critic, apply pack-pinned phases, and dedupe and order
    the remaining expert tags by phase order."""
    order = [p.id for p in PHASES]
    pinned = pinned or {}
    out = []
    for a in agents:
        if a.id in BUILTIN_IDS:
            phases = list(BUILTIN_PHASES[a.id])
        elif a.id in pinned:
            if sorted(a.phases) != sorted(pinned[a.id]):
                log.info("agent %s: phases %s -> %s (pinned by pack)", a.id, a.phases, pinned[a.id])
            phases = list(pinned[a.id])
        else:
            phases = sorted(set(a.phases), key=order.index)
        out.append(a.model_copy(update={"phases": phases}))
    return out


class RosterCreationError(Exception):
    pass


def apply_token_floors(agents: list[AgentSpec]) -> list[AgentSpec]:
    """Raise each agent's max_tokens to the floor for its reasoning effort."""
    out = []
    for a in agents:
        floor = MAX_TOKENS_FLOOR_BY_EFFORT[a.reasoning_effort]
        if a.max_tokens < floor:
            log.info("agent %s: max_tokens %d -> %d (floor for %s effort)", a.id, a.max_tokens, floor, a.reasoning_effort)
            a = a.model_copy(update={"max_tokens": floor})
        out.append(a)
    return out


async def create_roster(
    provider: InferenceProvider,
    config: BootstrapConfig,
    files: dict[str, str],
    hints: TeamHints,
    *,
    prompt: str,
    team_notes: str = "",
    fixed_owners: dict[str, str] | None = None,
) -> Roster:
    """Design the team for one run. `files`: every document the agents will get (the environment
    with pack.yaml, and the attachments under `attachments/`)."""
    fixed_owners = dict(fixed_owners or {})
    model = provider.chat_model(config.creator_model)
    schema = JsonSchema(name="agent_roster", schema=roster_schema(config))
    messages = [
        Message.system(CREATOR_SYSTEM),
        Message.user(_user_message(config, files, hints, prompt, team_notes, fixed_owners)),
    ]

    errors: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        request = ChatRequest(
            messages=messages,
            temperature=TEMPERATURE,
            seed=SEED + attempt - 1,
            max_tokens=CREATOR_MAX_TOKENS,
            json_schema=schema,
        )
        try:
            resp = await model.complete(request)
        except InferenceResponseError as e:  # e.g. empty completion after hitting the token limit
            errors = [f"no usable completion: {e}"]
            log.warning("roster attempt %d/%d failed: %s", attempt, MAX_ATTEMPTS, e)
            continue  # nothing to show the creator; retry the same conversation with a new seed
        if resp.finish_reason == "length":
            errors = [f"completion cut off at the {CREATOR_MAX_TOKENS}-token limit"]
            log.warning("roster attempt %d/%d cut off at max_tokens", attempt, MAX_ATTEMPTS)
            continue  # truncated JSON is useless as feedback; retry fresh
        try:
            data = json.loads(resp.content)
        except json.JSONDecodeError as e:
            errors = [f"response is not valid JSON: {e}"]
        else:
            errors = validate_roster(data, config, hints, files, fixed_owners)
            if not errors:
                return Roster(
                    contract=ROSTER_CONTRACT,
                    creator_model=resp.model,
                    team_rationale=data["team_rationale"],
                    order={PhaseId(p): list(ids) for p, ids in data["order"].items()},
                    plan_owners={f: fixed_owners.get(f, data["plan_owners"][f]) for f in PLAN_FIELDS},
                    team_notes_not_followed=list(data["team_notes_not_followed"]),
                    coverage=dict(data.get("coverage") or {}),
                    agents=assign_phases(
                        apply_token_floors([AgentSpec.model_validate(a) for a in data["agents"]]),
                        hints.pinned_phases(),
                    ),
                )
        log.warning("roster attempt %d/%d rejected: %s", attempt, MAX_ATTEMPTS, errors)
        messages += [
            Message.assistant(resp.content),
            Message.user(
                "The roster was rejected. Fix these problems and return the full roster again:\n"
                + "\n".join(f"- {e}" for e in errors)
            ),
        ]
    raise RosterCreationError(f"no valid roster after {MAX_ATTEMPTS} attempts: {errors}")
