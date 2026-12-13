"""State of one run: the idea, the brief, the issue list, the number ledger, the questions to
the chair, every agent's message pool and inbox, the turns and the turn counters.

Each agent has its own message pool, which only grows (see tai.run.context). What an agent is
told between two of its turns waits in its inbox and is delivered with its next turn: the
chair's notes, answers to its questions, and for the chair and the critic every other agent's
turn. `check_message` finds what a reply gets wrong against the state and the rules of its turn
(`TurnRules`); `apply_turn` folds a checked reply in: it gives local number ids ledger ids,
opens and updates issues, and fills inboxes.

The state lives in memory during a run. It is saved as `<run_dir>/state.json` once, when the run
ends or fails, for the audit trail. There is no resume.
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from tai.orchestrator.phases import CHAIR_ID, CRITIC_ID, PhaseId, PhaseSettings, VerdictLabel
from tai.run.schema import CHAIR_SELF, IssueStatus, NumberKind, Severity, agent_role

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
    action: Literal["opened", "open", "answered", "resolved", "data_gap", "assigned", "note"]  # note: an update that kept the status
    note: str


class Issue(BaseModel):
    id: str
    phase: PhaseId  # the phase it was opened in
    title: str
    detail: str
    severity: Severity
    opened_by: str
    against_agent: str | None
    status: IssueStatus = "open"
    history: list[IssueEvent] = Field(default_factory=list)


class Question(BaseModel):
    """A question an agent asked the chair (`ask_chair`), and how it was routed and answered."""

    id: str
    phase: PhaseId
    from_agent: str
    question: str
    depth: int  # 1 for a question from a normal turn; 2 for one asked while answering, ...
    asked_turn: int
    to_agent: str | None = None  # an agent id, or "chair" (the chair answered itself)
    chosen_by: Literal["decider", "chair"] | None = None
    candidates: list[str] = Field(default_factory=list)
    probabilities: dict[str, float] = Field(default_factory=dict)  # from the decision model, if asked
    confidence: float | None = None
    decider_model: str | None = None
    decider_note: str = ""  # why the decision model's choice was not used
    status: Literal["pending", "answered", "unanswered"] = "pending"
    answer: str | None = None
    answer_turn: int | None = None
    note: str = ""  # why it was not answered


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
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
    question_id: str | None = None  # set when this turn answers a question
    message: dict[str, Any] | None = None  # the reply after apply_turn (ledger ids, issue ids)
    errors: list[str] = Field(default_factory=list)  # one line per rejected attempt
    rejected: list[str] = Field(default_factory=list)  # the raw rejected replies (truncated), for audit
    adjusted: list[str] = Field(default_factory=list)  # slips code fixed in the accepted reply (normalize_message)
    usage: Usage = Field(default_factory=Usage)
    started: str
    finished: str


class PoolMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Pool(BaseModel):
    """One agent's conversation after its first message. The system prompt and the first message
    (documents, rules, idea, brief) are rebuilt from the roster and the pack, so they are not
    stored; `with_brief` says whether the first message included the brief."""

    with_brief: bool
    messages: list[PoolMessage] = Field(default_factory=list)


class InboxItem(BaseModel):
    kind: Literal["note", "answer", "info", "turn"]
    turn: int | None = None  # note: the chair turn that wrote it; turn: the turn to show
    text: str = ""
    issue_ids: list[str] = Field(default_factory=list)
    number_ids: list[str] = Field(default_factory=list)
    question_id: str | None = None


class CapReached(Exception):
    """A phase or agent turn cap would be exceeded. The phase runner decides what to do."""


@dataclass
class TurnRules:
    """What a reply must respect beyond its schema, set by the orchestrator for one turn."""

    members: frozenset[str] = frozenset()  # agents in the phase, chair and critic included
    route_question: "Question | None" = None  # moderation must route this question
    route_targets: frozenset[str] = frozenset()  # agents it may route to (besides the chair itself)
    skippable: frozenset[str] = frozenset()  # experts that skip_agent may name
    end_phase_error: str | None = None  # None: end_phase is allowed now
    can_call_critic: bool = True
    question: "Question | None" = None  # the question an answer turn answers
    fail_agents: frozenset[str] = frozenset()  # screen critic: review exactly these
    positions_for: frozenset[str] = frozenset()  # decide: one position per agent here
    section_agents: frozenset[str] = frozenset()  # assemble: section_order may name only these
    extra: dict[str, Any] = field(default_factory=dict)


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
    questions: list[Question] = Field(default_factory=list)
    turns: list[TurnRecord] = Field(default_factory=list)
    # phase -> agent -> turns taken (failed turns count too)
    turn_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    # Turn numbers handed out so far. Screen checks may run concurrently and are appended to
    # `turns` only when they finish, so `len(turns)` cannot number them.
    turns_started: int = 0
    pools: dict[str, Pool] = Field(default_factory=dict)
    inboxes: dict[str, list[InboxItem]] = Field(default_factory=dict)
    # agent -> issue id -> status it last saw, for "issue changes since your last turn"
    issue_seen: dict[str, dict[str, str]] = Field(default_factory=dict)
    skipped: dict[str, list[str]] = Field(default_factory=dict)  # phase -> experts the chair skipped

    # Set by the orchestrator (tai.run.orchestrator).
    status: Literal["running", "done", "failed"] = "running"
    error: str | None = None  # why the run failed
    events: list[str] = Field(default_factory=list)  # skipped turns, unanswered questions, ...
    screen_fails: list[dict[str, Any]] = Field(default_factory=list)  # fails the critic confirmed
    verdict_label: VerdictLabel | None = None
    verdict_method: Literal["screen_fail", "chair"] | None = None
    critic_opinion: dict[str, Any] | None = None  # the critic's final opinion (ledger ids)
    final_question: str | None = None
    outputs: list[str] = Field(default_factory=list)  # files written next to state.json

    # --- lookups --------------------------------------------------------------------------------

    def issue(self, issue_id: str) -> Issue | None:
        return next((i for i in self.issues if i.id == issue_id), None)

    def open_issues(
        self, severity: Severity | None = None, phase: PhaseId | None = None, statuses: tuple[str, ...] = ("open",)
    ) -> list[Issue]:
        return [
            i for i in self.issues
            if i.status in statuses and (severity is None or i.severity == severity) and (phase is None or i.phase == phase)
        ]

    def question(self, question_id: str) -> Question | None:
        return next((q for q in self.questions if q.id == question_id), None)

    def turn(self, n: int) -> TurnRecord | None:
        return next((t for t in self.turns if t.n == n), None)

    def phase_turns(self, phase: PhaseId) -> int:
        return sum(self.turn_counts.get(phase, {}).values())

    def agent_turns(self, phase: PhaseId, agent: str) -> int:
        return self.turn_counts.get(phase, {}).get(agent, 0)

    def ok_turns(self, phase: PhaseId, agent: str) -> int:
        return sum(1 for t in self.turns if t.phase == phase and t.agent == agent and t.status == "ok")

    # --- caps -----------------------------------------------------------------------------------

    def check_caps(self, phase: PhaseId, agent: str, settings: PhaseSettings) -> None:
        if self.phase_turns(phase) >= settings.max_turns(phase):
            raise CapReached(f"phase {phase} has used its {settings.max_turns(phase)} turns")
        if agent != CHAIR_ID and self.agent_turns(phase, agent) >= settings.max_turns_per_agent:
            raise CapReached(f"{agent} has used its {settings.max_turns_per_agent} turns in {phase}")

    def turns_left(self, phase: PhaseId, settings: PhaseSettings) -> int:
        return settings.max_turns(phase) - self.phase_turns(phase)

    def agent_turns_left(self, phase: PhaseId, agent: str, settings: PhaseSettings) -> int:
        if agent == CHAIR_ID:
            return self.turns_left(phase, settings)
        return min(self.turns_left(phase, settings), settings.max_turns_per_agent - self.agent_turns(phase, agent))

    def start_turn(self) -> int:
        """Hand out the next turn number (1-based, unique even for concurrent turns)."""
        self.turns_started = max(self.turns_started, len(self.turns)) + 1
        return self.turns_started

    def count_turn(self, phase: PhaseId, agent: str) -> None:
        per_phase = self.turn_counts.setdefault(phase, {})
        per_phase[agent] = per_phase.get(agent, 0) + 1

    # --- inboxes and questions ------------------------------------------------------------------

    def send(self, agent: str, item: InboxItem) -> None:
        self.inboxes.setdefault(agent, []).append(item)

    def new_question(self, phase: PhaseId, from_agent: str, text: str, depth: int, turn: int) -> Question:
        q = Question(
            id=f"Q{len(self.questions) + 1}", phase=phase, from_agent=from_agent, question=text,
            depth=depth, asked_turn=turn,
        )
        self.questions.append(q)
        return q

    # --- checking and applying a reply ----------------------------------------------------------

    def normalize_message(self, msg: dict[str, Any], agent: str, roster_ids: set[str], rules: TurnRules) -> list[str]:
        """Fix, in place, slips in a schema-valid reply whose intent is clear, instead of spending a
        retry on them. Returns one line per change. Runs before `check_message`.

        - an expert's `resolved` on an issue it did not open becomes `answered` (the critic decides);
        - the critic's `against_agent` that is not an expert or the critic becomes null (the chair
          assigns the issue);
        - the chair's `call_critic` when the critic cannot be called becomes `continue`.
        An update that keeps an issue's status is not a slip: it is applied as a note. A local
        number id written with this turn's own prefix (`t011.n1` in turn 11) is kept as it is by
        `apply_turn`."""
        changes: list[str] = []
        role = agent_role(agent)
        if role == "expert":
            for u in msg.get("issue_updates", []):
                issue = self.issue(u["issue_id"])
                if issue and u["status"] == "resolved" and issue.status != "resolved" and issue.opened_by != agent:
                    u["status"] = "answered"
                    changes.append(f"issue_updates {issue.id}: `resolved` -> `answered` (only the opener or the critic resolves)")
        if role == "critic":
            for i in msg.get("issues_opened", []):
                target = i.get("against_agent")
                if target is not None and (target not in roster_ids or target == CHAIR_ID):
                    i["against_agent"] = None
                    changes.append(f"issue {i['title']!r}: against_agent {target!r} -> null (the chair assigns it)")
        mod = msg.get("moderation")
        if mod is not None and mod["next"]["action"] == "call_critic" and not rules.can_call_critic:
            mod["next"] = {"action": "continue", "agent": None}
            changes.append("moderation.next: `call_critic` -> `continue` (the critic cannot be called now)")
        return changes

    def check_message(self, msg: dict[str, Any], agent: str, roster_ids: set[str], rules: TurnRules) -> list[str]:
        """Problems with a schema-valid reply, as lines to send back to the agent. Empty = ok."""
        errors: list[str] = []
        role = agent_role(agent)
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
        for x in sorted(set(local) & set(self.numbers)):
            errors.append(f"number id {x!r} in `numbers` is already a ledger id; give new numbers short local ids such as n1")
        known = set(local) | set(self.numbers)
        for ref in sorted(set(collect_ids(msg, "number_ids")) - known):
            errors.append(f"number id {ref!r} is referenced but is neither in your `numbers` nor in the ledger")
        for ref in sorted(set(collect_ids(msg, "issue_ids")) - {i.id for i in self.issues}):
            errors.append(f"issue id {ref!r} is cited but is not an issue id")

        for i in msg.get("issues_opened", []):
            target = i.get("against_agent")
            if target is not None and (target not in roster_ids or target == CHAIR_ID):
                errors.append(f"issue {i['title']!r}: against_agent {target!r} is not an expert or the critic")
        for u in msg.get("issue_updates", []):
            errors += self._update_errors(u, agent, role)

        if (opening := msg.get("phase_opening")) is not None:
            want = rules.members - {CHAIR_ID}
            got = [o["agent"] for o in opening["openings"]]
            if sorted(got) != sorted(want):
                errors.append(f"phase_opening: give exactly one opening for each of {sorted(want)}; you gave {got}")
            errors += self._note_errors(opening["openings"], roster_ids, rules, "phase_opening")
        if (mod := msg.get("moderation")) is not None:
            errors += self._note_errors(mod["notes"], roster_ids, rules, "moderation.notes")
            for a in mod["assignments"]:
                if self.issue(a["issue_id"]) is None:
                    errors.append(f"moderation.assignments: {a['issue_id']!r} is not an issue id")
                if a["against_agent"] not in rules.members - {CHAIR_ID}:
                    errors.append(f"moderation.assignments: {a['against_agent']!r} is not a member of this phase")
            for u in mod["issue_updates"]:
                if self.issue(u["issue_id"]) is None:
                    errors.append(f"moderation.issue_updates: {u['issue_id']!r} is not an issue id")
            q = rules.route_question
            route = mod["route"]
            if q is not None:
                if route is None:
                    errors.append(f"moderation.route: question {q.id} is waiting for a route; set `route`")
                elif route["to"] == CHAIR_SELF:
                    if not (route["answer"] or "").strip():
                        errors.append("moderation.route: to answer the question yourself, give `answer`")
                elif route["to"] not in rules.route_targets:
                    errors.append(
                        f"moderation.route: {route['to']!r} cannot answer {q.id}; choose one of "
                        f"{sorted(rules.route_targets) + [CHAIR_SELF]}"
                    )
            nxt = mod["next"]
            if nxt["action"] == "skip_agent" and nxt["agent"] not in rules.skippable:
                errors.append(
                    f"moderation.next: skip_agent must name one of {sorted(rules.skippable)}"
                    + ("; the critic cannot be skipped" if nxt["agent"] == CRITIC_ID else "")
                )
            if nxt["action"] == "end_phase" and rules.end_phase_error:
                errors.append(f"moderation.next: end_phase is not allowed now: {rules.end_phase_error}")
            if nxt["action"] == "call_critic" and not rules.can_call_critic:
                errors.append("moderation.next: the critic cannot be called now; choose another action")

        if (check := msg.get("screen_check")) is not None:
            if check["result"] == "fail" and not any(c["status"] == "fail" for c in check["checks"]):
                errors.append("screen_check: result is fail but no check has status fail")
        if (reviews := msg.get("fail_reviews")) is not None:
            got = [r["agent"] for r in reviews]
            if sorted(got) != sorted(rules.fail_agents):
                errors.append(f"fail_reviews: give exactly one review for each of {sorted(rules.fail_agents)}; you gave {got}")
        if (answer := msg.get("answer")) is not None:
            want = rules.question.id if rules.question else None
            if answer["question_id"] != want:
                errors.append(f"answer.question_id must be {want!r}")
        if (decision := msg.get("decision")) is not None:
            errors += self._decision_errors(decision, rules)
        if (plan := msg.get("plan")) is not None:
            bad = [a for a in plan["section_order"] if a not in rules.section_agents]
            if bad or not plan["section_order"]:
                errors.append(f"plan.section_order must name only (and at least one of) {sorted(rules.section_agents)}")
        return errors

    def _update_errors(self, u: dict[str, Any], agent: str, role: str) -> list[str]:
        issue = self.issue(u["issue_id"])
        if issue is None:
            return [f"issue_updates: {u['issue_id']!r} is not an issue id"]
        status = u["status"]
        if status == issue.status:
            return []  # no change of status: applied as a note
        if role == "critic":
            if status == "answered":
                return [f"issue_updates {issue.id}: the critic resolves, reopens or marks data gaps; it does not answer"]
            if status == "open" and issue.status not in ("answered", "data_gap"):
                return [f"issue_updates {issue.id}: only an answered or data_gap issue can be reopened (it is {issue.status})"]
            return []
        if issue.status == "resolved":
            return [f"issue_updates {issue.id}: the issue is already resolved"]
        if status == "open":
            return [f"issue_updates {issue.id}: only the critic can reopen an issue"]
        if status == "resolved" and issue.opened_by != agent:
            return [f"issue_updates {issue.id}: you did not open this issue; mark it `answered` and the critic decides"]
        return []

    def _note_errors(self, notes: list[dict[str, Any]], roster_ids: set[str], rules: TurnRules, where: str) -> list[str]:
        errors = []
        for note in notes:
            to = note["agent"]
            if to not in rules.members - {CHAIR_ID}:
                errors.append(f"{where}: {to!r} is not a member of this phase (other than you)")
                continue
            if agent_role(to) == "expert":
                named = sorted(a for a in roster_ids - {to, CHAIR_ID} if re.search(rf"\b{re.escape(a)}\b", note["text"]))
                if named:
                    errors.append(
                        f"{where}: the note to {to!r} names {named}; experts do not know other agents exist. "
                        "Speak of findings or areas, not of agents"
                    )
        return errors

    def _decision_errors(self, d: dict[str, Any], rules: TurnRules) -> list[str]:
        errors = []
        got = [p["agent"] for p in d["positions"]]
        if sorted(got) != sorted(rules.positions_for):
            errors.append(f"decision.positions: give exactly one position for each of {sorted(rules.positions_for)}; you gave {got}")
        if d["label"] == "valid":
            blocking = [i.id for i in self.open_issues("blocking")]
            if blocking:
                errors.append(f"decision: `valid` while blocking issues {blocking} are open; choose another label")
        if d["label"] == "conditional" and not d["conditions"]:
            errors.append("decision: `conditional` needs at least one condition")
        if d["label"] == "not_valid" and not any(r["issue_ids"] or r["number_ids"] for r in d["reasons"]):
            errors.append("decision: `not_valid` needs at least one reason that cites an issue or a number")
        return errors

    def apply_turn(self, record: TurnRecord, msg: dict[str, Any]) -> dict[str, Any]:
        """Fold a checked reply into the state. Returns the reply with ledger and issue ids."""
        t, agent = record.n, record.agent
        prefix = f"t{t:03d}."
        # A local id already written with this turn's prefix keeps it (no `t011.t011.n1`).
        rename = {n["id"]: n["id"] if n["id"].startswith(prefix) else prefix + n["id"] for n in msg.get("numbers", [])}
        msg = _rename_number_refs(msg, rename)
        for n in msg.get("numbers", []):
            n["id"] = rename[n["id"]]
            self.numbers[n["id"]] = LedgerNumber(**n, by_agent=agent, turn=t)
        if "issues_opened" in msg:
            opened = []
            for i in msg["issues_opened"]:
                issue = Issue(
                    id=f"I{len(self.issues) + 1}", phase=record.phase, opened_by=agent,
                    against_agent=i.get("against_agent"), title=i["title"], detail=i["detail"], severity=i["severity"],
                    history=[IssueEvent(turn=t, agent=agent, action="opened", note=i["detail"])],
                )
                self.issues.append(issue)
                opened.append({"id": issue.id, **i})
            msg["issues_opened"] = opened
        for u in msg.get("issue_updates", []):
            self._set_status(u["issue_id"], u["status"], t, agent, u["note"])
        if "ask_chair" in msg and not (msg["ask_chair"] or "").strip():
            msg["ask_chair"] = None
        if (opening := msg.get("phase_opening")) is not None:
            for o in opening["openings"]:
                self.send(o["agent"], InboxItem(kind="note", turn=t, text=o["text"], issue_ids=o["issue_ids"], number_ids=o["number_ids"]))
        if (mod := msg.get("moderation")) is not None:
            for a in mod["assignments"]:
                issue = self.issue(a["issue_id"])
                if issue is not None and issue.against_agent != a["against_agent"]:
                    issue.against_agent = a["against_agent"]
                    issue.history.append(IssueEvent(turn=t, agent=agent, action="assigned", note=a["against_agent"]))
            for u in mod["issue_updates"]:
                self._set_status(u["issue_id"], "data_gap", t, agent, u["note"])
            for note in mod["notes"]:
                self.send(note["agent"], InboxItem(kind="note", turn=t, text=note["text"], issue_ids=note["issue_ids"], number_ids=note["number_ids"]))
        if "brief" in msg:
            self.brief = msg["brief"]
        # The chair and the critic see every other agent's turn (the critic not the intake brief,
        # which is in its first message).
        if agent != CHAIR_ID:
            self.send(CHAIR_ID, InboxItem(kind="turn", turn=t))
        if agent != CRITIC_ID and record.phase != PhaseId.INTAKE:
            self.send(CRITIC_ID, InboxItem(kind="turn", turn=t))
        return msg

    def _set_status(self, issue_id: str, status: str, turn: int, agent: str, note: str) -> None:
        issue = self.issue(issue_id)
        if issue is None:
            return
        if issue.status == status:
            if note.strip():
                issue.history.append(IssueEvent(turn=turn, agent=agent, action="note", note=note))
            return
        issue.status = status  # type: ignore[assignment]
        issue.history.append(IssueEvent(turn=turn, agent=agent, action=status, note=note))  # type: ignore[arg-type]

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


def collect_ids(node: Any, key: str) -> list[str]:
    """Every id in a `key` list (number_ids or issue_ids) anywhere in the message."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key and isinstance(v, list):
                out += [x for x in v if isinstance(x, str)]
            else:
                out += collect_ids(v, key)
    elif isinstance(node, list):
        for x in node:
            out += collect_ids(x, key)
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
