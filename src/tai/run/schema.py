"""The structured message an agent returns from one turn.

Experts and the critic return the same envelope (summary, claims, numbers, issues opened, issue
updates, and on most steps one question for the chair) plus at most one step-specific payload.
The chair adds no facts: its envelope is the summary alone (plus `numbers` at intake, for the
figures the input gives) and its work is in the payload. There is one pydantic model per step
(and per "may ask" flag), and a strict JSON schema generated from it that goes to the model as
`ChatRequest.json_schema`.

Numbers: an agent lists every number it states in `numbers`, under a local id (`n1`, `n2`, ...)
that is unique in its message. Claims and payloads refer to numbers by id: a local id, or the
id of a number already in the run's ledger (`t003.n1`). Code renames local ids to ledger ids
when the turn is applied, so every number in the run has exactly one {value, unit, kind, source}.
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from tai.orchestrator.phases import CHAIR_ID, CRITIC_ID, PhaseId, VerdictLabel

NumberKind = Literal["fact", "inference", "assumption", "missing"]
Severity = Literal["blocking", "minor"]
IssueStatus = Literal["open", "answered", "resolved", "data_gap"]
AgentRole = Literal["chair", "critic", "expert"]
CHAIR_SELF = "chair"  # route target: the chair answers the question itself


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- envelope ----------------------------------------------------------------------------------


class NumberIn(_Strict):
    id: str = Field(description="Local id, unique in this message: n1, n2, ...")
    label: str = Field(description="What the number measures, e.g. 'Fe2O3 content of our clay'.")
    value: float | None = Field(description="The value. null only when kind is `missing`.")
    unit: str = Field(description="Unit, e.g. '%', 'USD', 't/h', 'USD/t'. Use '1' for a plain count or ratio.")
    kind: NumberKind = Field(
        description=(
            "fact: stated in a provided document or the idea text; inference: derived from other "
            "numbers; assumption: your own estimate, not in the data; missing: needed but not available."
        )
    )
    source: str = Field(
        description=(
            "fact: the file path (and row or section), or `input` for the idea text; inference: the "
            "derivation, naming the number ids used; assumption: why this value; missing: what data "
            "or test would give it."
        )
    )


class Claim(_Strict):
    text: str = Field(description="One statement. Refer to numbers by id, do not restate values without one.")
    number_ids: list[str] = Field(description="Ids of the numbers this claim relies on (local or ledger ids).")


class CitedClaim(_Strict):
    text: str = Field(description="One statement, backed by the issues and numbers it cites.")
    issue_ids: list[str] = Field(description="Ids of the issues this relies on, e.g. I3. Empty if none.")
    number_ids: list[str] = Field(description="Ledger ids of the numbers this relies on, e.g. t012.n1. Empty if none.")


class _IssueBase(_Strict):
    title: str = Field(description="Short name of the problem.")
    detail: str = Field(description="What is wrong and why it matters.")
    severity: Severity = Field(description="blocking: the idea cannot be judged valid while this stands.")

    @model_validator(mode="before")
    @classmethod
    def fill_title(cls, data: Any) -> Any:
        # Safety net: a model may still leave `title` out. It only labels the issue, so derive it
        # from the detail instead of failing the turn.
        if isinstance(data, dict) and not data.get("title") and isinstance(data.get("detail"), str):
            first = data["detail"].split(". ")[0].strip()
            data = {**data, "title": first if len(first) <= 80 else first[:77] + "..."}
        return data


class IssueIn(_IssueBase):
    """An issue an expert raises. Experts do not know other agents, so they cannot say whose
    work it concerns; the chair assigns it in its next moderation turn."""


class CriticIssueIn(_IssueBase):
    against_agent: str | None = Field(description="Id of the agent whose output the issue is about, or null.")


class IssueUpdate(_Strict):
    issue_id: str = Field(description="Id of an existing issue, e.g. I2.")
    status: Literal["open", "answered", "resolved", "data_gap"] = Field(
        description=(
            "answered: you addressed it with evidence; resolved: the answer is accepted (only the "
            "critic, or whoever opened the issue); data_gap: it cannot be settled with the data "
            "available (say which data would settle it); open: reopen an answered issue (critic only)."
        )
    )
    note: str = Field(description="The evidence or the reason, citing number ids where they matter.")


# --- step payloads -----------------------------------------------------------------------------


class Brief(_Strict):
    product: str = Field(description="What the product is, in plain English.")
    application: str = Field(description="What it is used for and by whom.")
    target_markets: list[str] = Field(description="Countries or regions named in the input; empty if none.")
    scale: str = Field(description="Volumes, line size or budget named in the input, or 'not stated'.")
    requirements: list[str] = Field(description="Product requirements stated in the input (properties, colour, standards...).")
    number_ids: list[str] = Field(description="Ids of the figures given in the input (each one in `numbers`, kind fact, source input).")
    questions_asked: list[str] = Field(description="The questions the input asks.")
    contradictions: list[str] = Field(description="Fields of the input that contradict each other.")
    gaps: list[str] = Field(description="Information needed to judge the idea that the input does not give.")
    input_language: str


class ConstraintCheck(_Strict):
    constraint: str = Field(description="The hard constraint checked.")
    status: Literal["pass", "fail", "unknown"]
    evidence: str = Field(description="Why, citing the document.")
    number_ids: list[str]


class ScreenCheck(_Strict):
    result: Literal["pass", "fail"] = Field(
        description="fail only if a hard constraint in your area certainly cannot be met; unknown data is not a fail."
    )
    checks: list[ConstraintCheck]


class FailReview(_Strict):
    agent: str = Field(description="The screener whose fail you review.")
    confirmed: bool = Field(description="true if the evidence really shows a hard constraint cannot be met.")
    reason: str


class Position(_Strict):
    leaning: VerdictLabel = Field(description="Where you stand now, from your area only.")
    reasoning: str


class Answer(_Strict):
    question_id: str = Field(description="Id of the question you answer, e.g. Q1.")
    text: str = Field(description="The answer. Numbers go in `numbers` and `claims` as usual.")


class AgentNote(_Strict):
    agent: str = Field(description="Id of the agent this note is for.")
    text: str = Field(
        description=(
            "What this agent needs to know, in your words. To an expert, never name another agent "
            "or say that other agents exist: speak of findings, not of who found them."
        )
    )
    issue_ids: list[str] = Field(description="Issues this note refers to; code inserts them word for word.")
    number_ids: list[str] = Field(description="Ledger numbers this note refers to; code inserts them word for word.")


class Assignment(_Strict):
    issue_id: str
    against_agent: str = Field(description="Id of the phase member whose area or output the issue concerns.")


class ChairIssueUpdate(_Strict):
    issue_id: str
    status: Literal["data_gap"] = Field(description="The chair may only mark an issue as a data gap.")
    note: str = Field(description="Which data would settle it.")


class Route(_Strict):
    to: str = Field(description="Id of the phase member who should answer the pending question, or `chair` to answer it yourself.")
    answer: str | None = Field(description="Your answer when `to` is `chair` (procedural or scope questions only); else null.")


class Next(_Strict):
    action: Literal["continue", "call_critic", "skip_agent", "end_phase"] = Field(
        description=(
            "continue: the next agent in the order speaks; call_critic: the critic reviews now; "
            "skip_agent: `agent` has said enough and is skipped for the rest of the phase; "
            "end_phase: the phase has done its job (only when no blocking issue is open)."
        )
    )
    agent: str | None = Field(description="The agent to skip, for skip_agent; else null.")


class PhaseOpening(_Strict):
    openings: list[AgentNote] = Field(description="Exactly one opening for each member of the phase other than you.")


class Moderation(_Strict):
    notes: list[AgentNote] = Field(description="Notes to the agents that should know about the last turn. Empty if none.")
    assignments: list[Assignment] = Field(description="Assign issues that concern no agent yet to the agent they concern. Empty if none.")
    issue_updates: list[ChairIssueUpdate] = Field(description="Issues to mark as data gaps. Empty if none.")
    route: Route | None = Field(description="Required when a question is waiting for you to route it; else null.")
    next: Next


class FinalOpinion(_Strict):
    label: VerdictLabel = Field(description="The verdict you recommend.")
    reasons: list[CitedClaim] = Field(description="Why, each backed by issues or numbers.")


class FinalQuestion(_Strict):
    question: str | None = Field(description="One question for every debate expert before you decide, or null to ask none.")


class FinalAnswer(_Strict):
    text: str = Field(description="Your answer to the chair's final question.")
    leaning: VerdictLabel = Field(description="Where you stand now, from your area only.")


class StancePosition(_Strict):
    agent: str = Field(description="Id of a debate expert.")
    stance: VerdictLabel
    text: str = Field(description="Its final position in a sentence or two.")
    issue_ids: list[str]
    number_ids: list[str]


class Decision(_Strict):
    label: VerdictLabel
    reasons: list[CitedClaim] = Field(description="Why the verdict is what it is, each backed by issues or numbers.")
    conditions: list[CitedClaim] = Field(
        description="For conditional: concrete conditions the team could meet that would make the idea valid. Else empty."
    )
    open_questions: list[str] = Field(description="What is still unknown and how to find out.")
    positions: list[StancePosition] = Field(description="One for every debate expert listed in the task.")


class Explanation(_Strict):
    reasons: list[Claim] = Field(description="Why the verdict is what it is, each backed by numbers.")
    conditions: list[Claim] = Field(description="Empty for not_valid.")
    open_questions: list[str] = Field(description="What is still unknown and how to find out.")


class Section(_Strict):
    title: str
    objective: str
    steps: list[Claim] = Field(description="Concrete actions, in order, with the numbers they rely on.")
    open_points: list[str] = Field(description="What is missing or must be checked before acting.")


class PlanOutline(_Strict):
    summary: str = Field(description="The plan in a few sentences.")
    section_order: list[str] = Field(description="Agent ids whose sections make up the plan, in order.")
    milestones: list[Claim]
    open_points: list[str]


# --- steps -------------------------------------------------------------------------------------

ANSWER_STEP = "answer"
MODERATE_STEP = "moderate"
OPEN_STEP = "open"

# Envelope kinds: "full" (experts and the critic), "chair" (summary only), "chair_numbers"
# (summary and numbers: intake, where the chair records the figures the input gives).
Envelope = Literal["full", "chair", "chair_numbers"]


@dataclass(frozen=True)
class StepSpec:
    phase: PhaseId | None  # None: valid in any phase (answer, moderate, open)
    step: str
    role: AgentRole
    task: str  # what the agent must do in this turn; goes into the user message
    payload_key: str | None = None
    payload: Any = None  # a model class, or a list[...] of one
    envelope: Envelope = "full"


_STEPS: list[StepSpec] = [
    StepSpec(
        PhaseId.INTAKE, "normalize", "chair",
        "Turn the idea into a structured English brief. Translate faithfully; do not judge the idea "
        "and add no facts of your own. Every figure the input gives goes into `numbers` with kind "
        "`fact` and source `input`. List contradictions inside the input and the gaps that matter "
        "for judging it.",
        "brief", Brief, envelope="chair_numbers",
    ),
    StepSpec(
        None, OPEN_STEP, "chair",
        "Open this phase. Write one opening for each member listed below: what this phase needs "
        "from them, and what from the record so far concerns their area (cite issue and number "
        "ids; code inserts them word for word). Openings may differ per agent; do not steer an "
        "expert toward a conclusion. To an expert, never name another agent.",
        "phase_opening", PhaseOpening, envelope="chair",
    ),
    StepSpec(
        None, MODERATE_STEP, "chair",
        "Moderate after the turn(s) shown below. (1) Write a note to each agent that should know about "
        "them, citing issue and number ids; leave out agents it does not concern. (2) Assign every "
        "issue that concerns no agent yet. (3) If a question is waiting for you to route, set "
        "`route`. (4) Choose `next`. Add no facts of your own.",
        "moderation", Moderation, envelope="chair",
    ),
    StepSpec(
        PhaseId.SCREEN, "checks", "expert",
        "Check the brief against the hard constraints in your area only (for example raw-material "
        "properties or mandatory regulation). Report `fail` only when a constraint certainly cannot "
        "be met with the data given, and cite the evidence; data that is missing is `unknown`, not a fail.",
        "screen_check", ScreenCheck,
    ),
    StepSpec(
        PhaseId.SCREEN, "critic_review", "critic",
        "Review the screen checks shown below. For every screener that reported `fail` give one entry in "
        "`fail_reviews`: confirm it only if the cited evidence really shows the constraint cannot "
        "be met; reject it if it rests on missing data, a misread document or an assumption. "
        "`fail_reviews` stays empty if nobody failed. Open issues for the debate where a check "
        "that passed looks weak, naming the agent.",
        "fail_reviews", list[FailReview],
    ),
    StepSpec(
        PhaseId.DEBATE, "openings", "expert",
        "Give your opening assessment of the idea from your area only. Open an issue for every "
        "problem that could make the idea not valid (blocking) or weaker (minor).",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "rounds", "expert",
        "Respond to what the chair passed on to you: address the issues that concern your area "
        "with evidence (mark them `answered`, or `data_gap` if the data cannot settle them), raise "
        "new ones if needed, and update your position.",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "review", "critic",
        "Review the turns shown below. Open an issue for each weak assumption, unsourced or mislabelled "
        "number, contradiction between agents or unsupported conclusion, naming the agent. Mark "
        "issues `resolved` when the answer holds, reopen (`open`) answered ones that do not.",
    ),
    StepSpec(
        PhaseId.VERDICT, "critic_final", "critic",
        "The debate is over. Update the issue statuses one last time (resolve what was answered "
        "with evidence, reopen what was not, mark data gaps), then give your final opinion: the "
        "label you recommend and why, citing issues and numbers.",
        "final_opinion", FinalOpinion,
    ),
    StepSpec(
        PhaseId.VERDICT, "final_question", "chair",
        "Before you decide, you may ask every debate expert one final question (the same question "
        "for all), for example to make each state where it stands on a contested issue. Set it to "
        "null if the record is already clear.",
        "final_question", FinalQuestion, envelope="chair",
    ),
    StepSpec(
        PhaseId.VERDICT, "final_answer", "expert",
        "Answer the chair's final question from your area, and say where you stand now.",
        "final_answer", FinalAnswer,
    ),
    StepSpec(
        PhaseId.VERDICT, "decide", "chair",
        "Decide the verdict from the record. `valid`: no blocking issue stands. `conditional`: the "
        "idea works only if concrete conditions are met that the team could realistically meet "
        "(state each one, citing issues and numbers); missing data alone is a data gap and an open "
        "question, not a condition. `not_valid`: a blocking issue stands that cannot be fixed. "
        "State every debate expert's final position with the issues and numbers it relies on. "
        "Use only ledger numbers and existing issue ids; add no facts of your own.",
        "decision", Decision, envelope="chair",
    ),
    StepSpec(
        PhaseId.VERDICT, "explain", "chair",
        "The screen found a hard constraint that cannot be met and the critic confirmed it, so code "
        "has fixed the verdict at `not_valid` (given below); you cannot change it. Explain it from "
        "the record: reasons and open questions. Use only ledger numbers, by their ids.",
        "explanation", Explanation, envelope="chair",
    ),
    StepSpec(
        PhaseId.PLAN, "drafts", "expert",
        "Draft your section of the build plan for the idea, from your area only.",
        "section", Section,
    ),
    StepSpec(
        PhaseId.PLAN, "critic_review", "critic",
        "Review every plan section shown below. Open an issue for each gap, unsourced number or "
        "contradiction between sections, naming the agent.",
    ),
    StepSpec(
        PhaseId.PLAN, "revise", "expert",
        "Revise your section to address the open issues about it; mark the ones you fixed `answered`.",
        "section", Section,
    ),
    StepSpec(
        PhaseId.PLAN, "critic_rereview", "critic",
        "Re-review the revised sections shown below. Resolve the issues they fixed; reopen the ones they did not.",
    ),
    StepSpec(
        PhaseId.PLAN, "assemble", "chair",
        "Assemble the plan from the experts' sections: order them, write the summary and the "
        "milestones. Add no facts of your own; use ledger number ids.",
        "plan", PlanOutline, envelope="chair",
    ),
    StepSpec(
        None, ANSWER_STEP, "expert",
        "The chair forwarded you the question below. Answer it from your area, with sourced numbers.",
        "answer", Answer,
    ),
]
STEPS: tuple[StepSpec, ...] = tuple(_STEPS)


def agent_role(agent_id: str) -> AgentRole:
    return "chair" if agent_id == CHAIR_ID else "critic" if agent_id == CRITIC_ID else "expert"


def step_spec(phase: PhaseId, step: str, agent_id: str) -> StepSpec:
    role = agent_role(agent_id)
    for s in STEPS:
        if s.step == step and (s.phase is None or s.phase == phase):
            if s.role == role or (s.step == ANSWER_STEP and role == "critic"):
                return s
    raise KeyError(f"no step {phase}/{step} for a {role} ({agent_id})")


# --- per-step message models and JSON schemas --------------------------------------------------

_SUMMARY = (str, Field(description="Your contribution in two to four sentences."))
_NUMBERS = (list[NumberIn], Field(description="Every number you state, labelled. Empty if none."))
_ASK = (
    str | None,
    Field(description="One question for the chair, only if you cannot do your task well without the answer; else null."),
)
_models: dict[tuple[str, str, str, bool], type[BaseModel]] = {}


def message_model(spec: StepSpec, *, ask: bool = False) -> type[BaseModel]:
    """The reply model for a step. `ask` adds `ask_chair` (experts and the critic only)."""
    ask = ask and spec.envelope == "full"
    key = (str(spec.phase), spec.step, spec.role, ask)
    if key not in _models:
        fields: dict[str, Any] = {"summary": _SUMMARY}
        if spec.envelope in ("full", "chair_numbers"):
            fields["numbers"] = _NUMBERS
        if spec.envelope == "full":
            issue_model = CriticIssueIn if spec.role == "critic" else IssueIn
            fields["claims"] = (list[Claim], Field(description="Your statements, each with the numbers it relies on."))
            fields["issues_opened"] = (list[issue_model], Field(description="New problems you raise. Empty if none."))
            fields["issue_updates"] = (list[IssueUpdate], Field(description="Status changes to existing issues. Empty if none."))
            if ask:
                fields["ask_chair"] = _ASK
        if spec.payload_key:
            fields[spec.payload_key] = (spec.payload, ...)
        name = "Turn_" + "_".join(str(k) for k in key[:3] if k != "None") + ("_ask" if ask else "")
        _models[key] = create_model(name, __config__=ConfigDict(extra="forbid"), **fields)
    return _models[key]


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON schema in the shape strict structured output wants: refs inlined, every
    property required, no additional properties, no titles or defaults."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {**target, **{k: walk(v) for k, v in node.items() if k not in ("$ref", "title", "default")}}
        out = {k: walk(v) for k, v in node.items() if k not in ("title", "default", "properties")}
        if "properties" in node:
            # Field names are data here, not schema keywords: a property called `title` must stay.
            out["properties"] = {name: walk(sub) for name, sub in node["properties"].items()}
        if out.get("type") == "object" and "properties" in out:
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        return out

    return walk(raw)


def with_issue_targets(schema: dict[str, Any], targets: list[str]) -> dict[str, Any]:
    """Limit `issues_opened[].against_agent` in a strict schema to `targets` (or null). The list is
    the roster's experts and the critic, fixed for a run, so the schema stays the same from turn to
    turn and does not disturb prompt caching."""
    issues = schema.get("properties", {}).get("issues_opened")
    if not issues:
        return schema
    field = issues["items"]["properties"].get("against_agent")
    if field is None:
        return schema
    field.pop("type", None)
    field["anyOf"] = [{"type": "string", "enum": sorted(targets)}, {"type": "null"}]
    return schema
