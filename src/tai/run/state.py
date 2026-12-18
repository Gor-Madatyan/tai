"""State of one run: the idea, the brief, the issue list, the number ledger, the questions to
the chair, every agent's message pool and inbox, the turns and the turn counters.

Each agent has its own message pool, which only grows (see tai.run.context). What an agent is
told between two of its turns waits in its inbox and is delivered with its next turn: the
chair's notes, answers to its questions, and for the chair and the critic every other agent's
turn. `check_message` finds what a reply gets wrong against the state and the rules of its turn
(`TurnRules`); `apply_turn` folds a checked reply in: it gives local number ids ledger ids,
opens and updates issues, and fills inboxes. `computed_label` derives the verdict from the issue
list (see VERDICT RULE below).

The state lives in memory during a run. It is saved as `<run_dir>/state.json` once, when the run
ends or fails, for the audit trail. There is no resume. While the run goes on, every finished turn
is also appended to `turns.jsonl` beside it (`journal_to`), so a turn that failed can be read
before the run ends, or after a run that was cut short.
"""

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr

from tai.orchestrator.phases import (
    CHAIR_ID,
    CRITIC_ID,
    PhaseId,
    PhaseSettings,
    VerdictLabel,
)
from tai.run.money import MONEY_CHAIN, is_price, unit_problems
from tai.run.lint import SOFT, WORDING, hedge_problems, id_problems, lint, names_id, quantity_problems, word_problems
from tai.orchestrator.phases import PLAN_FIELDS
from tai.run.schema import (
    CHAIR_SELF,
    Brief,
    Decision,
    Explanation,
    IssueAbout,
    IssueStatus,
    NumberKind,
    PlanOutline,
    Severity,
    agent_role,
    prose_fields,
    section_model,
)

STATE_FILE = "state.json"
TURNS_FILE = "turns.jsonl"  # one finished turn per line, appended as the run goes
# Issue statuses that leave an issue standing: not settled by the critic, not ruled infeasible.
STANDING = ("open", "answered", "data_gap")
PROMPT_SOURCE = "prompt"  # the source of a fact read from the manager's prompt
_MISSING_PREFIX = re.compile(r"^\s*data\s+(?:is\s+)?missing\s*[—–:.-]+\s*", re.IGNORECASE)
_MISSING_WORDS = re.compile(r"\bdata\s+(?:is\s+)?missing\s*[—–:-]+\s*", re.IGNORECASE)  # anywhere in a text
_LOCAL_REF = re.compile(r"(?<![\w.])n\d+\b")  # a number's short id in its own reply (n3)
_FILE_IN_SOURCE = re.compile(r"[\w./-]+\.(?:md|csv|txt|json|ya?ml)\b")
# Units a reader cannot make sense of: a count or ratio names what it counts.
UNITLESS = ("", "1", "-", "—", "none", "n/a", "missing", "unknown")
# Plan fields whose figure may be a labelled assumption: it must then say what it rests on.
MONEY_FIELDS = ("price_per_unit", "sales_volume", "cost_per_unit", "capex")
# Plan fields that are the team's choice, not a reading: a `fact` only when the manager gives it,
# in the prompt or in a file attached to it.
CHOICE_FIELDS = ("capacity_target", "price_per_unit", "sales_volume")
# A capacity target is an output per day, week, month or year ('t/day', 'packs per month', 'tpa').
_PER_PERIOD = re.compile(
    r"(?:/|\bper\s+|\ba\s+)\s*(?:day|d|week|wk|month|mo|year|yr|y|a|annum)\b|\b(?:tpa|tpd|tpy|p\.?a\.?)(?!\w)",
    re.IGNORECASE,
)
# A figure the manager gives as a ceiling on spending: a CAPEX estimate must not rest on it.
_BUDGET_LABEL = re.compile(r"budget|limit|ceiling|maximum|\bmax\b|up to", re.IGNORECASE)
_NUMBER_REF = re.compile(r"\b(?:t\d{3}\.)?n\d+\b")
# A number id in a `source`, with a letter suffix models give a second value (`t011.n14b`, `n8b`).
_SOURCE_REF = re.compile(r"(?<![\w.])(?:t\d{3}\.)?n\d+[a-z]?\b")
# A file name in a title: a snake_case stem or a document extension.
_FILE_NAME = re.compile(r"\b[A-Za-z0-9]+_[\w-]+|\.(?:md|csv|txt|json|ya?ml|pdf|docx?)\b", re.IGNORECASE)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class LedgerNumber(BaseModel):
    id: str
    label: str
    value: float | None
    unit: str
    kind: NumberKind
    source: str
    explanation: str = ""  # inference: how; assumption: why; missing: what would resolve it
    by_agent: str
    turn: int
    replaces: str | None = None  # the ledger number this one corrects
    replaced_by: str | None = None  # the number that corrects this one: citations move to it


class IssueEvent(BaseModel):
    turn: int
    agent: str
    # note: an update that kept the status; duplicate: merged into another issue (see merge_duplicates)
    action: Literal["opened", "open", "answered", "resolved", "data_gap", "infeasible", "duplicate", "assigned", "note"]
    note: str


class Issue(BaseModel):
    id: str
    phase: PhaseId  # the phase it was opened in
    title: str
    detail: str
    severity: Severity
    opened_by: str
    against_agent: str | None
    about: IssueAbout = "idea"  # record: about how the team recorded something; never in the verdict
    # duplicate: set by code only, when the critic merges two screen findings (agents cannot set it)
    status: IssueStatus | Literal["duplicate"] = "open"
    history: list[IssueEvent] = Field(default_factory=list)
    # An issue opened by code from a screen check carries the check's numbers (see open_check_issues).
    number_ids: list[str] = Field(default_factory=list)
    merged_into: str | None = None  # a duplicate: the issue it was merged into
    merged_from: list[str] = Field(default_factory=list)  # duplicates merged into this issue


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
    # The end of the reasoning text of each attempt cut off with no answer text, where the model
    # returns its reasoning: what it was stuck on.
    cut_off_reasoning: list[str] = Field(default_factory=list)
    adjusted: list[str] = Field(default_factory=list)  # slips code fixed in the accepted reply (normalize_message)
    warnings: list[str] = Field(default_factory=list)  # wording problems accepted on the last attempt (tai.run.lint)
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
    mergeable: frozenset[str] = frozenset()  # screen critic: the issues opened from checks it may merge
    positions_for: frozenset[str] = frozenset()  # decide: one position per agent here
    allow_infeasible: bool = True  # False after the critic's final review: nobody may set `infeasible`
    # Set by the turn runner: the turn's phase (in the plan, issues from before the plan are
    # settled) and its number (to check that local number ids do not collide once renamed).
    phase: PhaseId | None = None
    turn: int | None = None
    # The pack's files (path -> text), to check fact sources and data ids. Empty: not checked.
    files: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


class RunState(BaseModel):
    run_id: str
    pack_id: str
    idea: str  # the manager's prompt, as given
    # Where the prompt came from, as the client says (e.g. "data/01_product_profiles/P01_face_clay_mask.md",
    # "sample:C", "api"). Recorded in the outputs; never shown to the agents.
    idea_source: str
    input_id: str = ""  # the brief's input id (P01, IDEA-B, ...): see tai.run.outputs.derive_input_id
    team_notes: str = ""  # the manager's notes on the team (prose); only the agent creator reads them
    attachments: list[str] = Field(default_factory=list)  # names of the files attached to the prompt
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
    # agent -> how many ledger numbers (in order of entry) it was shown, for "numbers recorded since
    # your last turn"
    numbers_seen: dict[str, int] = Field(default_factory=dict)
    # agent -> ids of other areas' issues it was shown, for "issues raised in other areas"
    issues_shown: dict[str, list[str]] = Field(default_factory=dict)
    skipped: dict[str, list[str]] = Field(default_factory=dict)  # phase -> experts the chair skipped
    _journal: Path | None = PrivateAttr(default=None)  # turns.jsonl, when the orchestrator sets one

    # Set by the orchestrator (tai.run.orchestrator).
    status: Literal["running", "done", "failed"] = "running"
    error: str | None = None  # why the run failed
    events: list[str] = Field(default_factory=list)  # skipped turns, unanswered questions, ...
    screen_fails: list[dict[str, Any]] = Field(default_factory=list)  # fails the critic confirmed
    verdict_label: VerdictLabel | None = None
    verdict_method: Literal["screen_fail", "chair"] | None = None
    critic_opinion: dict[str, Any] | None = None  # the critic's final opinion (ledger ids)
    final_question: str | None = None
    debate_passes: int = 0  # passes over the debaters that started (the "rounds" of verdict.json)
    outputs: list[str] = Field(default_factory=list)  # files written in the run directory
    # Plan field -> its latest value (ledger ids), whoever set it: the cross-field checks of the
    # money chain read it, and a field set again supersedes the number it held (see _supersede).
    plan_fields: dict[str, Any] = Field(default_factory=dict)

    # --- lookups --------------------------------------------------------------------------------

    def issue(self, issue_id: str) -> Issue | None:
        return next((i for i in self.issues if i.id == issue_id), None)

    def current(self, number_id: str) -> str:
        """The id a citation of `number_id` resolves to: the number that corrected it, if any."""
        seen = {number_id}
        while (n := self.numbers.get(number_id)) is not None and n.replaced_by and n.replaced_by not in seen:
            number_id = n.replaced_by
            seen.add(number_id)
        return number_id

    def open_issues(
        self, severity: Severity | None = None, phase: PhaseId | None = None, statuses: tuple[str, ...] = ("open",)
    ) -> list[Issue]:
        return [
            i for i in self.issues
            if i.status in statuses and (severity is None or i.severity == severity) and (phase is None or i.phase == phase)
        ]

    # VERDICT RULE: the label follows from the issue list, so the same record always gives the same
    # verdict. Only issues about the idea count (record issues never do).
    #   a fail the critic confirmed at the screen, or a blocking issue marked infeasible -> not_valid
    #   a blocking issue still standing (open, answered, data_gap)                       -> valid_with_changes
    #   no blocking issue standing                                                       -> valid

    def idea_issues(self, severity: Severity, statuses: tuple[str, ...]) -> list[Issue]:
        return [i for i in self.issues if i.about == "idea" and i.severity == severity and i.status in statuses]

    def computed_label(self) -> VerdictLabel:
        if self.screen_fails or self.idea_issues("blocking", ("infeasible",)):
            return "not_valid"
        if self.idea_issues("blocking", STANDING):
            return "valid_with_changes"
        return "valid"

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

    def journal_to(self, path: Path) -> None:
        """Append every turn finished from now on to `path` (one JSON record per line)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._journal = path

    def add_turn(self, record: TurnRecord) -> None:
        """Record a finished turn, ok or failed, and append it to the journal if there is one."""
        self.turns.append(record)
        if self._journal is not None:
            with self._journal.open("a", encoding="utf-8") as f:
                f.write(record.model_dump_json() + "\n")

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
        - the chair's `call_critic` when the critic cannot be called becomes `continue`;
        - a blocking issue `about: record` becomes minor (record issues never block);
        - a unit written 'X per Y' becomes 'X/Y', and a missing number's explanation loses a leading
          'Data missing —';
        - a fact's source `input`, `idea` or `the prompt` becomes `prompt`, and a document named
          without its folder (`02_raw_material.md`) gets its full path when only one document has
          that name.
        - in the plan, a status change to an issue opened before the plan becomes a note: the verdict
          rests on those statuses, so they are settled (the plan's step texts say so).
        An update that keeps an issue's status is not a slip: it is applied as a note. A local
        number id written with this turn's own prefix (`t011.n1` in turn 11) is kept as it is by
        `apply_turn`."""
        changes: list[str] = []
        role = agent_role(agent)
        # A ledger number copied into `numbers` unchanged is a citation, not a new number: drop the
        # copy (P01, 18.12: a planner re-listed 34 ledger numbers and lost an attempt).
        if "numbers" in msg:
            kept = []
            for n in msg["numbers"]:
                old = self.numbers.get(n["id"])
                if old is not None and old.kind == n["kind"] and old.value == n["value"] \
                        and old.unit.strip().casefold() == n["unit"].strip().casefold():
                    changes.append(f"number {n['id']}: a copy of the ledger number; dropped from `numbers` (it is cited as it is)")
                else:
                    kept.append(n)
            msg["numbers"] = kept
        for n in msg.get("numbers", []):
            # One spelling of a rate in the outputs: 't/year', not 't per year' next to 'h/year'.
            if (unit := re.sub(r"\s+per\s+", "/", n["unit"].strip())) != n["unit"].strip():
                changes.append(f"number {n['id']}: unit {n['unit']!r} -> {unit!r}")
                n["unit"] = unit
            # The raw-material document heads its gaps "Data missing — lab test needed"; models copy
            # the words into every explanation, where the kind says it already.
            if n["kind"] == "missing" and (text := _MISSING_PREFIX.sub("", n["explanation"])) != n["explanation"]:
                n["explanation"] = text[:1].upper() + text[1:]
                changes.append(f"number {n['id']}: 'Data missing' dropped from the explanation (the kind says it)")
            if n["kind"] == "fact":
                source = self._fact_source(n["source"], rules.files)
                if source != n["source"]:
                    changes.append(f"number {n['id']}: source {n['source']!r} -> {source!r}")
                    n["source"] = source
        # A citation of a corrected number cites its correction.
        if corrected := {x: self.current(x) for x in collect_ids(msg, "number_ids") if self.current(x) != x}:
            renamed = _rename_number_refs(msg, corrected)
            msg.clear()
            msg.update(renamed)
            changes += [f"number {x} was corrected: cited as {y}" for x, y in sorted(corrected.items())]
        # A screen check's evidence becomes an issue's detail: the document's "Data missing — lab
        # test needed" heading is said by the issue's status (bench 1512d, I1 and I2).
        for c in (msg.get("screen_check") or {}).get("checks", []):
            if (text := _MISSING_WORDS.sub("", c["evidence"]).strip()) != c["evidence"].strip() and text:
                c["evidence"] = text[:1].upper() + text[1:]
                changes.append(f"screen check {c['constraint']!r}: 'Data missing' dropped from the evidence (the status says it)")
        # An issue the agent opened already, under the same title, becomes a note on it: after a
        # question is answered the agent speaks again in the same step and may repeat its first reply
        # (P06, 14.12: five issues opened twice).
        mine = {_title_key(x.title): x for x in self.issues if x.opened_by == agent and not x.merged_into}
        kept_opened = []
        for i in msg.get("issues_opened", []):
            if (old := mine.get(_title_key(i["title"]))) is not None:
                msg.setdefault("issue_updates", []).append(
                    {"issue_id": old.id, "status": old.status, "note": i["detail"], "number_ids": []})
                changes.append(f"issue {i['title']!r}: opened already as {old.id}; added as a note to {old.id}")
            else:
                kept_opened.append(i)
        if "issues_opened" in msg:
            msg["issues_opened"] = kept_opened
        for i in msg.get("issues_opened", []):
            if i.get("about") == "record" and i["severity"] == "blocking":
                i["severity"] = "minor"
                changes.append(f"issue {i['title']!r}: a record issue is minor, not blocking")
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
        if rules.phase == PhaseId.PLAN:
            for u in msg.get("issue_updates", []):
                issue = self.issue(u["issue_id"])
                if issue and issue.phase != PhaseId.PLAN and u["status"] != issue.status:
                    changes.append(f"issue_updates {issue.id}: `{u['status']}` -> a note (issues from before the plan are settled)")
                    u["status"] = issue.status
            if isinstance(section := msg.get("section"), dict):
                changes += self._normalize_section(section, msg, rules)
        mod = msg.get("moderation")
        if mod is not None and mod["next"]["action"] == "call_critic" and not rules.can_call_critic:
            mod["next"] = {"action": "continue", "agent": None}
            changes.append("moderation.next: `call_critic` -> `continue` (the critic cannot be called now)")
        return changes

    def _normalize_section(self, section: dict[str, Any], msg: dict[str, Any], rules: TurnRules) -> list[str]:
        """Plan-section slips (P01, 18.12, where each cost a planner its section and the run its plan):
        - `competitor_prices` citing a number worked out from prices (a price per 100 g, a cost per
          application) cites the data's prices it was worked out from; an assumption or a missing
          number there is dropped (the field lists prices read from the data, nothing else);
        - an equipment `data_id` that is not in the data: one naming several row ids
          ('EQ-0006 / EQ-0002', 'EQ-0013 to EQ-0021') keeps the first the data lists; one naming
          none ('not listed', 'external') becomes null."""
        changes: list[str] = []
        own = {n["id"]: n for n in msg.get("numbers", [])}
        if (prices := section.get("competitor_prices")) is not None and prices.get("number_ids"):
            ids: list[str] = []
            for i in prices["number_ids"]:
                n = self._number(i, own)
                if n is None or n["kind"] == "fact":
                    ids.append(i)  # an unknown id is the checks' to report
                    continue
                facts = self._price_facts(i, own) if n["kind"] == "inference" else []
                ids += facts
                changes.append(
                    f"section.competitor_prices: {i} ({n['kind']}) is not a price read from the data; "
                    + (f"cited as the prices it rests on, {', '.join(facts)}" if facts else "dropped")
                )
            ids = list(dict.fromkeys(ids))
            if ids != prices["number_ids"]:
                prices["number_ids"] = ids
        if rules.files:
            for k, eq in enumerate(section.get("equipment") or []):
                data_id = (eq.get("data_id") or "").strip()
                if not data_id or any(data_id in text for text in rules.files.values()):
                    continue
                listed = [x for x in dict.fromkeys(_ROW_ID.findall(data_id)) if any(x in t for t in rules.files.values())]
                eq["data_id"] = listed[0] if listed else None
                changes.append(f"section.equipment[{k}].data_id {data_id!r} -> {eq['data_id']!r}")
        return changes

    def _price_facts(self, ref: str, own: dict[str, dict[str, Any]], depth: int = 0) -> list[str]:
        """The competitor prices read from the data that number `ref` is worked out from, following
        the number ids its `source` names (a bare `n14b` is a number of the same turn)."""
        n = self._number(ref, own)
        if n is None:
            return []
        if n["kind"] == "fact":
            from_data = not n["source"].startswith(PROMPT_SOURCE) and "attachments/" not in n["source"]
            return [ref] if from_data and is_price(n["unit"]) else []
        if n["kind"] != "inference" or depth >= 3:
            return []
        prefix = "" if ref in own or "." not in ref else ref.split(".", 1)[0] + "."
        out: list[str] = []
        for r in _SOURCE_REF.findall(n["source"]):
            full = r if "." in r else prefix + r
            out += self._price_facts(self.current(full) if full in self.numbers else full, own, depth + 1)
        return out

    @staticmethod
    def _fact_source(source: str, files: dict[str, str]) -> str:
        """`input`/`idea`/`the prompt` -> `prompt`; a document named without its folder -> its full path."""
        source = re.sub(
            r"(?i)^\s*(?:the\s+)?(?:(?:manager'?s\s+)?prompt|input|idea)\b(?:\s+text)?", PROMPT_SOURCE, source
        )
        if files:
            for token in sorted(set(_FILE_IN_SOURCE.findall(source))):
                if token in files:
                    continue
                full = [p for p in files if p.endswith("/" + token)]
                if len(full) == 1:
                    source = re.sub(rf"(?<![\w/]){re.escape(token)}", full[0], source)
        return source

    def _replace_errors(self, n: dict[str, Any]) -> list[str]:
        """A correction names a ledger number of the same unit that nothing corrected yet. A fact is
        what a document says: only a fact (a reading of the document done again) corrects it."""
        old_id = n.get("replaces")
        if not old_id:
            return []
        old = self.numbers.get(old_id)
        if old is None:
            return [f"number {n['id']}: `replaces` {old_id!r} is not a ledger id; name the ledger number this one corrects, or null"]
        if old.replaced_by:
            return [f"number {n['id']}: {old_id} was corrected already by {old.replaced_by}; correct {self.current(old_id)} instead"]
        if old.unit.strip().casefold() != n["unit"].strip().casefold():
            return [f"number {n['id']}: it corrects {old_id}, so it has its unit ({old.unit!r}), not {n['unit']!r}; "
                    "a figure in another unit is a new number (`replaces`: null)"]
        if old.kind == "fact" and n["kind"] != "fact":
            return [f"number {n['id']}: {old_id} is a fact; only a fact read from the document again corrects it, "
                    f"not a number of kind `{n['kind']}`"]
        return []

    def _fact_errors(self, n: dict[str, Any], files: dict[str, str]) -> list[str]:
        if not files:
            return []
        source = n["source"]
        named = _FILE_IN_SOURCE.findall(source)
        unknown = sorted({t for t in named if t not in files})
        if unknown:
            return [f"number {n['id']} (fact) cites {unknown}, which are not among the documents; cite the file it is read from"]
        if not named and not source.startswith(PROMPT_SOURCE):
            return [(
                f"number {n['id']} (fact) names no document; a fact needs the file and the row, id or section "
                f"it is read from, or `{PROMPT_SOURCE}` for a figure the prompt gives. A figure that no document "
                "states is an inference, an assumption or missing"
            )]
        return []

    def check_message(self, msg: dict[str, Any], agent: str, roster_ids: set[str], rules: TurnRules) -> list[str]:
        """Problems with a schema-valid reply, as lines to send back to the agent. Empty = ok.
        Wording problems in texts that reach the outputs start with tai.run.lint.WORDING."""
        errors: list[str] = []
        role = agent_role(agent)
        local = [n["id"] for n in msg.get("numbers", [])]
        own = {n["id"]: n for n in msg.get("numbers", [])}
        dupes = sorted({x for x in local if local.count(x) > 1})
        if dupes:
            errors.append(f"number ids {dupes} are used more than once in `numbers`")
        for n in msg.get("numbers", []):
            if n["value"] is None and n["kind"] != "missing":
                errors.append(
                    f"number {n['id']} has no value; only kind `missing` may have value null. A quality that "
                    "is not a quantity (a colour, a form) is not a number: state it in your text instead"
                )
            if n["value"] is not None and n["kind"] == "missing":
                errors.append(f"number {n['id']} is kind `missing` but has a value; use null or another kind")
            if n["unit"].strip().casefold() in UNITLESS:
                errors.append(
                    f"number {n['id']} has unit {n['unit']!r}; name the unit in words (for a count or ratio, "
                    "what it counts: 'standards', 'products', 'ratio', 'index points')"
                )
            if not n["source"].strip():
                errors.append(f"number {n['id']} has an empty source")
            if n["kind"] == "fact":
                errors += self._fact_errors(n, rules.files)
            elif not n["explanation"].strip():
                what = {"inference": "how it is worked out", "assumption": "why this value was chosen",
                        "missing": "which test, quote or data would give it"}[n["kind"]]
                errors.append(f"number {n['id']} is kind `{n['kind']}`; its `explanation` must say {what}")
            errors += self._replace_errors(n)
        for x in sorted(set(local) & set(self.numbers)):
            errors.append(f"number id {x!r} in `numbers` is already a ledger id; give new numbers short local ids such as n1")
        if rules.turn is not None:
            renamed = [_ledger_id(x, rules.turn) for x in dict.fromkeys(local)]
            if clash := sorted({x for x in renamed if renamed.count(x) > 1}):
                errors.append(f"number ids in `numbers` collide as {clash}; give each number one short local id (n1, n2, ...)")
        known = set(local) | set(self.numbers)
        for ref in sorted(set(collect_ids(msg, "number_ids")) - known):
            errors.append(f"number id {ref!r} is referenced but is neither in your `numbers` nor in the ledger")
        for ref in sorted(set(collect_ids(msg, "issue_ids")) - {i.id for i in self.issues}):
            errors.append(f"issue id {ref!r} is cited but is not an issue id")

        for i in msg.get("issues_opened", []):
            target = i.get("against_agent")
            if target is not None and (target not in roster_ids or target == CHAIR_ID):
                errors.append(f"issue {i['title']!r}: against_agent {target!r} is not an expert or the critic")
        # Texts that reach verdict.json and brief.md name no internal ids (see _public_errors).
        public = roster_ids - {CHAIR_ID, CRITIC_ID}
        errors += self._public_errors(msg, public, own)
        errors += self._repeat_errors(msg)
        if isinstance(brief := msg.get("brief"), dict):
            errors += self._title_errors(brief.get("title") or "") + _brief_id_errors(brief)
        for u in msg.get("issue_updates", []):
            errors += self._update_errors(u, agent, role, rules, own)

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
                issue = self.issue(u["issue_id"])
                if issue is None:
                    errors.append(f"moderation.issue_updates: {u['issue_id']!r} is not an issue id")
                elif issue.status not in ("open", "answered", "data_gap"):
                    errors.append(f"moderation.issue_updates: {issue.id} is {issue.status}; only an open or answered issue can become a data gap")
                elif rules.phase == PhaseId.PLAN and issue.phase != PhaseId.PLAN:
                    errors.append(f"moderation.issue_updates: {issue.id} is from before the plan and is settled")
                elif issue.status != "data_gap":
                    errors += self._gap_errors(issue, u.get("number_ids") or [], own, "moderation.issue_updates")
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
            if not check["checks"]:
                errors.append("screen_check.checks: give one entry per hard constraint in your area")
            for k, c in enumerate(check["checks"]):
                if c["status"] == "fail" and not {"fact", "inference"} & set(self._kinds(c["number_ids"], own)):
                    errors.append(
                        f"screen_check.checks[{k}]: a fail needs a `fact` or `inference` number in `number_ids` "
                        "that shows the constraint cannot be met; missing data is `unknown`"
                    )
                # An unknown check opens a data gap: it cites the number that is missing.
                if c["status"] == "unknown" and "missing" not in self._kinds(c["number_ids"], own):
                    errors.append(
                        f"{SOFT}screen_check.checks[{k}]: an `unknown` check is a gap in the data; record the value "
                        "that is missing as a `missing` number and cite it in `number_ids`"
                    )
        if (reviews := msg.get("fail_reviews")) is not None:
            got = [r["agent"] for r in reviews]
            if sorted(got) != sorted(rules.fail_agents):
                errors.append(f"fail_reviews: give exactly one review for each of {sorted(rules.fail_agents)}; you gave {got}")
        if (dups := msg.get("duplicates")) is not None:
            errors += self._duplicate_errors(dups, rules)
        if (opinion := msg.get("final_opinion")) is not None and not opinion["reasons"]:
            errors.append("final_opinion.reasons: give at least one reason for the label you recommend")
        if (answer := msg.get("answer")) is not None:
            want = rules.question.id if rules.question else None
            if answer["question_id"] != want:
                errors.append(f"answer.question_id must be {want!r}")
        banned = roster_ids
        if (decision := msg.get("decision")) is not None:
            errors += self._decision_errors(decision, rules)
        if (explanation := msg.get("explanation")) is not None:
            if not explanation["reasons"]:
                errors.append("explanation.reasons: give at least one reason")
            record = sorted({x for r in explanation["reasons"] for x in r["issue_ids"]
                             if (i := self.issue(x)) is not None and i.about == "record"}, key=_issue_key)
            if record:
                errors.append(f"explanation: {record} are record issues; they stay out of the verdict")
            ruling = _ids(self.idea_issues("blocking", ("infeasible",)))
            if missing := sorted(ruling - {x for r in explanation["reasons"] for x in r["issue_ids"]}, key=_issue_key):
                errors.append(f"explanation.reasons: together they must cite {missing}, the issues that rule the idea out")
            errors += self._reason_errors(explanation["reasons"], "explanation", own)
            # As in the decision: a reason cites an issue or a number. Requiring a number pushed the
            # chair and the experts to count names into figures ("1 market"); a reason that rules the
            # idea out still needs its fact or inference (see _reason_errors).
            for k, r in enumerate(explanation["reasons"]):
                if not (r["issue_ids"] or r["number_ids"]):
                    errors.append(f"explanation.reasons[{k}] cites no issue and no number; cite what it relies on")
        if (section := msg.get("section")) is not None:
            errors += self._section_errors(section, rules, own)
        return errors + self._prose_errors(msg, own, banned)

    def _public_errors(self, msg: dict[str, Any], public: set[str], own: dict[str, dict[str, Any]]) -> list[str]:
        """Public fields with no word rule of their own: the title and detail of an idea issue,
        the evidence of a screen check and the critic's final opinion all reach verdict.json, so
        they name no ledger, issue, question or agent ids (those stay in the id lists and the agent
        log). Record issues stay out of the verdict, so their texts may name the number they are
        about, and the critic's opinion may not cite them. A figure in an idea issue's detail or a
        screen check's evidence (which becomes an issue's detail) is the value of a number the issue
        cites: verdict.json lists an issue with its numbers (bench 15.12: "20 kg/h" and "15,000 hours"
        in a detail, with no numbers on the issue)."""
        errors: list[str] = []
        for k, i in enumerate(msg.get("issues_opened", [])):
            if i.get("about", "idea") == "idea":
                for f in ("title", "detail"):
                    errors += id_problems(i[f], f"issues_opened[{k}].{f}", public)
                    errors += hedge_problems(i[f], f"issues_opened[{k}].{f}")
                errors += quantity_problems(i["detail"], f"issues_opened[{k}].detail", self._values(i.get("number_ids") or [], own), self._given(own))
        # Claims reach agent_log.jsonl, which a reader reads: no ledger, issue or local number ids.
        local = {n["id"] for n in msg.get("numbers", [])}
        for k, c in enumerate(msg.get("claims", [])):
            errors += id_problems(c["text"], f"claims[{k}].text", local)
        if (check := msg.get("screen_check")) is not None:
            for k, c in enumerate(check["checks"]):
                errors += id_problems(c["constraint"], f"screen_check.checks[{k}].constraint", public)
                errors += id_problems(c["evidence"], f"screen_check.checks[{k}].evidence", public)
                errors += hedge_problems(c["evidence"], f"screen_check.checks[{k}].evidence")
                errors += quantity_problems(c["evidence"], f"screen_check.checks[{k}].evidence", self._values(c["number_ids"], own), self._given(own))
        # The critic's reason for a fail is in verdict.json (screen_fails); a missing number's
        # explanation is its what_would_resolve_it there.
        for k, fr in enumerate(msg.get("fail_reviews") or []):
            errors += id_problems(fr["reason"], f"fail_reviews[{k}].reason", public)
        for n in msg.get("numbers", []):
            if n["kind"] == "missing":
                errors += word_problems(n["explanation"], f"number {n['id']}.explanation")
        if (opinion := msg.get("final_opinion")) is not None:
            record = sorted({x for r in opinion["reasons"] for x in r["issue_ids"]
                             if (i := self.issue(x)) is not None and i.about == "record"}, key=_issue_key)
            if record:
                errors.append(f"final_opinion: {record} are record issues; they stay out of the verdict, so leave them out of your opinion")
            for k, r in enumerate(opinion["reasons"]):
                errors += id_problems(r["text"], f"final_opinion.reasons[{k}].text", public)
        return errors

    def _update_errors(
        self, u: dict[str, Any], agent: str, role: str, rules: TurnRules, own: dict[str, dict[str, Any]]
    ) -> list[str]:
        issue = self.issue(u["issue_id"])
        if issue is None:
            return [f"issue_updates: {u['issue_id']!r} is not an issue id"]
        if issue.merged_into:
            return [f"issue_updates {issue.id}: it was merged into {issue.merged_into} as the same finding; update {issue.merged_into}"]
        status = u["status"]
        if status == issue.status:
            return []  # no change of status: applied as a note
        if status == "infeasible":
            if not rules.allow_infeasible or rules.phase == PhaseId.PLAN:
                return [f"issue_updates {issue.id}: the critic's final review is over; `infeasible` can no longer be set"]
            if issue.severity != "blocking" or issue.about != "idea":
                return [f"issue_updates {issue.id}: only a blocking issue about the idea can be `infeasible`"]
            if "fact" not in self._kinds(u["number_ids"], own):
                return [(
                    f"issue_updates {issue.id}: `infeasible` needs at least one `fact` number in `number_ids` that "
                    "rules the idea out; missing data is a `data_gap`, never infeasible"
                )]
            return []
        if status == "data_gap" and (gap := self._gap_errors(issue, u["number_ids"], own, "issue_updates")):
            return gap
        if role == "critic":
            if status == "answered":
                return [f"issue_updates {issue.id}: the critic resolves, reopens or marks data gaps; it does not answer"]
            if status == "open" and issue.status not in ("answered", "data_gap", "infeasible"):
                return [f"issue_updates {issue.id}: only an answered, data_gap or infeasible issue can be reopened (it is {issue.status})"]
            return []
        if issue.status == "resolved":
            return [f"issue_updates {issue.id}: the issue is already resolved"]
        if issue.status == "infeasible":
            return [f"issue_updates {issue.id}: the issue is marked infeasible; only the critic can reopen it"]
        if status == "open":
            return [f"issue_updates {issue.id}: only the critic can reopen an issue"]
        if status == "resolved" and issue.opened_by != agent:
            return [f"issue_updates {issue.id}: you did not open this issue; mark it `answered` and the critic decides"]
        return []

    def _gap_errors(self, issue: "Issue", number_ids: list[str], own: dict[str, dict[str, Any]], where: str) -> list[str]:
        """A data gap names what is missing: a `missing` number, cited by the update or carried by
        the issue already. Bench 15.12 (sample B): 17 of 19 standing issues were data gaps, among
        them findings the figures prove (a packaging machine too slow for the volume, a step no
        line has), each with no missing number."""
        if "missing" in self._kinds(number_ids, own) + self._kinds(issue.number_ids, {}):
            return []
        return [(
            f"{SOFT}{where} {issue.id}: a data gap cites the `missing` number that would settle it (record it "
            "in `numbers` if it is not in the ledger). If the figures already show the problem, it is not a gap: "
            "leave it open or answered for a change to settle"
        )]

    def _repeat_errors(self, msg: dict[str, Any]) -> list[str]:
        """One finding, one issue; one missing value, one number. A new idea issue whose title is
        close to another idea issue's (bench 15.12: one regulation issue for Armenia and one for
        Georgia), screen checks of one constraint split in two, and a new missing number whose label
        is close to a missing number of the ledger or of the same reply (the wholesale price per bag,
        recorded twice) are sent back: cite or update the one that exists."""
        errors: list[str] = []
        known = [(i.id, i.title) for i in self.issues if i.about == "idea" and not i.merged_into and i.status != "duplicate"]
        for k, i in enumerate(msg.get("issues_opened", [])):
            if i.get("about", "idea") != "idea":
                continue
            if near := next((x for x in known if _close(i["title"], x[1])), None):
                errors.append(
                    f"{SOFT}issues_opened[{k}]: {i['title']!r} is the finding of {near[0]} ({near[1]!r}); add to "
                    f"{near[0]} with an issue update, or say in the title what differs"
                )
            known.append((f"issues_opened[{k}]", i["title"]))
        checks = ((msg.get("screen_check") or {}).get("checks")) or []
        for k, c in enumerate(checks):
            if (near := next((j for j in range(k) if _close(c["constraint"], checks[j]["constraint"])), None)) is not None:
                errors.append(
                    f"{SOFT}screen_check.checks[{k}] repeats checks[{near}] ({checks[near]['constraint']!r}); check one "
                    "constraint once, for every market or product it covers"
                )
        # A corrected gap is no longer one, and a correction may keep the label of the gap it corrects
        # (bench 1512f: the critic asked for the dust-collection gap to be recorded again with the
        # right source, and the expert was sent back four times to cite the old one).
        gaps = [(x.id, x.label) for x in self.numbers.values() if x.kind == "missing" and not x.replaced_by]
        for n in msg.get("numbers", []):
            if n["kind"] != "missing":
                continue
            if near := next((g for g in gaps if g[0] != n.get("replaces") and _same_value(n["label"], g[1])), None):
                errors.append(
                    f"{SOFT}number {n['id']} ({n['label']!r}) is the missing value {near[0]} ({near[1]!r}); cite "
                    f"{near[0]} instead of recording it again, or, if {near[0]}'s source or wording is wrong, record "
                    f"this one with `replaces`: {near[0]!r}. If it is another value, say in its label what sets it "
                    "apart (natural or activated clay, retail or wholesale, which country)"
                )
            gaps.append((n["id"], n["label"]))
        return errors

    # --- the texts that reach the outputs -------------------------------------------------------

    def _number(self, ref: str | None, own: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        """A number of this reply or of the ledger, as a dict; None for an unknown id."""
        if ref in own:
            return own[ref]
        return self.numbers[ref].model_dump() if ref in self.numbers else None

    def _title_errors(self, title: str) -> list[str]:
        """The brief's title heads brief.md after the input id: it names the product only. Models
        copied the profile's file heading into it ('P06_waterproofing_construction - ...', 14.12)."""
        found = []
        if self.input_id and re.search(rf"(?<![\w-]){re.escape(self.input_id)}(?![\w-])", title):
            found.append(f"the input id {self.input_id!r}")
        if m := _FILE_NAME.search(title):
            found.append(f"a file name ({m.group(0)!r})")
        if not found:
            return []
        return [
            f"{WORDING}brief.title contains {' and '.join(found)}; name the product only, as a buyer would, "
            "e.g. 'Sulfur-bentonite soil fertilizer'. The heading puts the input id in front of it already"
        ]

    def _kinds(self, ids: list[str], own: dict[str, dict[str, Any]]) -> list[str]:
        return [own[i]["kind"] if i in own else self.numbers[i].kind for i in ids if i in own or i in self.numbers]

    def _given(self, own: dict[str, dict[str, Any]]) -> list[tuple[float, str]]:
        """The manager's figures (facts from the prompt or an attached file), as (value, unit): a text
        may state one with its unit without citing it (tai.run.lint.quantity_problems)."""
        numbers = [(n.kind, n.value, n.unit, n.source) for n in self.numbers.values()]
        numbers += [(n["kind"], n["value"], n["unit"], n["source"]) for n in own.values()]
        return [(value, unit) for kind, value, unit, source in numbers if kind == "fact" and value is not None
                and (source.startswith(PROMPT_SOURCE) or source.startswith("attachments/"))]

    def _values(self, ids: list[str], own: dict[str, dict[str, Any]]) -> list[float | None]:
        return [own[i]["value"] if i in own else self.numbers[i].value for i in ids if i in own or i in self.numbers]

    def _prose_errors(self, msg: dict[str, Any], own: dict[str, dict[str, Any]], banned: set[str]) -> list[str]:
        """The wording checks (tai.run.lint) on every output text of the reply, each against the
        rule declared on its field (tai.run.schema.text) and the numbers cited next to it."""
        models: dict[str, Any] = {"brief": Brief, "decision": Decision, "explanation": Explanation, "plan": PlanOutline}
        if isinstance(msg.get("section"), dict):
            models["section"] = section_model(tuple(f for f in PLAN_FIELDS if f in msg["section"]))
        errors: list[str] = []
        for key, model in models.items():
            for text, where, rule, cited in prose_fields(model, msg.get(key), key):
                errors += lint(
                    text, where, max_words=rule.max_words, cited=self._values(cited, own), given=self._given(own), banned_ids=banned,
                    hedges=rule.hedges, quantities=rule.quantities,
                )
        return errors

    def _section_errors(self, section: dict[str, Any], rules: TurnRules, own: dict[str, dict[str, Any]]) -> list[str]:
        errors: list[str] = []
        for k, eq in enumerate(section.get("equipment", [])):
            data_id = (eq["data_id"] or "").strip()
            if data_id and rules.files and not any(data_id in text for text in rules.files.values()):
                errors.append(f"section.equipment[{k}].data_id {data_id!r} is not in the data; use null for a machine the data does not list")
            elif not data_id and rules.files and (ids := listed_ids(eq["name"], rules.files)):
                errors.append(
                    f"{SOFT}section.equipment[{k}] {eq['name']!r} has no data_id, but the documents list a machine of "
                    f"that name ({', '.join(ids[:5]) + (', …' if len(ids) > 5 else '')}); give its id and plan with its listed capacity, or, if you mean "
                    "another machine (one to buy instead, rated for the plan), name it so that it differs (for "
                    "example 'substitute packaging machine rated 1 t/h')"
                )
        if (target := section.get("capacity_target")) is not None:
            n = self._number(target["number_id"], own)
            if n is not None and n["kind"] == "missing":
                errors.append(
                    "section.capacity_target: the target cannot be missing; where the data does not fix it, "
                    "choose one as a labelled `assumption` and say why"
                )
            elif n is not None and not _PER_PERIOD.search(n["unit"]):
                errors.append(
                    f"section.capacity_target: the target is in {n['unit']!r}; give the output per day, week, month "
                    "or year (e.g. 't/day', 't/year'), worked out from the line's rate as an `inference` whose "
                    "`explanation` gives the hours and the utilisation (keep figures out of `why`)"
                )
        for f in CHOICE_FIELDS:
            ref = (section.get(f) or {}).get("number_id")
            n = self._number(ref, own)
            given = n is not None and (n["source"].startswith(PROMPT_SOURCE) or "attachments/" in n["source"])
            if n is not None and n["kind"] == "fact" and not given:
                errors.append(
                    f"section.{f}: {ref} is a figure read from the data, but this field is the plan's choice. "
                    "Unless the prompt or an attached file gives it, record it as a new number: an `inference` that cites the figures "
                    "it is worked out from (a line's rate, the competitor prices), or a labelled `assumption`"
                )
        if (prices := section.get("competitor_prices")) is not None:
            bad = [i for i in prices["number_ids"] if self._kinds([i], own) != ["fact"]]
            if bad:
                errors.append(
                    f"section.competitor_prices: {bad} are not facts; list only prices read from rows of the data, "
                    "and when there are none, leave `number_ids` empty and say so in `gap`"
                )
            if not prices["number_ids"] and not (prices["gap"] or "").strip():
                errors.append("section.competitor_prices: no price and no `gap`; say which comparable price the data lacks")
        capex = self._number((section.get("capex") or {}).get("number_id"), own)
        if capex is not None and capex["kind"] == "assumption":
            budget = sorted(r for r in set(_NUMBER_REF.findall(capex["source"]))
                            if (b := self._number(r, own)) is not None and b["kind"] == "fact"
                            and (b["source"].startswith(PROMPT_SOURCE) or "attachments/" in b["source"])
                            and _BUDGET_LABEL.search(b["label"]))
            if budget:
                errors.append(
                    f"section.capex: the estimate rests on {budget}, the manager's spending limit. Estimate what the "
                    "equipment and works cost from what they are, then compare: when the estimate is over the limit, "
                    "say so in the explanation and raise an issue; never set the estimate to fit the limit"
                )
        for f in MONEY_FIELDS:
            ref = (section.get(f) or {}).get("number_id")
            n = self._number(ref, own)
            if n is not None and n["kind"] == "assumption" and n["source"].strip().lower() in ("", "none"):
                errors.append(
                    f"section.{f}: an assumed figure must say in its `source` the numbers or files it rests on "
                    "(e.g. the competitor prices it is set against); with no basis at all it is `missing`"
                )
        return errors + self._money_errors(section, own)

    def _field_number(self, f: str, section: dict[str, Any], own: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        """The number plan field `f` holds after this section: the section's, else the field's latest."""
        ref = section.get(f) if f in section else self.plan_fields.get(f)
        ref_id = (ref or {}).get("number_id") if isinstance(ref, dict) else None
        if ref_id is None:
            return None
        return self._number(ref_id if ref_id in own else self.current(ref_id), own)

    def _money_errors(self, section: dict[str, Any], own: dict[str, dict[str, Any]]) -> list[str]:
        """The money chain fits together (bench 1512i): code works the payback out from the price,
        cost, sales volume and CAPEX, so their units must match (tai.run.money), and the sales volume
        is demand, not the capacity target (P01 and P03 counted every unit made as sold). A problem
        is reported to whoever sets either field of the pair. Soft: accepted on the last attempt, the
        payback then stays missing and says why."""
        errors: list[str] = []
        chain = {f: self._field_number(f, section, own) for f in MONEY_CHAIN}
        for f, problem in unit_problems(chain).items():
            if f in section or ("price_per_unit" in section and f != "price_per_unit"):
                errors.append(f"{SOFT}section.{f}: {problem}")
        volume = chain["sales_volume"] if "sales_volume" in section else None
        target = self._field_number("capacity_target", section, own)
        if volume is not None and target is not None and volume["kind"] != "fact":
            cited = set(_NUMBER_REF.findall(f"{volume['source']} {volume.get('explanation', '')}"))
            same = volume["value"] is not None and volume["value"] == target["value"] and volume["unit"] == target["unit"]
            if target["id"] in cited or same:
                errors.append(
                    f"{SOFT}section.sales_volume: it is worked out from the capacity target, which assumes every unit "
                    "made is sold. Give the demand the plan expects (the prompt, the market data, or a labelled "
                    "assumption about buyers) and compare it with the capacity in the explanation"
                )
        return errors

    def _note_errors(self, notes: list[dict[str, Any]], roster_ids: set[str], rules: TurnRules, where: str) -> list[str]:
        errors = []
        for note in notes:
            to = note["agent"]
            if to not in rules.members - {CHAIR_ID}:
                errors.append(f"{where}: {to!r} is not a member of this phase (other than you)")
                continue
            if agent_role(to) == "expert":
                named = sorted(a for a in roster_ids - {to, CHAIR_ID} if names_id(note["text"], a))
                if named:
                    errors.append(
                        f"{where}: the note to {to!r} names {named}; experts do not know other agents exist. "
                        "Speak of findings or areas, not of agents"
                    )
        return errors

    def _reason_errors(self, reasons: list[dict[str, Any]], where: str, own: dict[str, dict[str, Any]]) -> list[str]:
        """One finding per reason: an issue is cited by one reason only (two reasons on one issue
        state it twice in verdict.json and brief.md), and a reason that cites an issue ruling the
        idea out rests on a fact or inference, never on missing data alone."""
        errors = []
        seen: dict[str, int] = {}
        for k, r in enumerate(reasons):
            errors += self._merged_cited(r["issue_ids"], f"{where}.reasons[{k}]")
            for x in r["issue_ids"]:
                if x in seen and seen[x] != k:
                    errors.append(f"{where}.reasons[{k}] cites {x}, which reasons[{seen[x]}] cites already; an issue belongs to one reason")
                seen.setdefault(x, k)
            ruling = [x for x in r["issue_ids"] if (i := self.issue(x)) is not None and i.about == "idea"
                      and i.severity == "blocking" and i.status == "infeasible"]
            if ruling and not {"fact", "inference"} & set(self._kinds(r["number_ids"], own)):
                errors.append(
                    f"{where}.reasons[{k}] cites {ruling}, which rule the idea out, but no `fact` or `inference` "
                    "number; cite the figure that rules it out, and put what is not known in a reason of its own"
                )
        return errors

    def _merged_cited(self, issue_ids: list[str], where: str) -> list[str]:
        return [f"{where} cites {x}, which was merged into {i.merged_into} as the same finding; cite {i.merged_into}"
                for x in issue_ids if (i := self.issue(x)) is not None and i.merged_into]

    def _duplicate_errors(self, dups: list[dict[str, Any]], rules: TurnRules) -> list[str]:
        """The critic's `duplicates`: sets of issues that state one finding (in the screen, issues
        opened from the checks; in the final review, the standing idea issues). Each issue in one
        set at most; in the screen a failed check's issue is never merged into an unknown one (the
        fail would vanish from the screen)."""
        errors: list[str] = []
        seen: set[str] = set()
        allowed = sorted(rules.mergeable, key=_issue_key)
        for k, d in enumerate(dups):
            if not d["merge"]:
                errors.append(f"duplicates[{k}]: name at least one issue in `merge`, or leave the entry out")
            for x in [d["keep"], *d["merge"]]:
                if x not in rules.mergeable:
                    errors.append(f"duplicates[{k}]: {x} cannot be merged now; merge only {allowed}")
                elif x in seen:
                    errors.append(f"duplicates[{k}]: {x} is named twice; give each issue in one entry only")
                seen.add(x)
            keep = self.issue(d["keep"])
            # In the plan only issues opened in the plan can change (the verdict rests on the rest).
            if rules.phase == PhaseId.PLAN:
                settled = [x for x in d["merge"] if (i := self.issue(x)) is not None and i.phase != PhaseId.PLAN]
                if settled:
                    errors.append(f"duplicates[{k}]: {settled} are from before the plan; merge only issues opened in the plan, keeping the earlier one")
            # In the screen an `open` issue is a failed check (unknown ones are data gaps).
            fails = [x for x in d["merge"] if x in rules.mergeable and (i := self.issue(x)) is not None and i.status == "open"]
            if rules.phase == PhaseId.SCREEN and keep is not None and keep.status != "open" and fails:
                errors.append(f"duplicates[{k}]: {fails} come from failed checks; keep a failed check's issue, not {keep.id}")
        return errors

    def merge_duplicates(self, dups: list[dict[str, Any]], turn: int) -> list[str]:
        """Close each issue in `merge` as a duplicate of `keep`: its numbers move to `keep`, which
        becomes blocking if a merged issue was. One finding, one record. Returns the ids closed."""
        closed = []
        for d in dups:
            keep = self.issue(d["keep"])
            for x in d["merge"]:
                i = self.issue(x)
                if keep is None or i is None or i is keep or i.merged_into or keep.merged_into:
                    continue
                if keep.status not in (*STANDING, "infeasible") or (i.status == "infeasible" and keep.status != "infeasible"):
                    continue  # the critic changed a status in the same reply: the merge would hide a finding
                # An issue from before the plan keeps the severity the verdict rests on.
                if i.severity == "blocking" and keep.severity != "blocking" and (keep.phase == PhaseId.PLAN or i.phase != PhaseId.PLAN):
                    keep.severity = "blocking"
                keep.number_ids += [n for n in i.number_ids if n not in keep.number_ids]
                keep.merged_from.append(i.id)
                keep.history.append(IssueEvent(turn=turn, agent=CRITIC_ID, action="note", note=f"{i.id} merged into it: {d['reason']}"))
                i.merged_into = keep.id
                self._set_status(i.id, "duplicate", turn, CRITIC_ID, f"same finding as {keep.id}: {d['reason']}")
                closed.append(i.id)
        return closed

    def kept(self, issue_id: str) -> str:
        """The issue a finding is recorded under: `issue_id`, or the issue it was merged into."""
        while (i := self.issue(issue_id)) is not None and i.merged_into:
            issue_id = i.merged_into
        return issue_id

    def open_check_issues(self, record: TurnRecord) -> list[str]:
        """Open one issue per screen check that failed (blocking, open) or is unknown (a data gap:
        blocking when the screener says a fail would stop the idea, else minor), so a finding is
        recorded once and reaches the verdict as an issue. The check gets the issue's id
        (`issue_id`). Returns the ids opened."""
        opened = []
        check = (record.message or {}).get("screen_check") or {"checks": []}
        for c in check["checks"]:
            if c["status"] not in ("fail", "unknown"):
                continue
            fail = c["status"] == "fail"
            issue = Issue(
                id=f"I{len(self.issues) + 1}", phase=record.phase, opened_by=record.agent, against_agent=record.agent,
                title=c["constraint"], detail=c["evidence"],
                severity="blocking" if fail or c.get("would_stop_idea", True) else "minor",
                status="open" if fail else "data_gap", number_ids=list(c["number_ids"]),
                history=[IssueEvent(turn=record.n, agent=record.agent, action="opened" if fail else "data_gap",
                                    note=f"screen check {c['status']}: {c['evidence']}")],
            )
            self.issues.append(issue)
            c["issue_id"] = issue.id
            opened.append(issue.id)
        return opened

    def confirm_fail(self, issue_id: str, turn: int, reason: str) -> None:
        """The critic confirmed the failed check behind `issue_id`: it rules the idea out."""
        self._set_status(issue_id, "infeasible", turn, CRITIC_ID, f"screen fail confirmed: {reason}")

    def _decision_errors(self, d: dict[str, Any], rules: TurnRules) -> list[str]:
        errors = []
        got = [p["agent"] for p in d["positions"]]
        if sorted(got) != sorted(rules.positions_for):
            errors.append(f"decision.positions: give exactly one position for each of {sorted(rules.positions_for)}; you gave {got}")
        label = self.computed_label()
        record = sorted({x for item in d["reasons"] + d["changes"] for x in item["issue_ids"]
                         if (i := self.issue(x)) is not None and i.about == "record"}, key=_issue_key)
        if record:
            errors.append(f"decision: {record} are record issues; they stay out of the verdict")
        if not d["reasons"]:
            errors.append("decision.reasons: give at least one reason")
        errors += self._reason_errors(d["reasons"], "decision", {})
        for k, c in enumerate(d["changes"]):
            errors += self._merged_cited(c["issue_ids"], f"decision.changes[{k}]")
        for k, r in enumerate(d["reasons"]):
            if not (r["issue_ids"] or r["number_ids"]):
                errors.append(f"decision.reasons[{k}] cites no issue and no number")
        cover = _ids(self.idea_issues("blocking", ("infeasible",)) if label == "not_valid" else self.idea_issues("blocking", STANDING))
        in_reasons = {x for r in d["reasons"] for x in r["issue_ids"]}
        if missing := sorted(cover - in_reasons, key=_issue_key):
            errors.append(f"decision.reasons: together they must cite {missing}")
        if label == "valid_with_changes":
            standing = _ids(self.idea_issues("blocking", STANDING) + self.idea_issues("minor", STANDING))
            for k, c in enumerate(d["changes"]):
                if not c["issue_ids"]:
                    errors.append(f"decision.changes[{k}] cites no issue; a change settles at least one standing issue")
                if settled := sorted(set(c["issue_ids"]) - standing, key=_issue_key):
                    errors.append(f"decision.changes[{k}] cites {settled}, which are not standing; cite only issues still open, answered or data gaps")
            if missing := sorted(cover - {x for c in d["changes"] for x in c["issue_ids"]}, key=_issue_key):
                errors.append(f"decision.changes: together they must cite every standing blocking issue; missing {missing}")
        elif d["changes"]:
            errors.append(f"decision.changes must be empty: the label is {label}")
        return errors

    def apply_turn(self, record: TurnRecord, msg: dict[str, Any]) -> dict[str, Any]:
        """Fold a checked reply into the state. Returns the reply with ledger and issue ids."""
        t, agent = record.n, record.agent
        rename = self._number_ids(msg.get("numbers", []), t)
        msg = _rename_number_refs(msg, rename)
        for n in msg.get("numbers", []):
            n["id"] = rename[n["id"]]
            # A source or explanation that names a number of the same reply by its short id
            # ("t001.n3, n3") names it by its ledger id.
            for f in ("source", "explanation"):
                n[f] = _LOCAL_REF.sub(lambda m: rename.get(m.group(0), m.group(0)), n[f])
            if n["id"] in self.numbers:
                # A figure the ledger holds already (see _number_ids): the reply, which the agent
                # sees again in its pool, shows the id it is kept under.
                n["kept_as"] = n["id"]
                continue
            self.numbers[n["id"]] = LedgerNumber(**n, by_agent=agent, turn=t)
            if (old := n.get("replaces")) and old in self.numbers:
                self._replace(old, n["id"], t, agent)
        if "issues_opened" in msg:
            opened = []
            for i in msg["issues_opened"]:
                issue = Issue(
                    id=f"I{len(self.issues) + 1}", phase=record.phase, opened_by=agent,
                    against_agent=i.get("against_agent"), title=i["title"], detail=i["detail"], severity=i["severity"],
                    about=i.get("about", "idea"), number_ids=list(dict.fromkeys(i.get("number_ids") or [])),
                    history=[IssueEvent(turn=t, agent=agent, action="opened", note=i["detail"])],
                )
                self.issues.append(issue)
                opened.append({"id": issue.id, **i})
            msg["issues_opened"] = opened
        for u in msg.get("issue_updates", []):
            self._set_status(u["issue_id"], u["status"], t, agent, u["note"])
            if u["status"] in CARRIED:
                self._carry(u["issue_id"], u["number_ids"], CARRIED[u["status"]])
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
                self._carry(u["issue_id"], u.get("number_ids") or [], CARRIED["data_gap"])
            for note in mod["notes"]:
                self.send(note["agent"], InboxItem(kind="note", turn=t, text=note["text"], issue_ids=note["issue_ids"], number_ids=note["number_ids"]))
        if "brief" in msg:
            self.brief = msg["brief"]
        if isinstance(msg.get("section"), dict):
            for f, value in msg["section"].items():
                self._supersede(f, value, t, agent)
                self.plan_fields[f] = value
        # The chair and the critic see every other agent's turn (the critic not the intake brief,
        # which is in its first message).
        if agent != CHAIR_ID:
            self.send(CHAIR_ID, InboxItem(kind="turn", turn=t))
        if agent != CRITIC_ID and record.phase != PhaseId.INTAKE:
            self.send(CRITIC_ID, InboxItem(kind="turn", turn=t))
        return msg

    def _number_ids(self, numbers: list[dict[str, Any]], t: int) -> dict[str, str]:
        """Local id -> ledger id for the numbers of turn `t`. A local id already written with this
        turn's prefix keeps it (no `t011.t011.n1`). A number the ledger holds already (same
        `figure_key`, one `reusable` by it) keeps the ledger's first id: experts who never see each
        other's turns recorded PL-0001's capacity, power and footprint and the hours worked out from
        them twice (bench 1512d, t009 and t017). Facts go first, so that an inference worked out
        from a reused fact is compared with its ledger id in its source."""
        rename = {n["id"]: _ledger_id(n["id"], t) for n in numbers}
        first: dict[tuple, str] = {}
        for x in sorted(self.numbers.values(), key=lambda x: x.turn):
            if x.replaced_by is None and reusable(k := figure_key(x)):
                first.setdefault(k, x.id)  # type: ignore[arg-type]
        for n in sorted(numbers, key=lambda n: n["kind"] != "fact"):
            if n.get("replaces"):
                continue  # a correction is a new number
            source = _LOCAL_REF.sub(lambda m: rename.get(m.group(0), m.group(0)), n["source"])
            key = figure_key({**n, "source": source})
            if not reusable(key):
                continue
            if key in first:
                rename[n["id"]] = first[key]
            else:
                first[key] = rename[n["id"]]  # type: ignore[index]
        return rename

    def _supersede(self, field: str, value: Any, turn: int, agent: str) -> None:
        """A plan field set again holds a new figure: the one it held is corrected by it, so the
        outputs cite only the new one (bench 1512i: P05's revised payback said "Replaces t049.n12" in
        its explanation without `replaces`, and plan.json listed both paybacks and the cost twice).
        Not across units, and a fact only by a fact (as `replaces`)."""
        prev = self.plan_fields.get(field)
        if not (isinstance(prev, dict) and isinstance(value, dict)):
            return
        old_id, new_id = prev.get("number_id"), value.get("number_id")
        if not (isinstance(old_id, str) and isinstance(new_id, str)):
            return
        old_id = self.current(old_id)
        old, new = self.numbers.get(old_id), self.numbers.get(new_id)
        if old is None or new is None or old_id == new_id or old.replaced_by or new.replaced_by:
            return
        if old.unit.strip().casefold() != new.unit.strip().casefold() or (old.kind == "fact" and new.kind != "fact"):
            return
        new.replaces = new.replaces or old_id
        self._replace(old_id, new_id, turn, agent)

    def _replace(self, old: str, new: str, turn: int, agent: str) -> None:
        """`new` corrects `old`: issues that cite `old` cite `new` (the cost of 1.4 USD/bag whose
        parts add up to 1.253 stayed on three issues after the critic recorded the sum, bench 1512d).
        Replies already applied keep their ids; the outputs follow `replaced_by` (RunState.current)."""
        self.numbers[old].replaced_by = new
        for i in self.issues:
            if old in i.number_ids:
                i.number_ids = list(dict.fromkeys(new if x == old else x for x in i.number_ids))
                i.history.append(IssueEvent(turn=turn, agent=agent, action="note", note=f"number {old} corrected by {new}"))

    def _carry(self, issue_id: str, number_ids: list[str], kind: str) -> None:
        """The numbers of `kind` a data_gap or infeasible update cites become the issue's: verdict.json
        lists an issue with the missing values, or the facts, that its status rests on. Only those:
        bench 1512c's payback issue gathered 20 numbers when every number an update named was added."""
        if (issue := self.issue(issue_id)) is not None:
            issue.number_ids += [x for x in number_ids if x not in issue.number_ids and x in self.numbers
                                 and self.numbers[x].kind == kind]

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


def _ledger_id(local_id: str, turn: int) -> str:
    """The ledger id a local number id gets in turn `turn`: `n1` -> `t011.n1`; `t011.n1` stays."""
    prefix = f"t{turn:03d}."
    return local_id if local_id.startswith(prefix) else prefix + local_id


# The numbers a status change adds to its issue: a data gap's missing values, an infeasible issue's facts.
CARRIED = {"data_gap": "missing", "infeasible": "fact"}
_STOP_WORDS = frozenset(
    "a an the of in for and or to on at by per with from as is are be no not its their this that".split()
)
SAME_VALUE_WORDS = 3  # a label of this many words held whole in another names the same value
CLOSE_AT = 2 / 3  # word overlap (Jaccard) from which two titles or labels name one thing: one word apart in six


def _content_words(text: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[\w-]+", text.casefold()) if w not in _STOP_WORDS)


def _close(a: str, b: str) -> bool:
    """Two titles or labels that share most of their words: 'Mandatory regulation for cat litter
    in Armenia' and '... in Georgia' (4 of 6 words), 'Wholesale price per 5 kg bag' and 'Net
    wholesale price per 5 kg bag'. 'Swelling index of natural clay' and '... of activated clay'
    (3 of 5) stay apart."""
    x, y = _content_words(a), _content_words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= CLOSE_AT - 1e-9


def _same_value(a: str, b: str) -> bool:
    """Two missing numbers' labels that name one value: close, and one label's words hold the
    other's ('Wholesale price per 5 kg bag' and 'Net wholesale price per 5 kg bag'). Labels that
    differ both ways name two values: 'Retail price ... in Armenia' and 'Wholesale price ... in
    Armenia', or '... in Armenia' and '... in Georgia' (bench 1512c: told they were one value, the
    market expert merged retail and wholesale prices of two countries into one number). A label of
    three words or more held whole in a longer one is the same value however much longer the other
    is ('Dryer gas consumption' and 'Dryer gas consumption for listed lines', bench 1512c)."""
    x, y = _content_words(a), _content_words(b)
    small = min(len(x), len(y))
    return (x <= y or y <= x) and (_close(a, b) or small >= SAME_VALUE_WORDS)


_DOC_IN_SOURCE = re.compile(r"[\w./-]+\.(?:md|csv|txt)\b")
_LEDGER_REF = re.compile(r"\bt\d{3}\.n\d+\b")
_ROW_ID = re.compile(r"\b[A-Z]{1,6}-\d{2,}\b")  # a document row's id: PL-0001, EQ-0009


def listed_ids(name: str, files: dict[str, str]) -> list[str]:
    """The row ids of the CSV documents' rows that have a cell reading `name` (case ignored): a plan
    machine with no `data_id` whose name a document lists (bench 1512f: the plan's 'Disc pelletizer'
    and 'Automatic packaging machine' are EQ-0009 and EQ-0012, and the brief said the documents did
    not list them). The row id is the row's first cell."""
    want = " ".join((name or "").split()).casefold()
    if not want:
        return []
    ids: set[str] = set()
    for path, text in files.items():
        if not path.lower().endswith(".csv"):
            continue
        for row in csv.reader(io.StringIO(text)):
            if row and _ROW_ID.fullmatch(row[0].strip()) and any(" ".join(c.split()).casefold() == want for c in row[1:]):
                ids.add(row[0].strip())
    return sorted(ids)


def figure_key(n: "LedgerNumber | dict[str, Any]") -> tuple | None:
    """What makes two numbers one figure; None when code cannot tell (a missing value, a figure with
    no document or number behind it).
    - A figure the manager gives (the prompt or an attached file): its kind, value, unit and label
      (bench 1512c: the budget, the bag size and the volume, each from the prompt and again from the
      attachment).
    - A document fact: its kind, value, unit, documents and the row ids its source names (PL-0001).
      Two rows of one document with the same value are two figures.
    - An inference or assumption: its kind, value, unit and what it rests on, the documents and the
      ledger numbers its source names (two inferences of 1000 kg/h, both from t009.n4, bench 1512c)."""
    get = n.get if isinstance(n, dict) else lambda k: getattr(n, k)
    if get("value") is None:
        return None
    kind, value, source = get("kind"), get("value"), get("source")
    unit = get("unit").strip().casefold()
    if kind == "fact" and (source.startswith(PROMPT_SOURCE) or source.startswith("attachments/")):
        return (kind, value, unit, "manager", " ".join(get("label").casefold().split()))
    docs = frozenset(_DOC_IN_SOURCE.findall(source))
    if kind == "fact":
        return (kind, value, unit, docs, frozenset(_ROW_ID.findall(source))) if docs else None
    basis = docs | frozenset(_LEDGER_REF.findall(source))
    return (kind, value, unit, basis) if basis else None


def reusable(key: tuple | None) -> bool:
    """Whether a number with this key is kept under the ledger's first id when it is recorded
    again: a manager's figure, a document fact read from a named row, or an inference or assumption
    worked out from ledger numbers. A document fact with no row id (a markdown table) or a figure
    worked out from documents alone could be a second value of the same size; only the outputs merge
    those (tai.run.outputs.distinct_numbers)."""
    if key is None:
        return False
    if key[0] == "fact":
        return key[3] == "manager" or bool(key[4])
    return any(_LEDGER_REF.fullmatch(x) for x in key[3])


_BRIEF_TEXTS = ("product", "application", "scale", "target_markets", "requirements", "questions_asked",
                "contradictions", "gaps")


def _brief_id_errors(brief: dict[str, Any]) -> list[str]:
    """The brief's texts reach brief.md and every expert's first message, where a number id means
    nothing: the chair wrote 'Bag size is stated in numbers n2' (bench 1512d)."""
    errors = []
    for f in _BRIEF_TEXTS:
        value = brief.get(f)
        for k, text in enumerate(value if isinstance(value, list) else [value]):
            if isinstance(text, str) and (refs := sorted(set(_NUMBER_REF.findall(text)))):
                where = f"brief.{f}" + (f"[{k}]" if isinstance(value, list) else "")
                errors.append(f"{WORDING}{where} names {refs}; give the figure itself (value and unit) and put its id "
                              "in brief.number_ids")
    return errors


def _title_key(title: str) -> str:
    """An issue title compared without case, punctuation or spacing."""
    return " ".join(re.sub(r"[^\w\s]", " ", title.casefold()).split())


def _issue_key(issue_id: str) -> int:
    return int(issue_id[1:]) if issue_id[1:].isdigit() else 0


def _ids(issues: list[Issue]) -> set[str]:
    return {i.id for i in issues}


def collect_ids(node: Any, key: str) -> list[str]:
    """Every id in a `key` list (number_ids or issue_ids) anywhere in the message. For number_ids,
    a single `number_id` (plan fields) counts too."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key and isinstance(v, list):
                out += [x for x in v if isinstance(x, str)]
            elif key == "number_ids" and k == "number_id" and isinstance(v, str):
                out.append(v)
            else:
                out += collect_ids(v, key)
    elif isinstance(node, list):
        for x in node:
            out += collect_ids(x, key)
    return out


def _rename_number_refs(node: Any, rename: dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {
            k: [rename.get(x, x) for x in v] if k == "number_ids" and isinstance(v, list)
            else rename.get(v, v) if k == "number_id" and isinstance(v, str)
            else _rename_number_refs(v, rename)
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_rename_number_refs(x, rename) for x in node]
    return node
