"""Shared state of one run: the idea, the brief, the issue tracker, the number ledger, requests
between agents, the transcript and the turn counters.

Agents never see each other's raw replies; they see this state, rendered into their turn
message. `check_message` finds what a reply gets wrong against the state (unknown ids, a
number with no value but a kind other than missing); `apply_turn` folds a checked reply in:
it gives local number ids ledger ids, opens and resolves issues, and queues requests.

The state is saved as `<run_dir>/state.json` after every turn, for audit.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from tai.orchestrator.phases import CHAIR_ID, PhaseId, PhaseSettings, VerdictLabel
from tai.run.schema import NumberKind, Severity

STATE_FILE = "state.json"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class LedgerNumber(BaseModel):
    id: str
    label: str
    value: float | None
    unit: str
    kind: NumberKind
    source: str
    by_agent: str
    turn: int


class IssueEvent(BaseModel):
    turn: int
    agent: str
    action: Literal["opened", "resolved"]
    note: str


class Issue(BaseModel):
    id: str
    title: str
    detail: str
    severity: Severity
    opened_by: str
    against_agent: str | None
    status: Literal["open", "resolved"] = "open"
    history: list[IssueEvent] = Field(default_factory=list)


class AgentRequest(BaseModel):
    """A question one agent asked another (`needs`). Code decides whether to run it."""

    id: str
    from_agent: str
    to_agent: str
    question: str
    phase: PhaseId
    depth: int  # 1 for a question from a normal turn; +1 for each answer turn in the chain
    asked_turn: int
    status: Literal["queued", "answered", "dropped"] = "queued"
    answer_turn: int | None = None
    note: str = ""  # why it was dropped


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None


class TurnRecord(BaseModel):
    n: int  # 1-based, across the whole run
    phase: PhaseId
    step: str
    agent: str
    model: str  # requested model id
    answered_by: str | None = None  # model that actually answered
    status: Literal["ok", "failed"]
    attempts: int
    request_id: str | None = None  # set when this turn answers a request
    message: dict[str, Any] | None = None  # the reply after apply_turn (ledger ids, issue ids)
    errors: list[str] = Field(default_factory=list)  # one line per rejected attempt
    rejected: list[str] = Field(default_factory=list)  # the raw rejected replies (truncated), for audit
    usage: Usage = Field(default_factory=Usage)
    started: str
    finished: str


class CapReached(Exception):
    """A phase or agent turn cap would be exceeded. The phase runner decides what to do."""


class RunState(BaseModel):
    run_id: str
    pack_id: str
    idea: str  # the raw input, as given
    idea_source: str  # e.g. "data/01_product_profiles/P01_face_clay_mask.md", "sample:C" or "text"
    created: str = Field(default_factory=now)
    phase: PhaseId = PhaseId.INTAKE
    brief: dict[str, Any] | None = None
    numbers: dict[str, LedgerNumber] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    requests: list[AgentRequest] = Field(default_factory=list)
    turns: list[TurnRecord] = Field(default_factory=list)
    # phase -> agent -> turns taken (failed turns count too)
    turn_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    # Turn numbers handed out so far. Turns can run concurrently and are appended to `turns` only
    # when they finish, so `len(turns)` cannot number them (ledger ids t004.n1 would collide).
    turns_started: int = 0

    # Set by the orchestrator (tai.run.orchestrator).
    status: Literal["running", "done", "failed"] = "running"
    error: str | None = None  # why the run failed
    events: list[str] = Field(default_factory=list)  # skipped turns, dropped requests, ...
    screen_fails: list[dict[str, Any]] = Field(default_factory=list)  # fails the critic confirmed
    verdict_label: VerdictLabel | None = None
    verdict_method: Literal["screen_fail", "tally"] | None = None
    votes: list[dict[str, Any]] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)  # files written next to state.json

    # --- lookups --------------------------------------------------------------------------------

    def issue(self, issue_id: str) -> Issue | None:
        return next((i for i in self.issues if i.id == issue_id), None)

    def open_issues(self, severity: Severity | None = None) -> list[Issue]:
        return [i for i in self.issues if i.status == "open" and (severity is None or i.severity == severity)]

    def request(self, request_id: str) -> AgentRequest | None:
        return next((r for r in self.requests if r.id == request_id), None)

    def queued_requests(self, phase: PhaseId | None = None) -> list[AgentRequest]:
        return [r for r in self.requests if r.status == "queued" and (phase is None or r.phase == phase)]

    def phase_turns(self, phase: PhaseId) -> int:
        return sum(self.turn_counts.get(phase, {}).values())

    def agent_turns(self, phase: PhaseId, agent: str) -> int:
        return self.turn_counts.get(phase, {}).get(agent, 0)

    # --- caps -----------------------------------------------------------------------------------

    def check_caps(self, phase: PhaseId, agent: str, settings: PhaseSettings) -> None:
        if self.phase_turns(phase) >= settings.max_turns(phase):
            raise CapReached(f"phase {phase} has used its {settings.max_turns(phase)} turns")
        if self.agent_turns(phase, agent) >= settings.max_turns_per_agent:
            raise CapReached(f"{agent} has used its {settings.max_turns_per_agent} turns in {phase}")

    def start_turn(self) -> int:
        """Hand out the next turn number (1-based, unique even for concurrent turns)."""
        self.turns_started = max(self.turns_started, len(self.turns)) + 1
        return self.turns_started

    def count_turn(self, phase: PhaseId, agent: str) -> None:
        per_phase = self.turn_counts.setdefault(phase, {})
        per_phase[agent] = per_phase.get(agent, 0) + 1

    # --- checking and applying a reply ----------------------------------------------------------

    def check_message(
        self, msg: dict[str, Any], agent: str, roster_ids: set[str], request_id: str | None = None
    ) -> list[str]:
        """Problems with a schema-valid reply, as lines to send back to the agent. Empty = ok."""
        errors: list[str] = []
        local = [n["id"] for n in msg.get("numbers", [])]
        dupes = sorted({x for x in local if local.count(x) > 1})
        if dupes:
            errors.append(f"number ids {dupes} are used more than once in `numbers`")
        for n in msg.get("numbers", []):
            if n["value"] is None and n["kind"] != "missing":
                errors.append(f"number {n['id']} has no value; only kind `missing` may have value null")
            if n["value"] is not None and n["kind"] == "missing":
                errors.append(f"number {n['id']} is kind `missing` but has a value; use null or another kind")
            if not n["source"].strip():
                errors.append(f"number {n['id']} has an empty source")
        known = set(local) | set(self.numbers)
        for ref in sorted(set(_number_refs(msg)) - known):
            errors.append(f"number id {ref!r} is referenced but is neither in your `numbers` nor in the ledger")
        for r in msg.get("issues_resolved", []):
            # An issue already resolved is fine: a concurrent turn may have closed it first.
            if self.issue(r["issue_id"]) is None:
                errors.append(f"issue {r['issue_id']!r} is not an issue id")
        for i in msg.get("issues_opened", []):
            if i["against_agent"] is not None and i["against_agent"] not in roster_ids:
                errors.append(f"issue {i['title']!r}: against_agent {i['against_agent']!r} is not an agent id")
        for need in msg.get("needs", []):
            if need["agent"] not in roster_ids:
                errors.append(f"needs: {need['agent']!r} is not an agent id")
            elif need["agent"] in (agent, CHAIR_ID):
                errors.append(f"needs: you cannot ask {need['agent']!r}")
        if (vote := msg.get("vote")) is not None:
            for iid in vote["blocking_issues"]:
                issue = self.issue(iid)
                if issue is None or issue.status != "open" or issue.severity != "blocking":
                    errors.append(f"vote: {iid!r} is not an open blocking issue")
        if (check := msg.get("screen_check")) is not None:
            if check["result"] == "fail" and not any(c["status"] == "fail" for c in check["checks"]):
                errors.append("screen_check: result is fail but no check has status fail")
        if (answer := msg.get("answer")) is not None and answer["request_id"] != request_id:
            errors.append(f"answer.request_id must be {request_id!r}")
        return errors

    def apply_turn(
        self, record: TurnRecord, msg: dict[str, Any], settings: PhaseSettings, request: AgentRequest | None = None
    ) -> dict[str, Any]:
        """Fold a checked reply into the state. Returns the reply with ledger and issue ids."""
        t, agent = record.n, record.agent
        prefix = f"t{t:03d}."
        rename = {n["id"]: prefix + n["id"] for n in msg.get("numbers", [])}
        msg = _rename_number_refs(msg, rename)
        for n in msg.get("numbers", []):
            n["id"] = rename[n["id"]]
            self.numbers[n["id"]] = LedgerNumber(**n, by_agent=agent, turn=t)
        opened = []
        for i in msg.get("issues_opened", []):
            issue = Issue(
                id=f"I{len(self.issues) + 1}", opened_by=agent, **i,
                history=[IssueEvent(turn=t, agent=agent, action="opened", note=i["detail"])],
            )
            self.issues.append(issue)
            opened.append({"id": issue.id, **i})
        msg["issues_opened"] = opened
        for r in msg.get("issues_resolved", []):
            issue = self.issue(r["issue_id"])
            assert issue is not None
            if issue.status != "open":
                continue
            issue.status = "resolved"
            issue.history.append(IssueEvent(turn=t, agent=agent, action="resolved", note=r["note"]))
        depth = (request.depth + 1) if request else 1
        queued = []
        for need in msg.get("needs", []):
            req = AgentRequest(
                id=f"R{len(self.requests) + 1}", from_agent=agent, to_agent=need["agent"],
                question=need["question"], phase=record.phase, depth=depth, asked_turn=t,
            )
            if depth > settings.max_request_depth:
                req.status, req.note = "dropped", f"request chain deeper than {settings.max_request_depth}"
            self.requests.append(req)
            queued.append({"id": req.id, **need})
        if "needs" in msg:
            msg["needs"] = queued
        if request is not None:
            request.status, request.answer_turn = "answered", t
        if "brief" in msg:
            self.brief = msg["brief"]
        return msg

    # --- persistence ----------------------------------------------------------------------------

    def save(self, run_dir: Path) -> Path:
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / STATE_FILE
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return path

    @classmethod
    def load(cls, run_dir: Path) -> "RunState":
        return cls.model_validate(json.loads((run_dir / STATE_FILE).read_text(encoding="utf-8")))


def _number_refs(node: Any) -> list[str]:
    """Every id in a `number_ids` list anywhere in the message."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "number_ids" and isinstance(v, list):
                out += [x for x in v if isinstance(x, str)]
            else:
                out += _number_refs(v)
    elif isinstance(node, list):
        for x in node:
            out += _number_refs(x)
    return out


def _rename_number_refs(node: Any, rename: dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {
            k: [rename.get(x, x) for x in v] if k == "number_ids" and isinstance(v, list) else _rename_number_refs(v, rename)
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_rename_number_refs(x, rename) for x in node]
    return node
