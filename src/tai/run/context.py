"""Builds the user message for one turn: the task, the idea, the documents and the run state.

The agent's system prompt (from the roster) says who it is; this message says what to do now
and gives everything it may use. Agents have no tools, so the documents are injected here:
the agent's own `sources`, or for the critic, the sources of the agents whose work it reviews.
"""

import json
from typing import Any

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import AgentSpec
from tai.orchestrator.phases import CHAIR_ID, CRITIC_ID, PHASE_BY_ID, PhaseId
from tai.run.schema import StepSpec
from tai.run.state import AgentRequest, RunState

RULES = """\
- Reply with one JSON object that matches the response schema. No text outside it.
- Write in English, even when the input or the documents are in Russian.
- Use only the idea text, the documents and the run state above. Do not invent facts, suppliers, \
prices or figures. Where data is missing, say so: add a number with kind `missing` and say what \
data or test would give it.
- Every number you state goes into `numbers` with a local id (n1, n2, ...), value, unit, kind and \
source. Claims and payload fields refer to numbers by id in `number_ids`; to reuse a number that \
is already in the ledger, cite its ledger id (e.g. t003.n1) instead of adding it again.
- Open an issue for a problem; resolve an open issue only with evidence. Refer to issues by id.
- Stay in your own area; leave other areas to the agents who own them.
- Never suggest contacting any company or supplier named in the data."""


def documents_for(pack: Pack, agent: AgentSpec, phase: PhaseId) -> list[str]:
    """Pack files injected into this agent's turn. The critic reviews other agents' work, so it
    gets the union of the sources of the experts in the phase."""
    if agent.id != CRITIC_ID:
        return agent.sources
    paths: set[str] = set(agent.sources)
    for a in pack.roster.members(phase):
        if a.id not in (CHAIR_ID, CRITIC_ID):
            paths.update(a.sources)
    return sorted(paths)


def build_user_message(
    pack: Pack,
    state: RunState,
    agent: AgentSpec,
    phase: PhaseId,
    spec: StepSpec,
    *,
    request: AgentRequest | None = None,
    extra: str | None = None,
) -> str:
    phase_spec = PHASE_BY_ID[phase]
    parts = [
        "# Your turn",
        f"Phase: `{phase}`: {phase_spec.purpose}",
        f"Step: `{spec.step}`. You are `{agent.id}` ({agent.name}).",
        "",
        "## Task",
        spec.task,
    ]
    if request is not None:
        parts += ["", f"Request {request.id} from `{request.from_agent}`:", f"> {request.question}"]
    if extra:
        parts += ["", extra]

    parts += ["", "## The idea", f"Source: {state.idea_source}", "<idea>", state.idea.strip(), "</idea>"]
    if state.brief is not None:
        parts += ["", "## Brief (from intake)", _json(state.brief)]

    docs = documents_for(pack, agent, phase)
    if docs:
        parts += ["", "## Documents"]
        parts += [f'<file path="{p}">\n{pack.files[p].strip()}\n</file>' for p in docs]

    parts += ["", "## Run state", "", "### Agents"]
    parts += [f"- `{a.id}`: {a.role}" for a in pack.roster.agents]
    parts += ["", "### Number ledger"]
    parts += [_number_line(n) for n in state.numbers.values()] or ["(empty)"]
    parts += ["", "### Open issues"]
    parts += [
        f"- {i.id} [{i.severity}] opened by `{i.opened_by}`"
        + (f" against `{i.against_agent}`" if i.against_agent else "")
        + f": {i.title}. {i.detail}"
        for i in state.open_issues()
    ] or ["(none)"]
    resolved = [i for i in state.issues if i.status == "resolved"]
    if resolved:
        parts += ["", "### Resolved issues"]
        parts += [f"- {i.id}: {i.title} ({i.history[-1].note})" for i in resolved]
    answered = [r for r in state.requests if r.status == "answered" and r.answer_turn is not None]
    if answered:
        parts += ["", "### Answered requests"]
        for r in answered:
            parts.append(f"- {r.id} `{r.from_agent}` asked `{r.to_agent}`: {r.question} (answer in turn t{r.answer_turn:03d})")
    parts += ["", "### Earlier turns"]
    parts += [_turn_block(t.n, t.phase, t.step, t.agent, t.message) for t in state.turns if t.status == "ok"] or ["(none)"]

    parts += ["", "## Rules", RULES]
    return "\n".join(parts)


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


def _number_line(n: Any) -> str:
    value = "missing" if n.value is None else f"{n.value:g} {n.unit}"
    return f"- {n.id}: {n.label} = {value} ({n.kind}; {n.source}; by `{n.by_agent}`)"


def _turn_block(n: int, phase: str, step: str, agent: str, msg: dict[str, Any] | None) -> str:
    """Compact view of an earlier turn: summary, claims and the step payload."""
    if msg is None:
        return ""
    lines = [f"#### t{n:03d} `{agent}` ({phase}/{step})", msg.get("summary", "")]
    for c in msg.get("claims", []):
        refs = f" [{', '.join(c['number_ids'])}]" if c["number_ids"] else ""
        lines.append(f"- {c['text']}{refs}")
    skip = {"summary", "claims", "numbers", "issues_opened", "issues_resolved", "needs", "brief"}
    for key, value in msg.items():
        if key not in skip:
            lines.append(f"{key}: {_json(value)}")
    return "\n".join(lines)
