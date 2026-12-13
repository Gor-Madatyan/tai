"""The structured message an agent returns from one turn.

Every turn returns the same envelope (summary, claims, numbers, issues, needs) plus at most one
step-specific payload, chosen by the step (see STEPS). There is one pydantic model per step,
built from the envelope and that step's payload, and a strict JSON schema generated from it
that goes to the model as `ChatRequest.json_schema`.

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
AgentRole = Literal["chair", "critic", "expert"]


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


class IssueIn(_Strict):
    title: str = Field(description="Short name of the problem.")
    detail: str = Field(description="What is wrong and why it matters.")
    severity: Severity = Field(description="blocking: the idea cannot be judged valid while this stands.")
    against_agent: str | None = Field(description="Agent id whose output the issue is about, or null.")

    @model_validator(mode="before")
    @classmethod
    def fill_title(cls, data: Any) -> Any:
        # Safety net: a model may still leave `title` out (it used to be missing from the schema
        # entirely; see strict_json_schema). It only labels the issue, so derive it from the
        # detail instead of failing the turn.
        if isinstance(data, dict) and not data.get("title") and isinstance(data.get("detail"), str):
            first = data["detail"].split(". ")[0].strip()
            data = {**data, "title": first if len(first) <= 80 else first[:77] + "..."}
        return data


class Resolution(_Strict):
    issue_id: str = Field(description="Id of an open issue, e.g. I2.")
    note: str = Field(description="Why it is resolved now.")


class Need(_Strict):
    agent: str = Field(description="Id of the expert or critic who should answer; not `chair` and not yourself.")
    question: str = Field(description="One specific question.")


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


class VoteIn(_Strict):
    label: VerdictLabel
    blocking_issues: list[str] = Field(description="Ids of open blocking issues your vote relies on.")
    reason: str


class Explanation(_Strict):
    reasons: list[Claim] = Field(description="Why the verdict is what it is, each backed by numbers or issues.")
    conditions: list[Claim] = Field(description="What must hold for the idea to work (for conditional); else empty.")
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


class Answer(_Strict):
    request_id: str = Field(description="Id of the request you answer, e.g. R1.")
    text: str = Field(description="The answer. Numbers go in `numbers` and `claims` as usual.")


# --- steps -------------------------------------------------------------------------------------

ANSWER_STEP = "answer"


@dataclass(frozen=True)
class StepSpec:
    phase: PhaseId | None  # None: valid in any phase (answer)
    step: str
    role: AgentRole
    task: str  # what the agent must do in this turn; goes into the user message
    payload_key: str | None = None
    payload: type[BaseModel] | None = None
    needs: bool = True  # whether the agent may ask other agents questions in this step


STEPS: tuple[StepSpec, ...] = (
    StepSpec(
        PhaseId.INTAKE, "normalize", "chair",
        "Turn the idea into a structured English brief. Translate faithfully; do not judge the idea "
        "and add no facts of your own. Every figure the input gives goes into `numbers` with kind "
        "`fact` and source `input`. List contradictions inside the input and the gaps that matter "
        "for judging it. `claims` may stay empty.",
        "brief", Brief, needs=False,
    ),
    StepSpec(
        PhaseId.SCREEN, "checks", "expert",
        "Check the brief against the hard constraints in your area only (for example raw-material "
        "properties or mandatory regulation). Report `fail` only when a constraint certainly cannot "
        "be met with the data given, and cite the evidence; data that is missing is `unknown`, not a fail.",
        "screen_check", ScreenCheck,
    ),
    StepSpec(
        PhaseId.SCREEN, "critic_confirm", "critic",
        "Review every screener that reported `fail` (see the earlier turns). Confirm a fail only if "
        "the cited evidence really shows the constraint cannot be met; reject it if it rests on "
        "missing data, a misread document or an assumption. Give one entry per failing screener.",
        "fail_reviews", None, needs=False,  # payload is list[FailReview]; set below
    ),
    StepSpec(
        PhaseId.DEBATE, "openings", "expert",
        "Give your opening assessment of the idea from your area. Open an issue for every problem "
        "that could make the idea not valid (blocking) or weaker (minor).",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "openings", "critic",
        "Review the experts' openings. Open an issue for each weak assumption, unsourced or "
        "mislabelled number, contradiction between agents, or unsupported conclusion, naming the agent.",
    ),
    StepSpec(
        PhaseId.DEBATE, "rounds", "expert",
        "Respond to the open issues that concern your area or your output: resolve them with "
        "evidence, or explain why they stand. Update your position.",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "rounds", "critic",
        "Review this round. Resolve issues that were answered with evidence; open new ones where needed.",
    ),
    StepSpec(
        PhaseId.DEBATE, "votes", "expert",
        "Vote valid, conditional or not_valid from your area. A not_valid vote must name the open "
        "blocking issues it relies on.",
        "vote", VoteIn, needs=False,
    ),
    StepSpec(
        PhaseId.VERDICT, "explain", "chair",
        "Code has computed the verdict from the votes (given below); you cannot change it. Explain "
        "it from the record: reasons, conditions (for conditional) and open questions. Use only "
        "numbers already in the ledger, by their ids; add no facts of your own.",
        "explanation", Explanation, needs=False,
    ),
    StepSpec(
        PhaseId.PLAN, "drafts", "expert",
        "Draft your section of the build plan for the idea, from your area only.",
        "section", Section,
    ),
    StepSpec(
        PhaseId.PLAN, "critic_review", "critic",
        "Review every plan section. Open an issue for each gap, unsourced number or contradiction "
        "between sections, naming the agent.", needs=False,
    ),
    StepSpec(
        PhaseId.PLAN, "revise", "expert",
        "Revise your section to address the open issues against it, and resolve those you fixed.",
        "section", Section,
    ),
    StepSpec(
        PhaseId.PLAN, "assemble", "chair",
        "Assemble the plan from the experts' sections: order them, write the summary and the "
        "milestones. Add no facts of your own; use ledger number ids.",
        "plan", PlanOutline, needs=False,
    ),
    StepSpec(
        None, ANSWER_STEP, "expert",
        "Another agent asked you the question below. Answer it from your area, with sourced numbers.",
        "answer", Answer, needs=False,
    ),
)


def agent_role(agent_id: str) -> AgentRole:
    return "chair" if agent_id == CHAIR_ID else "critic" if agent_id == CRITIC_ID else "expert"


def step_spec(phase: PhaseId, step: str, agent_id: str) -> StepSpec:
    role = agent_role(agent_id)
    for s in STEPS:
        if s.step == step and (s.phase is None or s.phase == phase):
            if s.role == role or (s.step == ANSWER_STEP and role != "chair"):
                return s
    raise KeyError(f"no step {phase}/{step} for a {role} ({agent_id})")


# --- per-step message models and JSON schemas --------------------------------------------------

_ENVELOPE: dict[str, Any] = {
    "summary": (str, Field(description="Your contribution in two to four sentences.")),
    "claims": (list[Claim], Field(description="Your statements, each with the numbers it relies on.")),
    "numbers": (list[NumberIn], Field(description="Every number you state, labelled. Empty if none.")),
    "issues_opened": (list[IssueIn], Field(description="New problems you raise. Empty if none.")),
    "issues_resolved": (list[Resolution], Field(description="Open issues you can close with evidence. Empty if none.")),
}
_NEEDS = (list[Need], Field(description="Questions for other agents, only if you cannot do your task without the answer. Empty if none."))
_PAYLOAD_OVERRIDES: dict[str, Any] = {"fail_reviews": list[FailReview]}
_models: dict[tuple[str, str, str], type[BaseModel]] = {}


def message_model(spec: StepSpec) -> type[BaseModel]:
    key = (str(spec.phase), spec.step, spec.role)
    if key not in _models:
        fields = dict(_ENVELOPE)
        if spec.needs:
            fields["needs"] = _NEEDS
        if spec.payload_key:
            fields[spec.payload_key] = (_PAYLOAD_OVERRIDES.get(spec.payload_key, spec.payload), ...)
        name = "Turn_" + "_".join(k for k in key if k != "None")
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
