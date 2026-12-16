"""The structured message an agent returns from one turn.

Experts and the critic return the same envelope (summary, claims, numbers, issues opened, issue
updates, and on most steps one question for the chair) plus at most one step-specific payload.
The answers to the chair's final question come after the critic's final review, so their envelope
has no issues: summary, claims and numbers only. The chair adds no facts: its envelope is the summary alone (plus `numbers` at intake, for the
figures the input gives) and its work is in the payload. There is one pydantic model per step
(and per "may ask" flag), and a strict JSON schema generated from it that goes to the model as
`ChatRequest.json_schema`.

Numbers: an agent lists every number it states in `numbers`, under a local id (`n1`, `n2`, ...)
that is unique in its message. Claims and payloads refer to numbers by id: a local id, or the
id of a number already in the run's ledger (`t003.n1`). Code renames local ids to ledger ids
when the turn is applied, so every number in the run has exactly one {value, unit, kind, source}.
"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from tai.orchestrator.phases import (
    CHAIR_ID,
    CRITIC_ID,
    MONEY_ESTIMATES,
    PLAN_FIELDS,
    PhaseId,
    VerdictLabel,
)

NumberKind = Literal["fact", "inference", "assumption", "missing"]
Severity = Literal["blocking", "minor"]
IssueStatus = Literal["open", "answered", "resolved", "data_gap", "infeasible"]
IssueAbout = Literal["idea", "record"]
ChangeType = Literal[
    "new_capability", "lab_test", "pilot_trial", "supplier_quote", "market_data", "regulatory_step", "label_change",
    "redesign", "internal_decision",
]
AgentRole = Literal["chair", "critic", "expert"]
CHAIR_SELF = "chair"  # route target: the chair answers the question itself


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- texts that reach the outputs ----------------------------------------------------------------
#
# A text field that reaches verdict.json, plan.json or brief.md is declared with `text()`. Its rule
# (`Prose`) is written once: `text()` turns it into the description the model sees, and
# `prose_fields` finds every such field in a reply so that tai.run.lint checks it against the same
# rule. A figure in such a text is checked against the `number_ids` (or `number_id`) next to it.


@dataclass(frozen=True)
class Prose:
    """The wording rule of one output text (see tai.run.lint)."""

    max_words: int
    hedges: bool = True  # no "may", "might", "likely" ...
    quantities: bool = True  # every figure is the value of a cited number


def text(what: str, rule: Prose, *, optional: bool = False) -> Any:
    """The type of an output text field: a str (or null, if `optional`), with its description built
    from `rule`."""
    rules = [f"At most {rule.max_words} words. Plain English, no verdict words (valid, not valid, conditional)"]
    if rule.hedges:
        rules.append("no hedging (may, might, likely)")
    rules.append("no issue, number or agent ids in the text: cite them in the id lists")
    tail = ", ".join(rules) + "."
    if rule.quantities:
        tail += " A figure in the text must be the value of a number you cite."
    return Annotated[str | None if optional else str, Field(description=f"{what} {tail}"), rule]


def prose_fields(model: type[BaseModel], data: Any, where: str) -> list[tuple[str, str, Prose, list[str]]]:
    """Every output text in `data` (validated against `model`): (text, where, rule, cited number ids)."""
    out: list[tuple[str, str, Prose, list[str]]] = []
    if not isinstance(data, dict):
        return out
    cited = list(data.get("number_ids") or []) + ([data["number_id"]] if isinstance(data.get("number_id"), str) else [])
    for name, info in model.model_fields.items():
        value = data.get(name)
        rule = next((m for m in info.metadata if isinstance(m, Prose)), None)
        if rule is not None:
            if isinstance(value, str):
                out.append((value, f"{where}.{name}", rule, cited))
            continue
        sub = _submodel(info.annotation)
        if sub is None or value is None:
            continue
        if isinstance(value, list):
            for k, item in enumerate(value):
                out += prose_fields(sub, item, f"{where}.{name}[{k}]")
        else:
            out += prose_fields(sub, value, f"{where}.{name}")
    return out


def _submodel(annotation: Any) -> type[BaseModel] | None:
    """The model inside `X`, `X | None` or `list[X]`, if any."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    if get_origin(annotation) in (list, Union) or type(annotation).__name__ == "UnionType":
        for arg in get_args(annotation):
            if (found := _submodel(arg)) is not None:
                return found
    return None


FINDING, ACTION, STATEMENT = Prose(40), Prose(40), Prose(40)
SUMMARY = Prose(80)
STEP_NAME = Prose(8)
WHAT_HAPPENS, WHY = Prose(30), Prose(30)
CHECK = Prose(25)
NAME = Prose(12, quantities=False)  # names: machines, pack forms (sizes and models are not figures)
CLAIM = Prose(15, hedges=False, quantities=False)  # the label wording itself
CLAIM_NOTE = Prose(20, hedges=False)  # a claim's condition or why ("may exceed cosmetic status" is a fair reason)
GAP = Prose(30)


# --- envelope ----------------------------------------------------------------------------------


class NumberIn(_Strict):
    id: str = Field(description="Local id, unique in this message: n1, n2, ...")
    label: str = Field(description=(
        "What the number measures, e.g. 'Fe2O3 content of our clay'. Name the property and its subject: "
        "'Lead limit for cat litter in Armenia', not 'Applicable mandatory limit' (a limit of what?). Whether "
        "a rule exists is not a number: say it in the issue's text."
    ))
    value: float | None = Field(
        description=(
            "The numeric value; null only when kind is `missing`. A quality that is not a quantity "
            "(a colour, a product form, a text field) is not a number, and neither is a name or whether "
            "something exists, is listed or is acceptable (no '1 market', no '0 standards', no colour "
            "acceptability in 'index points'): state it in your text."
        )
    )
    unit: str = Field(description=(
        "Unit, e.g. '%', 'USD', 't/h', 'USD/t'. A count or ratio names what it counts, in words "
        "('production lines', 'ratio', 'index points'); never '1' or blank. For kind `missing`, the "
        "unit the value would have."
    ))
    kind: NumberKind = Field(
        description=(
            "fact: stated in a provided document or the prompt; inference: derived from other "
            "numbers; assumption: your own estimate, not in the data; missing: needed but not available."
        )
    )
    source: str = Field(
        description=(
            "fact: the file path and the row, id or section it is read from (e.g. "
            "`data/03_equipment/equipment.csv, EQ-0015`), or `prompt` for a figure the prompt gives; inference: "
            "the files or number ids it is worked out from; assumption: what it rests on, or `none`; "
            "missing: where it was looked for, or `none`."
        )
    )
    explanation: str = Field(
        description=(
            "fact: empty; inference: how it is worked out; assumption: why this value was chosen; "
            "missing: which test, quote or data would give it."
        )
    )
    replaces: str | None = Field(None, description=(
        "The ledger id of a number this one corrects (an arithmetic slip, a misread value), in the same "
        "unit; every issue that cites the old number then cites this one. A fact is corrected only by a "
        "fact. null for a new number."
    ))


class Claim(_Strict):
    text: str = Field(description=(
        "One statement. Give a figure as its value and unit, or name what it measures, and put its id in "
        "`number_ids`; never write an id (n1, t003.n1, I2) in the text: the text is read in the agent log."
    ))
    number_ids: list[str] = Field(description="Ids of the numbers this claim relies on (local or ledger ids).")


class CitedClaim(_Strict):
    text: str = Field(description="One statement, backed by the issues and numbers it cites.")
    issue_ids: list[str] = Field(description="Ids of the issues this relies on, e.g. I3. Empty if none.")
    number_ids: list[str] = Field(description="Ledger ids of the numbers this relies on, e.g. t012.n1. Empty if none.")


class _IssueBase(_Strict):
    title: str = Field(description="Short name of the problem.")
    detail: str = Field(
        description=(
            "What is wrong and why it matters. For an idea issue, name the figure or finding itself, "
            "never a ledger, issue or agent id: the detail is printed in the verdict."
        )
    )
    severity: Severity = Field(description="blocking: the idea cannot go ahead unchanged while this stands.")
    about: IssueAbout = Field(
        description=(
            "idea: a problem with the product idea itself (raw material, process, safety, law, market, "
            "cost); record: a problem with how the team recorded something (a miscited, duplicated or "
            "mislabelled number, an unclear wording). Record issues are never blocking and never reach the verdict."
        )
    )
    number_ids: list[str] = Field(description=(
        "Ids of the numbers the issue rests on (local or ledger ids): every figure the detail states, and "
        "the missing number when the issue is a gap in the data. Empty only if it rests on no number."
    ))

    @model_validator(mode="before")
    @classmethod
    def fill_title(cls, data: Any) -> Any:
        # Safety net: a model may still leave `title` out. It only labels the issue, so derive it
        # from the detail instead of failing the turn. Likewise an issue with no `number_ids` key
        # rests on no number (the wording check then asks for the figures its detail states).
        if isinstance(data, dict) and not data.get("title") and isinstance(data.get("detail"), str):
            first = data["detail"].split(". ")[0].strip()
            data = {**data, "title": first if len(first) <= 80 else first[:77] + "..."}
        if isinstance(data, dict) and "number_ids" not in data:
            data = {**data, "number_ids": []}
        return data


class IssueIn(_IssueBase):
    """An issue an expert raises. Experts do not know other agents, so they cannot say whose
    work it concerns; the chair assigns it in its next moderation turn."""


class CriticIssueIn(_IssueBase):
    against_agent: str | None = Field(description="Id of the agent whose output the issue is about, or null.")


class IssueUpdate(_Strict):
    issue_id: str = Field(description="Id of an existing issue, e.g. I2.")
    status: IssueStatus = Field(
        description=(
            "answered: you addressed it with evidence; resolved: the answer is accepted (only the "
            "critic, or whoever opened the issue); data_gap: it cannot be settled with the data "
            "available (cite the `missing` number that would settle it, and say what would give it). A problem "
            "the figures already show (a machine too slow for the volume, a step the line lacks) is not a gap: "
            "it stays open or answered until a change settles it; infeasible: a blocking idea issue that the "
            "cited facts show no change, test or redesign can fix (cite those fact numbers); open: "
            "reopen an answered, data_gap or infeasible issue (critic only)."
        )
    )
    note: str = Field(description="The evidence or the reason.")
    number_ids: list[str] = Field(description=(
        "Numbers the update relies on; for data_gap, the missing numbers; for infeasible, the facts that rule the "
        "idea out. A data_gap or infeasible update adds them to the issue."
    ))


# --- step payloads -----------------------------------------------------------------------------


class Brief(_Strict):
    title: text(
        "A short name for the product, the heading of the one-page brief, without the input's id or file name: "
        "e.g. 'Sulfur-bentonite soil fertilizer'.", NAME,
    )
    product: str = Field(description="What the product is, in plain English.")
    application: str = Field(description="What it is used for and by whom.")
    target_markets: list[str] = Field(description="Countries or regions named in the input; empty if none.")
    scale: str = Field(description="Volumes, line size or budget named in the input, or 'not stated'.")
    requirements: list[str] = Field(description="Product requirements stated in the input (properties, colour, standards...).")
    number_ids: list[str] = Field(description="Ids of the figures given in the input (each one in `numbers`, kind fact, source prompt).")
    questions_asked: list[str] = Field(description="The questions the input asks.")
    contradictions: list[str] = Field(description="Fields of the input that contradict each other.")
    gaps: list[str] = Field(description="Information needed to judge the idea that the input does not give.")
    input_language: str


class ConstraintCheck(_Strict):
    constraint: str = Field(description=(
        "The hard constraint checked, from your own area, as a short title (it becomes the issue's title "
        "when the check fails or is unknown); a constraint of another area is not yours to check."
    ))
    status: Literal["pass", "fail", "unknown"] = Field(
        description=(
            "fail only if the constraint certainly cannot be met, shown by a `fact` or `inference` number "
            "in `number_ids`; missing data is `unknown`, never a fail."
        )
    )
    evidence: str = Field(description="Why, citing the document by name; ledger ids go in `number_ids`, not here. It becomes the issue's detail.")
    number_ids: list[str]
    would_stop_idea: bool = Field(description=(
        "If this constraint turned out not to be met, would that stop the idea? true for a legal, safety or "
        "physical must (a mandatory safety limit, a required certificate, a property the product cannot do "
        "without); false for a specification the company can meet with work it controls (milling to a "
        "size, writing the label), and false for a property the product's use does not depend on (a colour "
        "matters for a white cosmetic, not for a catalyst carrier or a soil additive). An unknown check "
        "becomes a blocking data gap when true, a minor one when false. A fail marked false does not end "
        "the run: it goes to the debate as a blocking issue for the change that meets it."
    ))


class ScreenCheck(_Strict):
    # No overall result: code derives it (any check with status fail fails the screen).
    checks: list[ConstraintCheck] = Field(description="One entry per hard constraint in your area, and none outside it. At least one.")


class FailReview(_Strict):
    agent: str = Field(description="The screener whose fail you review.")
    fixable_by_change: bool = Field(description=(
        "true if a change the company controls would meet the constraint: a different product "
        "specification (a finer grind, another pack, a lower claim), a process step with listed equipment "
        "or equipment it can buy, a label change. false only when what fails is fixed: a property of the "
        "company's raw material that no listed or buyable process changes, a mandatory legal or safety "
        "limit the product cannot meet, or a must-have the brief states that the material cannot reach."
    ))
    confirmed: bool = Field(description=(
        "true if the evidence really shows the constraint cannot be met and `fixable_by_change` is false; "
        "a fail a change can fix is never confirmed (it goes to the debate as a blocking issue)."
    ))
    reason: str


class Duplicate(_Strict):
    keep: str = Field(description=(
        "The issue to keep: the one that states the finding most fully. A failed check's issue is "
        "kept over an unknown one."
    ))
    merge: list[str] = Field(description=(
        "Issues that state the same finding as `keep`, or a part of it, from another expert or turn. "
        "Code closes them as duplicates of `keep` and moves their numbers to it."
    ))
    reason: str = Field(description="What the one finding is, in a sentence.")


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
    number_ids: list[str] = Field(description=(
        "The `missing` numbers that would settle it (ledger ids, or local ids of numbers in this reply). "
        "Unless the issue carries one already, at least one."
    ))

    @model_validator(mode="before")
    @classmethod
    def fill_numbers(cls, data: Any) -> Any:
        if isinstance(data, dict) and "number_ids" not in data:
            data = {**data, "number_ids": []}
        return data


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
    reasons: list[CitedClaim] = Field(
        description=(
            "Why, each backed by idea issues or numbers. It is printed in the verdict: cite no record "
            "issue, and keep ids in `issue_ids` and `number_ids`, never in the text."
        )
    )


class FinalQuestion(_Strict):
    question: str | None = Field(description="One question for every debate expert before you decide, or null to ask none.")


class FinalAnswer(_Strict):
    text: str = Field(description="Your answer to the chair's final question.")
    leaning: VerdictLabel = Field(description="Where you stand now, from your area only.")


class Reason(_Strict):
    finding: text("What the record shows.", FINDING)
    issue_ids: list[str] = Field(description="The issues this finding is about; an issue belongs to one reason only.")
    number_ids: list[str] = Field(description=(
        "Ledger ids of the numbers it relies on, each figure or gap once: when several ids record the "
        "same figure (or the same missing value), cite only the earliest."
    ))
    # Each issue belongs to one reason: code rejects an issue cited by two (see RunState._reason_errors).


class Change(_Strict):
    type: ChangeType = Field(
        description=(
            "new_capability: a process, machine, plant or qualification the company does not have today "
            "and must add (e.g. a calcination step, a wet-chemistry line, an automotive approval); "
            "lab_test: a laboratory test; pilot_trial: a processing or production trial; "
            "supplier_quote: a price or specification from a supplier; market_data: prices, volumes "
            "or demand to collect; regulatory_step: a certificate, registration or legal check; "
            "label_change: a change to the label or claims; redesign: a change to the product or "
            "process; internal_decision: a figure or choice the company itself must fix (target "
            "volume, price, budget). One kind of work per change: a supplier quote, a lab test and a "
            "market survey are three changes, each with the issues and numbers it settles."
        )
    )
    action: text("What to do, as one instruction.", ACTION)
    issue_ids: list[str] = Field(description="The issues this change settles (at least one).")
    number_ids: list[str] = Field(description="Ledger ids of the numbers it would establish or relies on.")


class StancePosition(_Strict):
    agent: str = Field(description="Id of a debate expert.")
    stance: VerdictLabel = Field(description="The label this expert's final answer leans to.")
    statement: text("Its final position.", STATEMENT)
    number_ids: list[str] = Field(description=(
        "Ledger ids of the numbers its position rests on that the reasons do not cite already; the issues "
        "are listed under the reasons, so a position names none."
    ))


class Decision(_Strict):
    reasons: list[Reason] = Field(description=(
        "Why the verdict is what it is; together they cover every issue listed for reasons. One topic per "
        "reason (raw material, process, law, market, money): two unrelated findings are two reasons."
    ))
    changes: list[Change] = Field(
        description="Only when the label is valid_with_changes (else empty): together they cover every standing blocking issue."
    )
    positions: list[StancePosition] = Field(description="One for every debate expert listed in the task.")


class Explanation(_Strict):
    reasons: list[Reason] = Field(description="Why the idea fails, each citing the issues and numbers it relies on.")


# --- plan fields (one model per field; a planner's section holds the fields it owns) -----------


class ProcessStep(_Strict):
    step: text("Name of the step.", STEP_NAME)
    what_happens: text("What happens in it.", WHAT_HAPPENS)
    machine_type: text("The type of machine, e.g. 'Raymond mill', or 'none'.", NAME)
    number_ids: list[str] = Field(description="Numbers this step relies on (temperatures, sizes, rates).")


class EquipmentItem(_Strict):
    name: text("The machine, as the data names it, or a generic type.", NAME)
    data_id: str | None = Field(description="Its id in the data (e.g. EQ-0015, PL-0001), or null if it is not in the data.")
    number_id: str = Field(description="The number for its capacity (kind missing when unknown).")


class CapacityTarget(_Strict):
    number_id: str = Field(description=(
        "The target output per day, month or year (unit e.g. 't/day', 't/year'), never missing. It is the plan's "
        "choice, not a machine's rate: a `fact` only when the prompt or an attached file gives it; else an `inference` from a line's "
        "rate (say the hours and the utilisation) or a labelled `assumption`."
    ))
    why: text("Why this target.", WHY)


class QualityCheck(_Strict):
    check: text("What is tested.", CHECK)
    stage: Literal["raw_material", "in_process", "finished_product"]
    number_ids: list[str] = Field(description="Limits or results it relies on.")


class PackagingFormat(_Strict):
    form: text("The pack form only, e.g. 'zip doy-pack', 'PP bag 25 kg'. Open questions go in issues, not here.", NAME)
    number_id: str = Field(description="The number for the pack size.")


class AllowedClaim(_Strict):
    claim: text("The wording the label may use.", CLAIM)
    condition: text(
        "What must be true before the label may use it (a test passed, a document obtained); null if nothing.", CLAIM_NOTE,
        optional=True,
    )
    number_ids: list[str] = Field(description="Numbers the claim or its condition rests on. Empty if none.")


class AvoidedClaim(_Strict):
    claim: text("The wording the label must not use.", CLAIM)
    why: text("Why not.", CLAIM_NOTE)
    number_ids: list[str] = Field(description="Numbers the reason rests on. Empty if none.")


class Claims(_Strict):
    allowed_claims: list[AllowedClaim] = Field(description="Claims the label may make, each with its condition.")
    claims_to_avoid: list[AvoidedClaim] = Field(description="Claims the label must not make, each with why.")


class CompetitorPrices(_Strict):
    number_ids: list[str] = Field(
        description="Competitor prices read from rows of the data: `fact` numbers only, one per product. Empty if the data has none that compares."
    )
    gap: text(
        "When `number_ids` is empty: which comparable competitor price the data lacks and what would give it; null when prices are listed.", GAP,
        optional=True,
    )


class NumberRef(_Strict):
    number_id: str = Field(description="The number for this field (kind missing when it cannot be known yet).")


PLAN_FIELD_MODELS: dict[str, tuple[Any, str]] = {
    "process_steps": (list[ProcessStep], "The process steps, in order."),
    "equipment": (list[EquipmentItem], "The machines the process needs, with their capacity."),
    "capacity_target": (CapacityTarget, "How much to make per day or per year, and why."),
    "quality_checks": (list[QualityCheck], "Tests on the raw material, in process and on the finished product."),
    "packaging_format": (PackagingFormat, "The pack form and pack size."),
    "claims": (Claims, "What the label may claim and must avoid."),
    "price_per_unit": (NumberRef, (
        "The producer's selling price per unit, ex-works: what the producer is paid, not the shelf "
        "price (per pack or per kg; say which in the unit). Set against shelf prices, allow for the "
        "trade margin and say so in the explanation. It is the plan's choice: a `fact` only when the prompt "
        "or an attached file gives it, else an `inference` from the prices it is set against or a labelled `assumption`."
    )),
    "competitor_prices": (CompetitorPrices, "Competitor prices from the data, or the gap when there are none."),
    "sales_volume": (NumberRef, (
        "How many units the plan expects to sell per year (or month): the demand, not the line's "
        "capacity. Count it in the unit the price is per ('bags/year' for a price per bag, 't/year' for "
        "one per kg or t). It rests on demand: the prompt or an attached file (then a `fact`), market "
        "data in the documents (an `inference`: a share of a market size, the buyers named), or a "
        "labelled `assumption` that says what it assumes about buyers. Never work it out from the "
        "capacity target (that assumes every unit made is sold); say in the explanation how it compares "
        "with the capacity."
    )),
    "cost_per_unit": (NumberRef, (
        "The full cost per unit at the sales volume, in the same unit and currency as the price: materials, "
        "energy, labour, packaging, and the yearly fixed costs (overheads, maintenance, selling) spread "
        "over the sales volume."
    )),
    "capex": (NumberRef, (
        "The investment the line needs, in the price's currency: an estimate of what its equipment and works cost, built from them. "
        "Never set it from the budget or limit the manager gives; compare it with that limit in the explanation, "
        "and raise an issue when it is over."
    )),
}
# The payback is no field: code works it out from the price, cost, sales volume and CAPEX
# (tai.run.money.payback).
assert tuple(PLAN_FIELD_MODELS) == PLAN_FIELDS


class PlanOutline(_Strict):
    summary: text("The plan.", SUMMARY)
    number_ids: list[str] = Field(description="Ledger ids of the numbers the summary states.")


_sections: dict[tuple[str, ...], type[BaseModel]] = {}


def section_model(fields: tuple[str, ...]) -> type[BaseModel]:
    """A planner's section: exactly the plan fields it owns."""
    if fields not in _sections:
        spec = {f: (PLAN_FIELD_MODELS[f][0], Field(description=PLAN_FIELD_MODELS[f][1])) for f in fields}
        _sections[fields] = create_model("Section_" + "_".join(fields), __config__=ConfigDict(extra="forbid"), **spec)
    return _sections[fields]


# --- steps -------------------------------------------------------------------------------------

ANSWER_STEP = "answer"
MODERATE_STEP = "moderate"
OPEN_STEP = "open"

# Envelope kinds: "full" (experts and the critic), "no_issues" (summary, claims and numbers: the
# final answers, which come after the critic's final review), "chair" (summary only),
# "chair_numbers" (summary and numbers: intake, where the chair records the figures the input gives).
Envelope = Literal["full", "no_issues", "chair", "chair_numbers"]
# Said in every plan step: the verdict is set, so the issues behind it stay as they were.
_PLAN_SCOPE = (
    " Issues from before the plan are settled: cite them as evidence, but do not change their "
    "status; only issues opened in the plan can change."
)
# Said in the plan critic's reviews (bench 1512i: P08's plan review opened again a perlite-grinding
# gap the debate had recorded, in other words).
_PLAN_REPEATS = (
    " A plan section that rests on a finding still standing from before the plan (listed below) "
    "does not get a new issue for it: that finding is recorded; open issues only for what the plan "
    "itself adds (a figure, step or choice of its sections). When an issue opened in the plan "
    "states the same finding as another listed issue (the same missing figure, test, step or "
    "quote, in other words), list it in `duplicates` under `merge`, keeping the earlier issue; "
    "merge only issues opened in the plan, and leave `duplicates` empty if none repeat."
)
# Said where a section is judged or revised. P01 (13.12): the critic read a null competitor-price
# `gap` as "no gap" while the own price was missing, and the planner dropped four real prices.
_PRICE_FIELDS = (
    " `competitor_prices` lists other products' prices from the data; the firm's own price is "
    "`price_per_unit`, a producer (ex-works) price, not a shelf price. Its `gap` is null whenever prices "
    "are listed, and says nothing about the own price."
)


@dataclass(frozen=True)
class StepSpec:
    phase: PhaseId | None  # None: valid in any phase (answer, moderate, open)
    step: str
    role: AgentRole
    task: str  # what the agent must do in this turn; goes into the user message
    payload_key: str | None = None
    payload: Any = None  # a model class, or a list[...] of one
    envelope: Envelope = "full"
    more: tuple[tuple[str, Any], ...] = ()  # further payload fields: (key, model or list[...])


_STEPS: list[StepSpec] = [
    StepSpec(
        PhaseId.INTAKE, "normalize", "chair",
        "Turn the prompt into a structured English brief. Translate faithfully; do not judge the idea "
        "and add no facts of your own. Every figure the prompt gives goes into `numbers` with kind "
        "`fact` and source `prompt`. List contradictions "
        "inside the input and the gaps that matter for judging it.",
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
        "properties or mandatory regulation), one entry per constraint. Mark a check `fail` only when "
        "the constraint certainly cannot be met with the data given, and cite the `fact` or `inference` "
        "number that shows it; data that is missing is `unknown`, not a fail. Code fails the screen "
        "if any check fails. Report findings in your area only: a constraint that belongs to another "
        "area (a colour or a mineral property for regulation, a standard for raw material) is checked "
        "by the expert who owns it, so leave it out of your checks, even when it plainly fails. One "
        "check per constraint: when a constraint fails on stated facts, add no second check for "
        "measuring the same property (a colour that fails needs no separate whiteness check). Code "
        "opens one issue for every check that fails (blocking) or is unknown (a data gap), so each "
        "finding is recorded once; you open no issues in this step.",
        "screen_check", ScreenCheck, envelope="no_issues",
    ),
    StepSpec(
        PhaseId.SCREEN, "critic_review", "critic",
        "Review the screen checks shown below. For every screener that reported `fail` give one entry in "
        "`fail_reviews`: confirm it only if the cited evidence really shows the constraint cannot "
        "be met and no change the company controls would meet it (`fixable_by_change` false); reject "
        "it if it rests on missing data, a misread document or an assumption, if a change would meet "
        "it (a gap between the product's own specification and a standard is met by changing the "
        "specification, when the listed or buyable equipment can make it), or if the constraint lies "
        "outside the screener's area (each screener checks its own area only). A rejected fail stays "
        "a blocking issue for the debate. "
        "`fail_reviews` stays empty if nobody failed. The failed and unknown checks are issues "
        "already (listed below), so do not open them again. Screeners do not see each other, so two "
        "may record one finding from their own areas (the same property, limit or missing "
        "measurement): list each such set in `duplicates`, keeping the issue that states it most "
        "fully (a failed check's over an unknown one); merge only issues from the list below, and "
        "leave `duplicates` empty if none repeat. Open issues for the debate where a check that "
        "passed looks weak, naming the agent.",
        "fail_reviews", list[FailReview], more=(("duplicates", list[Duplicate]),),
    ),
    StepSpec(
        PhaseId.DEBATE, "openings", "expert",
        "Give your opening assessment of the idea from your area only, keeping to the points that "
        "decide it. Open an issue for each problem in the idea that would stop it going ahead "
        "unchanged (blocking) or weaken it (minor): at most five, merging related problems into one.",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "rounds", "expert",
        "Respond to what the chair passed on to you: address the issues that concern your area "
        "with evidence (mark them `answered`, `data_gap` if only missing data could settle them, or "
        "`infeasible` if cited facts show no change can fix them), raise new ones if needed, and "
        "update your position.",
        "position", Position,
    ),
    StepSpec(
        PhaseId.DEBATE, "review", "critic",
        "Review the turns shown below. Open an issue for each weak assumption, unsourced or mislabelled "
        "number, contradiction between agents or unsupported conclusion, naming the agent; a problem "
        "with the record itself (a miscited or duplicated number, a wrong kind) is `about: record`. "
        "Mark issues `resolved` when the answer holds, reopen (`open`) answered ones that do not, and "
        "reopen an `infeasible` one unless its cited facts really rule the idea out.",
    ),
    StepSpec(
        PhaseId.VERDICT, "critic_final", "critic",
        "The debate is over. Update the issue statuses one last time: settle every `answered` "
        "issue (`resolved` if the answer holds, else `open`), mark data gaps, and keep an "
        "`infeasible` issue only if its cited facts show that no change, test or redesign can fix "
        "it (else reopen it). Code sets the verdict from these statuses: an `infeasible` blocking "
        "issue makes it not_valid, any other blocking issue still standing makes it "
        "valid_with_changes. Experts who do not see each other's reasoning may record one finding as "
        "several issues (the same missing market, figure, test or quote): list each such set in "
        "`duplicates`, keeping the issue that states it most fully; merge only the standing idea issues "
        "listed below, and leave `duplicates` empty if none repeat. Then give your final opinion: the "
        "label you recommend and at least one reason.",
        "final_opinion", FinalOpinion, more=(("duplicates", list[Duplicate]),),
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
        "Answer the chair's final question from your area, and say where you stand now. The issue "
        "review is over, so this turn opens and updates no issues.",
        "final_answer", FinalAnswer, envelope="no_issues",
    ),
    StepSpec(
        PhaseId.VERDICT, "decide", "chair",
        "Write the verdict from the record. Code has set the label from the issue list (given below); "
        "you cannot change it, and no text may name it. `reasons`: short findings, together citing "
        "every issue listed for reasons. `changes` (only for valid_with_changes, else empty): what the "
        "company must do, one typed action each, together citing every standing blocking issue; a "
        "missing test, quote or figure that decides an issue is a change of that type, and a process, "
        "machine or qualification the company lacks is a `new_capability`. `positions`: "
        "every debate expert's final position and the label it leans to. Use only ledger numbers and "
        "issue ids; add no facts of your own.",
        "decision", Decision, envelope="chair",
    ),
    StepSpec(
        PhaseId.VERDICT, "explain", "chair",
        "The screen found a hard constraint that cannot be met and the critic confirmed it, so code "
        "has set the verdict (given below); you cannot change it, and no text may name it. Write the "
        "reasons from the record: short findings, each citing the issues and numbers it relies on (a "
        "finding that rests on no figure cites its issue only; the one that rules the idea out cites "
        "its figure). Together the "
        "reasons cite every issue listed below as ruling the idea out; one finding per reason, and "
        "each issue in one reason only. A reason about what is not known cites no issue that rules "
        "the idea out. Use only ledger numbers and issue ids.",
        "explanation", Explanation, envelope="chair",
    ),
    StepSpec(
        PhaseId.PLAN, "drafts", "expert",
        "Fill the plan fields you own (the fields of `section`), from your area only. Every figure "
        "is a labelled number. A figure the data does not give (capacity target, pack size) may be "
        "a labelled `assumption`: why this value, and in `source` the numbers it rests on. Work a "
        "figure out from other numbers as an `inference` where you can. " + MONEY_ESTIMATES + " A "
        "test result is never an assumption; any other figure with no defensible basis is "
        "`missing`, with what would give it." + _PLAN_SCOPE,
        "section", None,
    ),
    StepSpec(
        PhaseId.PLAN, "critic_review", "critic",
        "Review every plan section shown below. Open an issue for each gap, unsourced number or "
        "contradiction between sections, naming the agent." + _PLAN_REPEATS + _PLAN_SCOPE + _PRICE_FIELDS + " " + MONEY_ESTIMATES,
        more=(("duplicates", list[Duplicate]),),
    ),
    StepSpec(
        PhaseId.PLAN, "revise", "expert",
        "Revise your plan fields to address the open issues about them; mark the ones you fixed `answered`."
        + _PLAN_SCOPE + _PRICE_FIELDS + " " + MONEY_ESTIMATES,
        "section", None,
    ),
    StepSpec(
        PhaseId.PLAN, "critic_rereview", "critic",
        "Re-review the revised sections shown below. Resolve the issues they fixed; reopen the ones they did not."
        + _PLAN_REPEATS + _PLAN_SCOPE + _PRICE_FIELDS + " " + MONEY_ESTIMATES,
        more=(("duplicates", list[Duplicate]),),
    ),
    StepSpec(
        PhaseId.PLAN, "assemble", "chair",
        "Write the plan summary from the planners' fields: what is made, on which line, at what "
        "target, and what must happen first. Code assembles plan.json from the fields. Add no facts "
        "of your own; cite the numbers the summary states.",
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
_models: dict[tuple[str, str, str, bool, tuple[str, ...]], type[BaseModel]] = {}


def message_model(spec: StepSpec, *, ask: bool = False, plan_fields: tuple[str, ...] = ()) -> type[BaseModel]:
    """The reply model for a step. `ask` adds `ask_chair` (experts and the critic only).
    `plan_fields`: for a plan section (drafts, revise), the plan fields the agent owns."""
    ask = ask and spec.envelope == "full"
    if spec.payload_key == "section" and not plan_fields:
        raise KeyError(f"step {spec.step} needs the plan fields the agent owns")
    key = (str(spec.phase), spec.step, spec.role, ask, plan_fields)
    if key not in _models:
        fields: dict[str, Any] = {"summary": _SUMMARY}
        if spec.envelope in ("full", "no_issues", "chair_numbers"):
            fields["numbers"] = _NUMBERS
        if spec.envelope in ("full", "no_issues"):
            fields["claims"] = (list[Claim], Field(description="Your statements, each with the numbers it relies on."))
        if spec.envelope == "full":
            issue_model = CriticIssueIn if spec.role == "critic" else IssueIn
            fields["issues_opened"] = (list[issue_model], Field(description="New problems you raise. Empty if none."))
            fields["issue_updates"] = (list[IssueUpdate], Field(description="Status changes to existing issues. Empty if none."))
            if ask:
                fields["ask_chair"] = _ASK
        if spec.payload_key:
            payload = section_model(plan_fields) if spec.payload_key == "section" else spec.payload
            fields[spec.payload_key] = (payload, ...)
        for k, p in spec.more:
            fields[k] = (p, ...)
        name = "Turn_" + "_".join(str(k) for k in key[:3] if k != "None") + ("_ask" if ask else "")
        if plan_fields:
            name += "_" + "_".join(plan_fields)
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
