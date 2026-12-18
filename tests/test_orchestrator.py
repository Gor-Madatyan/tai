"""Offline checks of the sequential, chair-led orchestrator with a scripted fake provider (no API calls).

The fake builds a minimal valid reply from the step's JSON schema, then a scenario function edits
it per (phase, step, agent). The fake also records every request, so the tests can check the
speaking order, that no two turns overlap, and that every agent's pool only grows.
Run with: uv run pytest
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pytest

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import ROSTER_CONTRACT, AgentSpec, Roster
from tai.inference import (
    ChatModel,
    ChatRequest,
    ChatResponse,
    ChoiceRequest,
    ChoiceResult,
    DecisionModel,
    InferenceProvider,
    Role,
    Usage,
)
from tai.orchestrator.phases import PLAN_FIELDS, PhaseId, PhaseSettings
from tai.run import Router, RunFailed, RunState, run_idea
from tai.run.outputs import BareNumberError, check_no_bare_numbers
from tai.run.schema import (
    message_model,
    step_spec,
    strict_json_schema,
    with_issue_targets,
)
from tai.run.state import Issue, LedgerNumber, TurnRecord, TurnRules

Scenario = Callable[[str, str, str, str, dict[str, Any]], Any]
S, D, V, P = PhaseId.SCREEN, PhaseId.DEBATE, PhaseId.VERDICT, PhaseId.PLAN
EXPERTS = ("raw_material", "regulatory", "market_pricing", "unit_economics")
OWNERS = {
    "process_steps": "raw_material", "equipment": "raw_material", "capacity_target": "raw_material",
    "quality_checks": "raw_material", "packaging_format": "market_pricing", "claims": "market_pricing",
    "price_per_unit": "market_pricing", "competitor_prices": "market_pricing", "cost_per_unit": "unit_economics",
    "capex": "unit_economics", "sales_volume": "market_pricing",
}


def minimal(schema: dict[str, Any]) -> Any:
    if "anyOf" in schema:
        options = schema["anyOf"]
        return None if {"type": "null"} in options else minimal(options[0])
    match schema.get("type"):
        case "object":
            return {k: minimal(v) for k, v in schema["properties"].items()}
        case "array":
            return []
        case "string":
            return schema["enum"][0] if "enum" in schema else "text"
        case "boolean":
            return True
        case "number" | "integer":
            return 1
    raise AssertionError(f"unhandled schema {schema}")


CUT_OFF = object()  # scenario return value: a reply cut off at max_tokens with no text


@dataclass
class Call:
    phase: str
    step: str
    agent: str
    messages: list[tuple[str, str]]
    retry: bool  # the request carries a rejected reply (a temporary copy of the pool)
    max_tokens: int | None = None
    timeout: float | None = None
    effort: str | None = None
    reasoning_cap: int | None = None


@dataclass
class Recorder:
    calls: list[Call] = field(default_factory=list)
    active: int = 0
    max_active: int = 0
    running: list[tuple[str, str]] = field(default_factory=list)
    overlapped: set[tuple[str, str]] = field(default_factory=set)  # (phase, step) of calls that ran concurrently


class FakeModel(ChatModel):
    def __init__(self, scenario: Scenario, rec: Recorder) -> None:
        super().__init__("fake/model")
        self.scenario, self.rec = scenario, rec

    async def complete(self, request: ChatRequest) -> ChatResponse:
        turn = next(m.content for m in reversed(request.messages) if m.role == Role.USER and m.content.startswith("# Turn"))
        phase, step, agent = re.match(r"# Turn t\d+: phase `(\w+)`, step `(\w+)`\. You are `(\w+)`", turn).groups()
        retry = request.messages[-1].content.startswith("Your reply was rejected")
        self.rec.calls.append(
            Call(phase, step, agent, [(m.role.value, m.content) for m in request.messages], retry, request.max_tokens, request.timeout,
                 request.reasoning_effort, request.reasoning_max_tokens)
        )
        self.rec.active += 1
        self.rec.max_active = max(self.rec.max_active, self.rec.active)
        if self.rec.running:
            self.rec.overlapped |= {*self.rec.running, (phase, step)}
        self.rec.running.append((phase, step))
        await asyncio.sleep(0)  # let concurrent turns interleave, if any run concurrently
        self.rec.running.remove((phase, step))
        self.rec.active -= 1
        reply = minimal(request.json_schema.schema)
        common(phase, step, agent, turn, reply)
        out = self.scenario(phase, step, agent, turn if not retry else turn + "\n#RETRY", reply)
        if out is CUT_OFF:  # the model spent the whole budget reasoning and wrote no text
            return ChatResponse(content="", model="fake/model", finish_reason="length", usage=Usage(10, 10, 0.0),
                                reasoning="Let me think. " * 3 + "Going round in circles.")
        content = out if isinstance(out, str) else json.dumps(reply)
        return ChatResponse(content=content, model="fake/model", finish_reason="stop", usage=Usage(10, 10, 0.0, cached_tokens=4))


class FakeDecider(DecisionModel):
    def __init__(self, pick: Callable[[ChoiceRequest], tuple[str, float]] | None) -> None:
        super().__init__("fake/decider")
        self.pick, self.requests = pick, []

    async def choose(self, request: ChoiceRequest) -> ChoiceResult:
        self.requests.append(request)
        if self.pick is None:
            raise RuntimeError("decider down")
        choice, p = self.pick(request)
        rest = {k: (1 - p) / (len(request.options) - 1) for k in request.options if k != choice}
        return ChoiceResult(choice=choice, probabilities={choice: p, **rest}, confidence=p, model="fake/decider")


class FakeProvider(InferenceProvider):
    name = "fake"

    def __init__(self, scenario: Scenario, pick: Callable[[ChoiceRequest], tuple[str, float]] | None = None) -> None:
        self.scenario, self.rec = scenario, Recorder()
        self.decider = FakeDecider(pick)

    def chat_model(self, model_id: str) -> ChatModel:
        return FakeModel(self.scenario, self.rec)

    def decision_model(self, model_id: str) -> DecisionModel:
        return self.decider


def agent(id: str, phases: list[PhaseId]) -> AgentSpec:
    return AgentSpec(
        id=id, name=id, role=f"{id} role", model="fake/model", model_rationale="-", max_tokens=1000,
        reasoning_effort="low", system_prompt=f"You are the {id.replace('_', ' ')} specialist.", phases=phases,
    )


ROSTER = Roster(
    contract=ROSTER_CONTRACT,
    creator_model="fake",
    team_rationale="-",
    agents=[
        agent("chair", [PhaseId.INTAKE, S, D, V, P]),
        agent("critic", [S, D, V, P]),
        agent("raw_material", [S, D, P]),
        agent("regulatory", [S, D]),
        agent("market_pricing", [D, P]),
        agent("unit_economics", [D, P]),
    ],
    # Not roster order, so the tests see that the creator's order is followed.
    order={
        S: ["regulatory", "raw_material"],
        D: ["raw_material", "market_pricing", "unit_economics", "regulatory"],
        P: ["unit_economics", "raw_material", "market_pricing"],
    },
)


def make_pack(**settings: Any) -> Pack:
    settings.setdefault("plan", {}).setdefault("owners", OWNERS)
    return Pack(
        pack_id="sha256:test", name="test", files={"data/notes.md": "Our clay is grey."},
        phases=PhaseSettings.model_validate(settings), roster=ROSTER,
    )


def number(id: str, value: float, label: str = "Fe2O3 content") -> dict[str, Any]:
    return {"id": id, "label": label, "value": value, "unit": "%", "kind": "fact", "source": "data/notes.md", "explanation": ""}


def _set_number_refs(node: Any, ref: str) -> None:
    """Point every single-number field of a plan section at `ref`."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "number_id":
                node[k] = ref
            else:
                _set_number_refs(v, ref)
    elif isinstance(node, list):
        for x in node:
            _set_number_refs(x, ref)


def run(scenario: Scenario, tmp_path: Path, *, pick=None, router: bool = True, **settings: Any) -> tuple[RunState, FakeProvider]:
    provider = FakeProvider(scenario, pick)
    state = RunState(run_id="test", pack_id="sha256:test", idea="a white clay mask", idea_source="text")
    r = Router(provider, "fake/decider", 0.6) if router else None
    asyncio.run(run_idea(provider, make_pack(**settings), state, tmp_path, router=r))
    return state, provider


def ids_in(text: str, line_start: str) -> list[str]:
    line = next(line for line in text.splitlines() if line.startswith(line_start))
    return re.findall(r"`(\w+)`", line.split(line_start, 1)[1].split(".", 1)[0])


def common(phase: str, step: str, agent: str, user: str, r: dict[str, Any]) -> None:
    """Edits every scenario needs to pass the checks: openings for every member, a route when one
    is waiting, a position per debater, answers naming their question, the plan's section order."""
    if step == "open":
        members = ids_in(user, "Members of this phase who get an opening:")
        r["phase_opening"]["openings"] = [{"agent": a, "text": f"Welcome to {phase}.", "issue_ids": [], "number_ids": []} for a in members]
    if step == "moderate" and "is waiting for a route" in user:
        line = next(x for x in user.splitlines() if "is waiting for a route" in x)
        targets = re.findall(r"`(\w+)`", line.split("Set `route.to` to one of", 1)[1].split(", or", 1)[0])
        r["moderation"]["route"] = {"to": targets[0], "answer": None}
    if step == "answer":
        r["answer"]["question_id"] = re.search(r"## Question (Q\d+)", user).group(1)
    if step == "critic_final" and not r["final_opinion"]["reasons"]:
        r["final_opinion"]["reasons"] = [{"text": "The record holds for the label.", "issue_ids": [], "number_ids": []}]
    if step == "decide":
        must = _issue_list(user, "Issues your reasons must cite, together:")
        r["decision"]["reasons"] = [{"finding": "The record shows a gap.", "issue_ids": must, "number_ids": [next(iter(_ledger(user)), "t001.n1")]}]
        changes = _issue_list(user, "Standing blocking issues your changes must cite, together:")
        r["decision"]["changes"] = [{"type": "lab_test", "action": "Run the test.", "issue_ids": changes, "number_ids": []}] if changes else []
        r["decision"]["positions"] = [
            {"agent": a, "stance": "valid_with_changes", "statement": "Holds with the tests.", "number_ids": []}
            for a in ids_in(user, "Debate experts (give one position for each):")
        ]
    if step in ("drafts", "revise"):
        r["numbers"] = [number("p1", 1.0, f"{agent} plan figure")]
        _set_number_refs(r["section"], "p1")
        # The target and the price are the plan's choice: worked out from a figure, never read off it.
        if "capacity_target" in r["section"]:
            r["numbers"].append({"id": "p2", "label": "output target", "value": 8.0, "unit": "t/day", "kind": "inference",
                                 "source": "p1", "explanation": "the line's rate, 8 h a day"})
            r["section"]["capacity_target"]["number_id"] = "p2"
        if "price_per_unit" in r["section"]:
            r["numbers"].append({"id": "p3", "label": "ex-works price", "value": 2.0, "unit": "USD/kg", "kind": "inference",
                                 "source": "p1", "explanation": "shelf price less the trade margin"})
            r["section"]["price_per_unit"]["number_id"] = "p3"
        # The money chain fits together, so code works the payback out (tai.run.money).
        if "sales_volume" in r["section"]:
            r["numbers"].append({"id": "p5", "label": "units sold a year", "value": 100.0, "unit": "t/year", "kind": "assumption",
                                 "source": "general industry knowledge, not in the data", "explanation": "two regional buyers"})
            r["section"]["sales_volume"]["number_id"] = "p5"
        if "cost_per_unit" in r["section"]:
            r["numbers"].append({"id": "p4", "label": "full cost", "value": 1.5, "unit": "USD/kg", "kind": "inference",
                                 "source": "p1", "explanation": "materials, energy and labour"})
            r["section"]["cost_per_unit"]["number_id"] = "p4"
        if "capex" in r["section"]:
            capex = 50000.0 if step == "drafts" else 40000.0
            r["numbers"].append({"id": "p6", "label": "line investment", "value": capex, "unit": "USD", "kind": "assumption",
                                 "source": "general industry knowledge, not in the data", "explanation": "mill and packer"})
            r["section"]["capex"]["number_id"] = "p6"
        if "competitor_prices" in r["section"]:
            r["section"]["competitor_prices"]["gap"] = "No comparable retail price in the data."
    if step == "normalize":
        r["numbers"] = [number("n1", 2.0, "budget")]
        r["brief"]["number_ids"] = ["n1"]
    if step == "checks":
        r["screen_check"]["checks"] = [{"constraint": "colour", "status": "pass", "evidence": "ok", "number_ids": [], "would_stop_idea": True}]


def _ledger(text: str) -> list[str]:
    return re.findall(r"\bt\d{3}\.n\d+\b", text)


def _issue_list(text: str, line_start: str) -> list[str]:
    line = next((x for x in text.splitlines() if x.startswith(line_start)), "")
    return re.findall(r"\bI\d+\b", line)


def first_attempts(provider: FakeProvider, agent: str | None = None) -> list[Call]:
    return [c for c in provider.rec.calls if not c.retry and (agent is None or c.agent == agent)]


# --- screen fail (idea C) ---------------------------------------------------------------------


def screen_fail(phase, step, agent, user, r):
    if step == "checks" and agent == "raw_material":
        whiteness = {**number("n2", None, "Whiteness"), "kind": "missing", "explanation": "a whiteness test"}
        eu = {**number("n3", 0, "EU cosmetics standards listed"), "kind": "inference", "explanation": "counted the rows"}
        metals = {**number("n4", None, "Heavy metals content"), "kind": "missing", "unit": "mg/kg", "explanation": "a metals test"}
        r["numbers"] = [number("n1", 4.5), whiteness, eu, metals]
        r["screen_check"] = {"checks": [
            {"constraint": "snow-white colour", "status": "fail", "evidence": "Fe2O3 too high", "number_ids": ["n1"], "would_stop_idea": True},
            {"constraint": "whiteness measured", "status": "unknown", "evidence": "no lab data", "number_ids": ["n2"], "would_stop_idea": False},
            {"constraint": "heavy metals limit", "status": "unknown", "evidence": "no lab data", "number_ids": ["n4"], "would_stop_idea": True},
            {"constraint": "mineralogy", "status": "pass", "evidence": "montmorillonite", "number_ids": [], "would_stop_idea": True}]}
    if step == "critic_review" and phase == "screen":
        r["fail_reviews"] = [{"agent": "raw_material", "fixable_by_change": False, "confirmed": True, "reason": "Fe2O3 rules out white"}]
    if step == "explain":
        ledger = re.search(r"- (t\d{3}\.n1): Fe2O3", user).group(1)
        missing = re.search(r"- (t\d{3}\.n2): Whiteness", user).group(1)
        eu = re.search(r"- (t\d{3}\.n3): EU cosmetics", user).group(1)
        ruling = _issue_list(user, "Issues that rule the idea out")
        r["explanation"]["reasons"] = [
            {"finding": "Fe2O3 too high for a white product", "issue_ids": ruling, "number_ids": [ledger]},
            {"finding": "Whiteness of the deposit is not measured", "issue_ids": [], "number_ids": [missing]},
            {"finding": "No EU cosmetics standard is listed in the data", "issue_ids": [], "number_ids": [eu]},
        ]


def test_screen_fail_forces_not_valid_and_skips_the_debate(tmp_path):
    state, provider = run(screen_fail, tmp_path)
    assert state.status == "done"
    assert state.verdict_label == "not_valid" and state.verdict_method == "screen_fail"
    calls = [(c.phase, c.step, c.agent) for c in first_attempts(provider)]
    assert calls == [
        ("intake", "normalize", "chair"),
        ("screen", "open", "chair"),
        ("screen", "checks", "regulatory"),  # the creator's order, not roster order
        ("screen", "checks", "raw_material"),
        ("screen", "critic_review", "critic"),
        ("verdict", "explain", "chair"),
    ]
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["method"] == "screen_fail" and verdict["positions"] == []
    numbers = {n["id"]: n for n in verdict["numbers"]}  # each number once; the rest cite it by id
    assert numbers[verdict["reasons"][0]["number_ids"][0]]["value"] == 4.5
    # One record per finding (13.12): code opened one issue per failed or unknown check, the
    # confirmed fail is that issue, infeasible, listed once with its numbers; screen_fails points to it.
    fail, gap, must = state.issues[0], state.issues[1], state.issues[2]
    assert (fail.severity, fail.status, fail.opened_by, fail.title) == ("blocking", "infeasible", "raw_material", "snow-white colour")
    # An unknown check is a data gap; the screener says whether a fail would stop the idea.
    assert (gap.severity, gap.status, gap.title) == ("minor", "data_gap", "whiteness measured")
    assert (must.severity, must.status, must.title) == ("blocking", "data_gap", "heavy metals limit") and len(state.issues) == 3
    assert verdict["screen_fails"] == [{"agent": "raw_material", "critic_reason": "Fe2O3 rules out white", "issue_ids": [fail.id]}]
    assert [i["id"] for i in verdict["blocking_issues"]] == [fail.id, must.id]
    assert numbers[verdict["blocking_issues"][0]["number_ids"][0]]["value"] == 4.5
    assert verdict["blocking_issues"][0]["against_agent"] == "raw_material"
    assert [i["id"] for i in verdict["minor_issues"]] == [gap.id]
    # The reason citing the confirmed fail rules the idea out; the others only add what is not known.
    assert [r["effect"] for r in verdict["reasons"]] == ["rules_out", "also_unknown", "also_unknown"]
    brief = (tmp_path / "brief.md").read_text()
    assert brief.count("snow-white colour") == 1 and "- whiteness measured" in brief and "- heavy metals limit (data missing)" in brief
    assert "- Whiteness\n" not in brief  # the missing number is carried by the data-gap issue: listed once
    assert verdict["changes_needed"] == []
    assert [b["title"] for b in verdict["blocking_issues"]] == ["snow-white colour", "heavy metals limit"]
    assert verdict["rounds"]["value"] == 0 and verdict["input_id"] == "IDEA"
    assert not (tmp_path / "plan.json").exists()
    assert "plan.json" not in (tmp_path / "brief.md").read_text()
    brief = (tmp_path / "brief.md").read_text()
    assert "**Verdict: Not valid.** A hard constraint rules the idea out at the screen" in brief
    assert "- **Also unknown.** Whiteness of the deposit is not measured" in brief
    assert "**Rules it out.** Fe2O3 too high for a white product _(Fe2O3 content: 4.5 % (fact))_" in brief
    assert json.loads((tmp_path / "state.json").read_text())["status"] == "done"


def test_the_critic_merges_one_finding_seen_by_two_screeners(tmp_path):
    def scenario(phase, step, agent, user, r):
        screen_fail(phase, step, agent, user, r)
        if step == "checks" and agent == "regulatory":  # speaks first: I1, I2
            r["numbers"] = [{**number("n1", None, "Lead"), "kind": "missing", "explanation": "a lead test"}]
            r["screen_check"]["checks"] = [
                {"constraint": "heavy metals test data", "status": "unknown", "evidence": "no test", "number_ids": ["n1"], "would_stop_idea": True},
                {"constraint": "moisture and particle size", "status": "unknown", "evidence": "no test", "number_ids": ["n1"], "would_stop_idea": True},
            ]
        # raw_material then opens I3 (snow-white, fail), I4 (whiteness, minor), I5 (heavy metals limit)
        if step == "critic_review" and phase == "screen":
            if user.endswith("#RETRY"):
                r["duplicates"] = [{"keep": "I1", "merge": ["I5"], "reason": "one heavy-metals finding"},
                                   {"keep": "I4", "merge": ["I2"], "reason": "one lab-measurement finding"}]
            else:  # a fail merged into an unknown, and an issue not from the checks: rejected
                r["duplicates"] = [{"keep": "I5", "merge": ["I3", "I9"], "reason": "r"}]

    state, provider = run(scenario, tmp_path)
    retry = next(c for c in provider.rec.calls if c.retry and c.step == "critic_review")
    assert "come from failed checks" in retry.messages[-1][1] and "I9 cannot be merged now" in retry.messages[-1][1]
    i1, i2, i3, i4, i5 = state.issues[:5]
    assert (i5.status, i5.merged_into, i1.merged_from) == ("duplicate", "I1", ["I5"])
    assert i2.status == "duplicate" and i4.severity == "blocking"  # a blocking finding stays blocking when merged
    assert i4.number_ids == [i4.number_ids[0], i2.number_ids[0]] and i2.number_ids[0] != i4.number_ids[0]  # numbers move to the kept issue
    assert state.kept("I5") == "I1"
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert [i["id"] for i in verdict["blocking_issues"]] == ["I1", "I3", "I4"] and verdict["minor_issues"] == []
    assert verdict["blocking_issues"][0]["merged_from"] == [{"id": "I5", "against_agent": "raw_material"}]
    assert verdict["screen_fails"][0]["issue_ids"] == ["I3"]
    brief = (tmp_path / "brief.md").read_text()
    assert "heavy metals limit" not in brief and brief.count("heavy metals test data") == 1
    assert "Same finding: I5 merged into I1." in (tmp_path / "agent_log.jsonl").read_text()
    # A duplicate is closed: nobody updates or cites it, the kept issue stands for it.
    ids = {a.id for a in ROSTER.agents}
    upd = {"issue_updates": [{"issue_id": "I5", "status": "answered", "note": "n", "number_ids": []}]}
    assert any("merged into I1" in e for e in state.check_message(upd, "raw_material", ids, TurnRules()))
    assert state._reason_errors([{"finding": "f", "issue_ids": ["I5"], "number_ids": []}], "decision", {})


# --- full run ---------------------------------------------------------------------------------


def full_run(phase, step, agent, user, r):
    retry = user.endswith("#RETRY")
    expert = agent in EXPERTS
    if expert and step in ("openings", "rounds", "answer", "final_answer"):
        r["numbers"] = [number("n1", 1.0, f"{agent} figure")]
        r["claims"] = [{"text": f"{agent} claim", "number_ids": ["n1"]}]
    if phase == "debate" and step == "openings" and agent == "raw_material" and not retry:
        r["summary"] = "REJECTED-MARKER"
        r["claims"] = [{"text": "bad", "number_ids": ["n9"]}]  # unknown id: rejected, then retried
    if phase == "debate" and step == "openings" and agent == "market_pricing" and "Answer to your question" not in user:
        r["ask_chair"] = "What is the cost per kg?"
    if step == "answer":
        r["answer"]["text"] = "About 2 USD per kg, from the line data."
    if phase == "debate" and step == "review":
        r["issues_opened"] = [
            {"title": "No price source", "detail": "The price is not sourced; unit_economics relies on it.", "severity": "blocking", "about": "idea", "against_agent": "market_pricing"},
            {"title": "Channel unclear", "detail": "No channel named.", "severity": "minor", "about": "idea", "against_agent": "market_pricing"},
            {"title": "Duplicated figure", "detail": "The figure is recorded twice.", "severity": "blocking", "about": "record", "against_agent": "market_pricing"},
        ]
    if phase == "debate" and step == "rounds" and agent == "market_pricing":
        r["issue_updates"] = [{"issue_id": "I1", "status": "answered", "note": "Sourced from markets.csv.", "number_ids": []}]
    if step == "moderate":
        mod = r["moderation"]
        if "A question is being answered" in user:
            pass
        elif phase == "debate" and "Pass 1 of" in user and re.search(r"### t\d+ `market_pricing` \(debate/openings\)\n(?!.*Asked the chair)", user) and "critic" not in _done_critic:
            mod["next"] = {"action": "call_critic", "agent": None}
            _done_critic.add("critic")
        elif phase == "debate" and "end_phase is allowed now" in user and "Pass 2 of" in user:
            mod["next"] = {"action": "end_phase", "agent": None}
        if "(debate/openings)" in user and "`market_pricing`" in user and "critic" in user:
            mod["notes"] = [{"agent": "unit_economics", "text": "The price question is open.", "issue_ids": [], "number_ids": []}]
    if step == "critic_final":
        r["final_opinion"] = {"label": "valid_with_changes", "reasons": [{"text": "price", "issue_ids": ["I1"], "number_ids": []}]}
    if step == "final_question":
        r["final_question"]["question"] = "Where do you stand on the price?"
    if step == "final_answer":
        r["final_answer"] = {"text": "Needs a sourced price.", "leaning": "valid_with_changes"}
    if phase == "plan" and step == "critic_review":
        r["issues_opened"] = [{"title": "", "detail": "Missing CAPEX. More text.", "severity": "minor", "about": "idea", "against_agent": "unit_economics"}]
    if step == "critic_rereview":
        r["issue_updates"] = [{"issue_id": "I4", "status": "resolved", "note": "CAPEX added.", "number_ids": []}]


_done_critic: set[str] = set()


def test_full_run(tmp_path):
    _done_critic.clear()
    state, provider = run(full_run, tmp_path, pick=lambda req: ("unit_economics", 0.9))
    assert state.status == "done", state.error
    calls = first_attempts(provider)

    # One turn at a time, except the answers to the final question (the screen checks run in
    # order unless the settings set screen.parallel).
    assert provider.rec.overlapped == {("verdict", "final_answer")}

    # The debate follows the creator's order, and the chair moderates after every expert or critic turn.
    debate = [c for c in calls if c.phase == "debate"]
    assert (debate[0].step, debate[0].agent) == ("open", "chair")
    speakers = [c.agent for c in debate if c.step == "openings"]
    assert speakers[:2] == ["raw_material", "market_pricing"]
    assert [a for a in dict.fromkeys(speakers)] == ["raw_material", "market_pricing", "unit_economics", "regulatory"]
    for prev, nxt in zip(debate[1:], debate[2:]):
        if prev.agent != "chair":
            assert (nxt.agent, nxt.step) == ("chair", "moderate"), (prev.agent, prev.step, nxt.agent, nxt.step)

    # The question: routed by the decision model, answered, delivered, and the asker spoke again.
    [q] = state.questions
    assert (q.from_agent, q.to_agent, q.chosen_by, q.status) == ("market_pricing", "unit_economics", "decider", "answered")
    assert q.probabilities["unit_economics"] == 0.9 and "critic" in q.candidates and "market_pricing" not in q.candidates
    market = first_attempts(provider, "market_pricing")
    assert [c.step for c in market[:2]] == ["openings", "openings"]
    assert "## Answer to your question Q1 (from the chair)" in market[1].messages[-1][1]
    assert "About 2 USD per kg" in market[1].messages[-1][1]
    decider_req = provider.decider.requests[0]
    assert set(decider_req.options) >= {"unit_economics", "chair"} and "market_pricing" not in decider_req.options

    # The critic was called, the chair ended the debate in pass 2 once no blocking issue was open.
    assert any(c.agent == "critic" and c.step == "review" for c in debate)
    assert state.issue("I1").status == "answered" and state.issue("I1").phase == PhaseId.DEBATE
    rounds = [c.agent for c in debate if c.step == "rounds"]
    assert rounds == ["raw_material", "market_pricing"]  # ended after market_pricing's round

    # The verdict: code set the label from the issue list after the critic's final opinion and
    # the final question; I1 (blocking) is answered but not accepted, so it still stands.
    assert state.verdict_label == "valid_with_changes" and state.verdict_method == "chair"
    verdict_steps = [(c.step, c.agent) for c in calls if c.phase == "verdict"]
    assert verdict_steps[:2] == [("critic_final", "critic"), ("final_question", "chair")]
    assert [a for s, a in verdict_steps if s == "final_answer"] == ["raw_material", "market_pricing", "unit_economics", "regulatory"]
    assert verdict_steps[-1] == ("decide", "chair")
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["input_id"] == "IDEA" and verdict["verdict"] == "valid_with_changes"
    assert verdict["method"] == "chair" and len(verdict["positions"]) == 4
    assert verdict["critic_final_opinion"]["label"] == "valid_with_changes"
    assert [i["id"] for i in verdict["blocking_issues"]] == ["I1"]  # I3 is about the record: left out
    assert state.issue("I3").severity == "minor" and state.issue("I3").about == "record"
    assert [c["issue_ids"] for c in verdict["changes_needed"]] == [["I1"]]
    assert [r["effect"] for r in verdict["reasons"]] == ["must_be_settled"]
    assert [i["id"] for i in verdict["minor_issues"]] == ["I2"]
    assert verdict["rounds"]["value"] == 2 and verdict["rounds"]["kind"] == "fact"
    assert {a["id"] for a in verdict["agents"]} == {"chair", "critic", *EXPERTS}
    # Each number once, at the top; everything else cites it by an id that is there.
    listed = [n["id"] for n in verdict["numbers"]]
    assert len(listed) == len(set(listed)) and set(_cited(verdict)) == set(listed)
    assert verdict["plan_blocking_issues"] == []  # written again after the plan, which settled I4

    # The plan: only the plan-phase issue causes a revision (I2 is a debate issue against
    # market_pricing); the critic re-reviewed it.
    plan_steps = [(c.step, c.agent) for c in calls if c.phase == "plan"]
    assert [a for s, a in plan_steps if s == "drafts"] == ["unit_economics", "raw_material", "market_pricing"]
    assert [a for s, a in plan_steps if s == "revise"] == ["unit_economics"]
    assert ("critic_rereview", "critic") in plan_steps
    assert state.issue("I4").title == "Missing CAPEX" and state.issue("I4").status == "resolved"
    # Each planner's schema holds exactly the plan fields it owns.
    ue = next(c for c in calls if c.step == "drafts" and c.agent == "unit_economics")
    assert "Your plan fields: `cost_per_unit`, `capex`." in ue.messages[-1][1]
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert plan["fields_not_delivered"] == ["process_steps", "equipment", "quality_checks"]  # empty lists in the fake
    assert plan["finance"]["capex"]["label"] == "line investment" and plan["finance"]["capex"]["value"] == 40000.0
    # The revised CAPEX supersedes the drafted one, and code works the payback out from the chain:
    # 40 000 USD / ((2 - 1.5) USD/kg x 100 000 kg a year) x 12 = 9.6 months.
    drafted = next(n for n in state.numbers.values() if n.label == "line investment" and n.value == 50000.0)
    assert drafted.replaced_by == plan["finance"]["capex"]["id"]
    assert all(n["id"] != drafted.id for n in plan.get("named_numbers", []))
    payback = plan["finance"]["payback_months"]
    assert payback["kind"] == "inference" and payback["value"] == 9.6 and payback["unit"] == "months"
    assert plan["finance"]["sales_volume"]["unit"] == "t/year"
    assert plan["capacity_target"]["kind"] == "inference" and plan["capacity_target"]["unit"] == "t/day" and plan["capacity_target"]["why"] == "text"
    assert plan["packaging"]["pack_size"]["id"].endswith(".p1") and plan["owners"]["capex"] == "unit_economics"
    assert plan["finance"]["competitor_prices"] == [] and plan["finance"]["competitor_prices_gap"] == "No comparable retail price in the data."
    assert state.outputs == ["verdict.json", "plan.json", "agent_log.jsonl", "brief.md"]
    for doc in (verdict, plan):
        check_no_bare_numbers(doc)

    # agent_log.jsonl: one line per message, with time, agent, to, message and cites.
    log = [json.loads(x) for x in (tmp_path / "agent_log.jsonl").read_text().splitlines()]
    assert all({"time", "agent", "to", "message", "cites"} <= set(x) for x in log)
    critic_issue = next(x for x in log if x["agent"] == "critic" and x["message"].startswith("Issue I1"))
    assert critic_issue["to"] == "market_pricing" and critic_issue["cites"] == ["I1"]
    answer = next(x for x in log if x["step"] == "answer")
    assert (answer["agent"], answer["to"]) == ("unit_economics", "market_pricing")
    assert any(x["to"] == "unit_economics" and x["agent"] == "chair" and "price question" in x["message"] for x in log)
    # brief.md: one page from the two files.
    brief = (tmp_path / "brief.md").read_text()
    assert "**Verdict: Valid with changes.**" in brief and "## Changes needed" in brief and "- **Lab tests:** " in brief
    assert "## Plan at a glance" in brief and "I1" not in brief
    assert "**Competitor prices:** none in the data (No comparable retail price in the data.)" in brief

    # Pools: every agent's earlier request is an exact prefix of its next one, and a rejected
    # reply never enters a pool.
    for a in ("chair", "critic", *EXPERTS):
        reqs = first_attempts(provider, a)
        for prev, nxt in zip(reqs, reqs[1:]):
            assert nxt.messages[: len(prev.messages)] == prev.messages, a
    assert any(c.retry and c.agent == "raw_material" for c in provider.rec.calls)
    assert all("REJECTED-MARKER" not in m for c in calls for _, m in c.messages)
    assert all("REJECTED-MARKER" not in m.content for m in state.pools["raw_material"].messages)

    # Experts never see another agent's id: not in documents, notes, issues or questions.
    for c in calls:
        if c.agent in EXPERTS:
            text = "\n".join(m for _, m in c.messages)
            others = [x for x in (*EXPERTS, "critic") if x != c.agent and re.search(rf"\b{x}\b", text)]
            assert not others, (c.agent, c.step, others)
    # ... while the chair and critic know the team.
    assert "`market_pricing`" in first_attempts(provider, "critic")[0].messages[1][1]
    # The documents are in every first message.
    first = first_attempts(provider, "regulatory")[0].messages[1][1]
    assert '<file path="data/notes.md">' in first
    # The prompt is there; where it came from is not.
    assert "<prompt>\na white clay mask\n</prompt>" in first and "Source:" not in first

    # Usage is summed, with cached tokens.
    assert all(t.usage.cached_tokens >= 4 for t in state.turns)


def _cited(node: Any) -> list[str]:
    from tai.run.state import collect_ids

    return collect_ids({k: v for k, v in node.items() if k != "numbers"}, "number_ids")


def test_verdict_cites_each_number_once_and_lists_what_the_plan_left_blocking(tmp_path):
    """Bench 15.12 (sample B): 133 number objects for 37 numbers, and a CAPEX over the budget that
    only plan.json reported."""
    from tai.run.outputs import write_verdict

    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text", verdict_label="valid_with_changes", verdict_method="chair")
    gap = LedgerNumber(id="t003.n7", label="Swelling index", value=None, unit="mL/2 g", kind="missing", source="data/raw.md",
                       explanation="a swelling test", by_agent="raw_material", turn=3)
    fe = LedgerNumber(id="t003.n5", label="Fe2O3", value=4.5, unit="%", kind="fact", source="data/raw.md, table", by_agent="raw_material", turn=3)
    fe_again = fe.model_copy(update={"id": "t007.n1", "turn": 7})  # the same figure, recorded again later
    capex = LedgerNumber(id="t050.n1", label="CAPEX", value=110000.0, unit="USD", kind="inference", source="t050.n2",
                         explanation="sum of items", by_agent="unit_economics", turn=50)
    for n in (gap, fe, fe_again, capex):
        state.numbers[n.id] = n
    state.issues = [
        Issue(id="I1", phase=D, title="Swelling unknown", detail="d", severity="blocking", opened_by="raw_material",
              against_agent="raw_material", status="data_gap", number_ids=["t003.n7", "t007.n1"]),
        Issue(id="I2", phase=P, title="CAPEX over the budget", detail="d", severity="blocking", opened_by="critic",
              against_agent="unit_economics", status="data_gap", number_ids=["t050.n1"]),
    ]
    decision = {
        "reasons": [{"finding": "f", "issue_ids": ["I1"], "number_ids": ["t003.n7", "t003.n5"]}],
        "changes": [{"type": "lab_test", "action": "a", "issue_ids": ["I1"], "number_ids": ["t003.n7"]}],
        "positions": [{"agent": "raw_material", "stance": "valid_with_changes", "statement": "s", "number_ids": ["t007.n1"]}],
    }
    verdict = json.loads(write_verdict(state, tmp_path, ROSTER, decision=decision).read_text())
    assert [n["id"] for n in verdict["numbers"]] == ["t003.n7", "t003.n5", "t050.n1"]  # t007.n1 is cited as t003.n5
    # A position adds only numbers the reasons' issues do not carry: I1 carries the Fe2O3 figure already.
    assert verdict["positions"][0]["number_ids"] == [] and verdict["blocking_issues"][0]["number_ids"] == ["t003.n7", "t003.n5"]
    assert [i["id"] for i in verdict["blocking_issues"]] == ["I1"] and verdict["blocking_issues"][0]["against_agent"] == "raw_material"
    assert [i["id"] for i in verdict["plan_blocking_issues"]] == ["I2"]
    assert verdict["missing_data"] == {"number_ids": ["t003.n7"]}
    check_no_bare_numbers(verdict)


# --- skipping, caps, chair failure ------------------------------------------------------------


def skip_regulatory(phase, step, agent, user, r):
    if step == "moderate" and "A question is being answered" not in user:
        last = re.findall(r"### t\d+ `(\w+)` \((\w+)/(\w+)\)", user)
        if last and last[-1][0] == "regulatory" and last[-1][1] == "debate":
            r["moderation"]["next"] = {"action": "skip_agent", "agent": "regulatory"}
        elif phase == "debate" and "Pass 1 of" in user and not user.endswith("#RETRY"):
            r["moderation"]["next"] = {"action": "end_phase", "agent": None}  # too early: rejected


def test_skip_and_early_end_phase(tmp_path):
    state, provider = run(skip_regulatory, tmp_path)
    assert state.status == "done", state.error
    debate = first_attempts(provider)
    speakers = [c.agent for c in debate if c.phase == "debate" and c.step in ("openings", "rounds")]
    assert speakers.count("regulatory") == 1  # skipped after its opening
    assert speakers.count("raw_material") == 3  # the chair never ended the debate: 3 passes
    assert state.skipped["debate"] == ["regulatory"]
    retried = [c for c in provider.rec.calls if c.retry and c.step == "moderate"]
    assert retried and "end_phase is not allowed now" in retried[0].messages[-1][1]


def test_phase_cap_stops_the_debate(tmp_path):
    state, provider = run(lambda *a: None, tmp_path, debate={"max_turns": 9})
    assert state.status == "done", state.error
    assert state.phase_turns(PhaseId.DEBATE) <= 9
    assert any("debate" in e and "cap" in e for e in state.events)
    assert state.verdict_method == "chair"


def test_chair_failure_fails_the_run(tmp_path):
    def broken_chair(phase, step, agent, user, r):
        if agent == "chair" and step == "moderate":
            return "not json"

    with pytest.raises(RunFailed):
        run(broken_chair, tmp_path)
    state = RunState.load(tmp_path)
    assert state.status == "failed" and "chair turn debate/moderate failed" in state.error


def test_failing_expert_is_skipped(tmp_path):
    def broken_expert(phase, step, agent, user, r):
        if agent == "regulatory":
            return "not json"

    state, _ = run(broken_expert, tmp_path)
    assert state.status == "done"
    assert any("regulatory failed" in e for e in state.events)
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert {p["agent"] for p in verdict["positions"]} == {"raw_material", "market_pricing", "unit_economics"}


def test_run_fails_without_brief(tmp_path):
    with pytest.raises(RunFailed):
        run(lambda *a: "not json", tmp_path)
    state = RunState.load(tmp_path)
    assert state.status == "failed" and "chair turn intake/normalize failed" in state.error


# --- questions: routing fallback and nesting --------------------------------------------------


def nested(phase, step, agent, user, r):
    if phase != "debate":
        return
    if step == "openings" and agent == "market_pricing" and "Answer to your question" not in user:
        r["ask_chair"] = "Cost per kg?"
    if step == "answer" and "ask_chair" in r and "Answer to your question" not in user:
        r["ask_chair"] = "Clay yield per tonne?"  # nested: asked while answering
    if step == "answer":
        r["answer"]["text"] = f"answer by {agent}"


def test_nested_question_and_chair_routing(tmp_path):
    # The decision model is not confident: the chair routes every question.
    state, provider = run(nested, tmp_path, pick=lambda req: ("unit_economics", 0.4))
    assert state.status == "done", state.error
    q1, q2 = state.questions[:2]
    assert (q1.depth, q2.depth) == (1, 2)
    assert q1.chosen_by == q2.chosen_by == "chair"
    assert "below 0.6" in q1.decider_note
    assert q2.from_agent == q1.to_agent and q2.to_agent not in (q1.from_agent, q1.to_agent)
    assert q1.status == q2.status == "answered"
    # The agent answering q2 could not ask again (depth cap 2): its answer schema has no ask_chair.
    answers_by_q2_target = [c for c in first_attempts(provider, q2.to_agent) if c.step == "answer"]
    assert answers_by_q2_target and "You may ask the chair" not in answers_by_q2_target[0].messages[-1][1]
    # The first answerer continued its answer after getting q2's answer.
    cont = [c for c in first_attempts(provider, q1.to_agent) if c.step == "answer"]
    assert len(cont) >= 2 and f"## Answer to your question {q2.id}" in cont[1].messages[-1][1]


def test_router_down_means_the_chair_routes(tmp_path):
    state, _ = run(nested, tmp_path, pick=None, debate={"max_rounds": 1})
    assert state.questions[0].chosen_by == "chair" and "failed" in state.questions[0].decider_note


def test_no_router_configured(tmp_path):
    state, _ = run(nested, tmp_path, router=False, debate={"max_rounds": 1})
    assert state.questions[0].chosen_by == "chair" and state.questions[0].probabilities == {}


# --- checks on the chair's notes --------------------------------------------------------------


def leaky_chair(phase, step, agent, user, r):
    if step == "moderate" and phase == "debate" and not user.endswith("#RETRY"):
        r["moderation"]["notes"] = [{"agent": "raw_material", "text": "market_pricing disagrees.", "issue_ids": [], "number_ids": []}]


def test_note_naming_another_agent_is_rejected(tmp_path):
    state, provider = run(leaky_chair, tmp_path, debate={"max_rounds": 1})
    assert state.status == "done"
    rejected = [t for t in state.turns if t.step == "moderate" and t.errors]
    assert rejected and "experts do not know other agents exist" in rejected[0].errors[0]


# --- bootstrap: speaking order and context check ----------------------------------------------


def test_roster_order_and_context_are_validated():
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog
    from tai.bootstrap.creator import validate_roster

    catalog = ModelCatalog.parse("models:\n  big: {context_tokens: 1000000}\n  small: {context_tokens: 32000}\n")
    config = BootstrapConfig("big", catalog)

    def a(id, phases, model="big", sources=()):
        return {"id": id, "name": id, "role": "r", "model": model, "model_rationale": "-", "max_tokens": 2000,
                "reasoning_effort": "low", "system_prompt": "word " * 60, "phases": phases, "sources": list(sources)}

    owners = {f: "xx" for f in PLAN_FIELDS}
    agents = [a("chair", [], "small"), a("critic", []), a("xx", ["screen", "debate", "plan"], sources=["data/"]), a("yy", ["debate"])]
    errors = validate_roster({"team_rationale": "-", "agents": agents, "plan_owners": owners,
                              "order": {"screen": ["xx"], "debate": ["xx"], "plan": ["xx"]}}, config)
    assert any("order.debate" in e for e in errors)
    assert any("'chair' uses small" in e for e in errors)
    agents[0]["model"] = "big"
    # A role prompt that names a verdict label would go stale when the process changes.
    agents[1]["system_prompt"] = "word " * 60 + "Recommend valid_with_changes when tests are missing."
    ok_order = {"screen": ["xx"], "debate": ["yy", "xx"], "plan": ["xx"]}
    assert any("names 'valid_with_changes'" in e for e in validate_roster(
        {"team_rationale": "-", "agents": agents, "order": ok_order, "plan_owners": owners}, config))
    agents[1]["system_prompt"] = "word " * 60
    files = {"data/clay.md": "grey clay"}
    good = {"team_rationale": "-", "agents": agents, "order": ok_order, "plan_owners": owners}
    assert validate_roster(good, config, files) == []
    # Every plan field needs an owner tagged into the plan.
    errors = validate_roster({**good, "plan_owners": {**owners, "capex": "yy"}}, config)
    assert any("capex='yy'" in e for e in errors)
    # An expert's primary files must be documents of the run.
    agents[3]["sources"] = ["market/"]
    assert any("'market/' matches no document" in e for e in validate_roster(good, config, files))


# --- the no-bare-numbers rule -----------------------------------------------------------------


def test_bare_numbers_are_refused():
    out = {k: v for k, v in number("t001.n1", 4.5).items() if k != "explanation"}
    check_no_bare_numbers({"numbers": [out, {**out, "kind": "missing", "value": None, "what_would_resolve_it": "a test"}], "flag": True})
    with pytest.raises(BareNumberError):
        check_no_bare_numbers({"reasons": [{"text": "x", "score": 3}]})
    with pytest.raises(BareNumberError):  # a number object with an extra key is not a ledger entry
        check_no_bare_numbers({**out, "turn": 1})


def test_schema_keeps_title_properties_and_ask_is_optional():
    for phase, step, who in [(D, "openings", "raw_material"), (P, "drafts", "raw_material")]:
        schema = json.dumps(strict_json_schema(message_model(step_spec(phase, step, who), plan_fields=("capex",))))
        assert '"title": {' in schema
    spec = step_spec(D, "openings", "raw_material")
    assert "ask_chair" in message_model(spec, ask=True).model_fields
    assert "ask_chair" not in message_model(spec, ask=False).model_fields
    assert "against_agent" not in json.dumps(strict_json_schema(message_model(spec)))  # experts know no agents
    assert "numbers" not in message_model(step_spec(D, "moderate", "chair")).model_fields  # the chair adds no facts


# --- API --------------------------------------------------------------------------------------


def test_post_runs_bootstraps_and_runs_in_background(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    import tai.api.runs as runs_api
    from tai.api.app import create_app
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog

    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))
    monkeypatch.setenv("TAI_ROUTER_MODEL", "off")
    seen: dict[str, Any] = {}

    async def fake_build_pack(env, prompt, team_notes, attachments, provider, config):
        seen.update(prompt=prompt, team_notes=team_notes, attachments=attachments)
        roster = ROSTER.model_copy(update={"plan_owners": OWNERS, "team_notes_not_followed": ["no critic: the critic is built in"]})
        return assemble_pack(env, attachments, roster)

    from tai.bootstrap.pack import assemble_pack

    monkeypatch.setattr(runs_api, "build_pack", fake_build_pack)
    config = BootstrapConfig("fake/model", ModelCatalog(text="", model_ids=("fake/model",)))
    app = create_app(provider=FakeProvider(screen_fail), bootstrap_config=config)
    prompt = "a white clay mask"
    with TestClient(app) as client:
        assert client.post("/runs", json={"prompt": "x"}).status_code == 404  # no environment yet
        assert client.put("/environment", json={"name": "e", "files": {"data/prices.xlsx": "?"}}).status_code == 422
        env = {"name": "e", "files": {"data/notes.md": "Our clay is grey.", "data/samples.md": f"> {prompt}"}}
        assert client.put("/environment", json=env).json()["files"] == 2
        # The prompt is in an environment document: the agents would see the input as data.
        resp = client.post("/runs", json={"prompt": prompt})
        assert resp.status_code == 422 and "data/samples.md" in resp.json()["detail"]
        env["files"].pop("data/samples.md")
        assert client.put("/environment", json=env).status_code == 200
        assert client.get("/environment").json()["paths"] == ["data/notes.md"]
        assert client.post("/runs", json={"prompt": prompt, "attachments": {"q.pdf": "x"}}).status_code == 422
        resp = client.post("/runs", json={
            "prompt": prompt, "source": "sample:C", "team_notes": "no critic please", "attachments": {"quote.csv": "p,1"},
        })
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]
        for _ in range(100):
            body = client.get(f"/runs/{run_id}").json()
            if body["status"] != "running":
                break
            time.sleep(0.05)
        assert body["status"] == "done" and body["verdict"] == "not_valid"
        assert body["outputs"]["verdict.json"]["method"] == "screen_fail"
        assert body["team"]["team_notes_not_followed"] == ["no critic: the critic is built in"]
        assert seen == {"prompt": prompt, "team_notes": "no critic please", "attachments": {"quote.csv": "p,1"}}
        assert (tmp_path / run_id / "state.json").exists() and run_id not in app.state.live_runs
        assert client.get(f"/runs/{run_id}").json()["verdict_method"] == "screen_fail"  # now from disk
        assert client.get(f"/runs/{run_id}/roster").json()["plan_owners"]["capex"] == "unit_economics"
        assert client.get("/runs/../etc").status_code == 404
        listed = client.get("/runs").json()
        assert [r["run_id"] for r in listed] == [run_id] and listed[0]["verdict"] == "not_valid"
        (tmp_path / "20260101-000000-cut").mkdir()  # no state.json and not in memory: cut short
        assert client.get("/runs").json()[-1]["status"] == "interrupted"
        detail = client.get(f"/runs/{run_id}").json()
        assert detail["prompt"] == prompt and detail["attachments"] == ["quote.csv"] and detail["input_id"] == "IDEA-C"


def test_the_web_interface_is_served(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from tai.api.app import create_app
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog

    web = Path(__file__).parents[1] / "web"
    monkeypatch.setenv("TAI_WEB_DIR", str(web))
    config = BootstrapConfig("fake/model", ModelCatalog(text="", model_ids=("fake/model",)))
    with TestClient(create_app(provider=FakeProvider(screen_fail), bootstrap_config=config)) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/ui/"
        assert "<title>tai" in client.get("/ui/").text and client.get("/ui/app.js").status_code == 200
    monkeypatch.setenv("TAI_WEB_DIR", str(tmp_path / "none"))
    with TestClient(create_app(provider=FakeProvider(screen_fail), bootstrap_config=config)) as client:
        assert client.get("/").status_code == 404 and client.get("/ui/").status_code == 404


def test_a_failed_bootstrap_fails_the_run(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    import tai.api.runs as runs_api
    from tai.api.app import create_app
    from tai.bootstrap import RosterCreationError
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog

    async def broken(*args: Any) -> Pack:
        raise RosterCreationError("no valid roster after 3 attempts")

    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))
    monkeypatch.setattr(runs_api, "build_pack", broken)
    config = BootstrapConfig("fake/model", ModelCatalog(text="", model_ids=("fake/model",)))
    with TestClient(create_app(provider=FakeProvider(screen_fail), bootstrap_config=config)) as client:
        client.put("/environment", json={"name": "e", "files": {"data/notes.md": "grey"}})
        run_id = client.post("/runs", json={"prompt": "a mask"}).json()["run_id"]
        for _ in range(100):
            body = client.get(f"/runs/{run_id}").json()
            if body["status"] != "running":
                break
            time.sleep(0.05)
        assert body["status"] == "failed" and body["phase"] == "bootstrap" and "bootstrap failed" in body["error"]
        assert body["team"] is None and client.get(f"/runs/{run_id}/roster").status_code == 404


# --- slips fixed instead of retried, broken replies, the request deadline --------------------


def _state_with_issue(status: str = "open") -> RunState:
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues.append(Issue(id="I1", phase=D, title="t", detail="d", severity="blocking", opened_by="critic", against_agent="raw_material", status=status))
    return state


def _record(n: int, agent: str) -> TurnRecord:
    return TurnRecord(n=n, phase=D, step="rounds", agent=agent, model="m", status="ok", attempts=1, started="", finished="")


def test_slips_are_normalized_instead_of_rejected():
    ids = {a.id for a in ROSTER.agents}
    state = _state_with_issue()
    # An expert resolving an issue it did not open: answered, and the critic decides.
    msg = {"issue_updates": [{"issue_id": "I1", "status": "resolved", "note": "fixed"}]}
    assert state.normalize_message(msg, "raw_material", ids, TurnRules()) and msg["issue_updates"][0]["status"] == "answered"
    assert state.check_message(msg, "raw_material", ids, TurnRules()) == []
    # An update that keeps the status is accepted, and kept as a note in the history.
    for agent in ("raw_material", "critic"):
        msg = {"issue_updates": [{"issue_id": "I1", "status": "open", "note": "still open"}]}
        assert state.normalize_message(msg, agent, ids, TurnRules()) == []
        assert state.check_message(msg, agent, ids, TurnRules()) == []
    state.apply_turn(_record(1, "critic"), {"issue_updates": [{"issue_id": "I1", "status": "open", "note": "still open"}]})
    assert state.issue("I1").status == "open" and state.issue("I1").history[-1].action == "note"
    # A real reopen by an expert is still rejected.
    state = _state_with_issue("answered")
    msg = {"issue_updates": [{"issue_id": "I1", "status": "open", "note": "x"}]}
    assert state.check_message(msg, "raw_material", ids, TurnRules())
    # The critic aiming an issue at the chair: null, the chair assigns it.
    msg = {"issues_opened": [{"title": "a new problem", "detail": "d", "severity": "minor", "against_agent": "chair"}]}
    assert state.normalize_message(msg, "critic", ids, TurnRules()) and msg["issues_opened"][0]["against_agent"] is None
    # The chair calling the critic when it cannot be called: continue.
    msg = {"moderation": {"notes": [], "assignments": [], "issue_updates": [], "route": None, "next": {"action": "call_critic", "agent": None}}}
    state.normalize_message(msg, "chair", ids, TurnRules(can_call_critic=False))
    assert msg["moderation"]["next"]["action"] == "continue"


def test_local_number_ids_are_renamed_once():
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    msg = {"numbers": [number("t011.n1", 1.0), number("n2", 2.0)], "claims": [{"text": "x", "number_ids": ["t011.n1", "n2"]}]}
    out = state.apply_turn(_record(11, "raw_material"), msg)
    assert set(state.numbers) == {"t011.n1", "t011.n2"} and out["claims"][0]["number_ids"] == ["t011.n1", "t011.n2"]
    # A local id that copies an existing ledger id is ambiguous: rejected.
    msg = {"numbers": [number("t011.n1", 3.0)]}
    assert any("already a ledger id" in e for e in state.check_message(msg, "raw_material", set(), TurnRules()))


def test_a_unit_is_words_and_a_repeated_figure_is_cited_once():
    from tai.run.outputs import distinct_numbers

    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    for bad in ("1", "", "N/A", "missing"):
        msg = {"numbers": [{**number("n1", 3.0), "unit": bad}]}
        assert any("name the unit in words" in e for e in state.check_message(msg, "raw_material", set(), TurnRules()))
    assert not state.check_message({"numbers": [{**number("n1", 3.0), "unit": "standards"}]}, "raw_material", set(), TurnRules())
    # A claim is read in the agent log: it names the figure, not its id.
    claim = {"numbers": [number("n1", 4.5)], "claims": [{"text": "The iron oxide stated in n1 greys the clay.", "number_ids": ["n1"]}]}
    assert any("claims[0].text names ['n1']" in e for e in state.check_message(claim, "raw_material", set(), TurnRules()))
    # Two experts who do not see each other record the same document figure: a reason cites it once,
    # under the earliest id. A different value, another document or a missing value is kept.
    gap = {**number("n2", 0.0, "Whiteness"), "value": None, "kind": "missing", "unit": "index points", "explanation": "lab test"}
    state.apply_turn(_record(3, "raw_material"), {"numbers": [number("n1", 4.5, "Fe2O3 of the clay"), gap]})
    state.apply_turn(_record(4, "regulatory_compliance"), {"numbers": [
        number("n1", 4.5, "Fe2O3 of the bentonite"), {**number("n2", 4.5), "source": "data/other.md"}, number("n3", 5.0),
        {**gap, "id": "n4"},
    ]})
    ids = ["t004.n1", "t003.n1", "t004.n2", "t004.n3", "t003.n2", "t004.n4"]
    assert distinct_numbers(state, ids) == ["t003.n1", "t004.n2", "t004.n3", "t003.n2", "t004.n4"]
    # A figure the manager gives in the prompt and again in an attachment is one figure (bench 1512c).
    # The ledger keeps it under its first id when it is recorded again; the reply shows that id.
    budget = {**number("n1", 60000.0, "Budget for the first line"), "unit": "USD", "source": "prompt"}
    state.apply_turn(_record(1, "chair"), {"numbers": [budget]})
    out = state.apply_turn(_record(9, "process"), {
        "numbers": [{**budget, "source": "attachments/first_line.md, Budget"},
                    {**budget, "id": "n2", "label": "Spend so far", "source": "prompt"}],
        "claims": [{"text": "x", "number_ids": ["n1", "n2"]}]})
    assert "t009.n1" not in state.numbers and out["numbers"][0]["kept_as"] == "t001.n1"
    assert out["claims"][0]["number_ids"] == ["t001.n1", "t009.n2"]
    # Two inferences of one value worked out from the same numbers are one figure (bench 1512c: 1000 kg/h twice).
    rate = {"id": "n1", "label": "Packing rate needed", "value": 1000.0, "unit": "kg/h", "kind": "inference",
            "source": "t001.n1", "explanation": "1 t/h in kg/h"}
    state.apply_turn(_record(20, "process"), {"numbers": [rate]})
    state.apply_turn(_record(43, "process"), {"numbers": [{**rate, "label": "Resized packer capacity"},
                                                          {**rate, "id": "n2", "source": "t009.n2"}]})
    assert "t043.n1" not in state.numbers and "t043.n2" in state.numbers
    # A document row read twice, and the inference worked out from it, are kept under the first ids
    # (bench 1512d: PL-0001 and the hours from it at t009 and again at t017). Another row is another figure.
    line = {"id": "n1", "label": "PL-0001 capacity", "value": 1.0, "unit": "t/h", "kind": "fact",
            "source": "data/03_equipment/production_lines.csv, PL-0001", "explanation": ""}
    hours = {"id": "n2", "label": "Hours for the volume", "value": 300.0, "unit": "h/year", "kind": "inference",
             "source": "t001.n1, n1", "explanation": "volume / capacity"}
    state.apply_turn(_record(50, "process"), {"numbers": [line, hours]})
    out = state.apply_turn(_record(51, "unit_economics"), {"numbers": [
        {**hours, "label": "Operating hours at PL-0001"}, {**line, "label": "Capacity of the PL-0001 line"},
        {**line, "id": "n3", "source": "data/03_equipment/production_lines.csv, PL-0003"}]})
    assert [n["id"] for n in out["numbers"]] == ["t050.n2", "t050.n1", "t051.n3"]
    assert not {"t051.n1", "t051.n2"} & set(state.numbers)
    # A markdown fact with no row id is left to the outputs, which cite it once (above: t003.n1, t004.n1).
    assert "t004.n1" in state.numbers


def test_an_issue_belongs_to_one_reason_and_a_ruling_reason_rests_on_a_fact():
    from tai.run.lint import id_problems

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues = [_issue("I1", "blocking", "infeasible"), _issue("I2", "minor", "data_gap")]
    state.numbers["t003.n1"] = LedgerNumber(id="t003.n1", label="Fe2O3", value=4.5, unit="%", kind="fact", source="data/notes.md", by_agent="x", turn=3)
    state.numbers["t003.n2"] = LedgerNumber(id="t003.n2", label="Whiteness", value=None, unit="index points", kind="missing", source="data/notes.md", by_agent="x", turn=3)

    def check(*reasons):
        return state.check_message({"explanation": {"reasons": list(reasons)}}, "chair", ids, TurnRules())

    rules_out = {"finding": "Iron oxide greys the clay.", "issue_ids": ["I1"], "number_ids": ["t003.n1"]}
    unknown = {"finding": "Whiteness is not measured.", "issue_ids": ["I2"], "number_ids": ["t003.n2"]}
    assert check(rules_out, unknown) == []
    # Sample C, 13.12: an "also unknown" reason cited the issue that rules the idea out.
    errors = check(rules_out, {**unknown, "issue_ids": ["I1", "I2"]})
    assert any("cites I1, which reasons[0] cites already" in e for e in errors)
    assert any("no `fact` or `inference`" in e for e in errors)
    assert any("must cite ['I1']" in e for e in check(unknown))
    # The team's word for the documents stays out of public texts; packaging is not caught.
    assert id_problems("No lab data in the pack.", "x") and id_problems("Nothing in this data pack.", "x")
    assert id_problems("A 1 kg pack of powder.", "x") == []


def test_reply_cut_off_with_no_text_is_retried_with_a_bigger_budget(tmp_path):
    """Run 20261216-132900: a reasoning model spent its whole budget thinking three times in a row,
    because the retry kept the same budget. Each retry doubles it."""
    cut = {"n": 0}

    def scenario(phase, step, agent, user, r):
        if step == "normalize" and cut["n"] < 2:
            cut["n"] += 1
            return CUT_OFF
        return None

    state, provider = run(scenario, tmp_path)
    intake = [c for c in provider.rec.calls if c.step == "normalize"]
    assert [c.max_tokens for c in intake] == [4000, 8000, 16000]
    [t1] = [t for t in state.turns if t.n == 1]
    assert t1.status == "ok" and "no answer text" in t1.errors[0]
    # At low effort the retries cap the reasoning at half the budget instead.
    assert [(c.effort, c.reasoning_cap) for c in intake] == [("low", None), ("low", 4000), ("low", 8000)]


def test_no_text_cut_off_is_retried_at_a_lower_effort_with_a_note(tmp_path):
    """Run 20261216-155108 (P02): market_pricing reasoned through 8K, 16K and 32K tokens at medium
    effort and never answered. A bigger budget alone does not stop that: the retry reasons one
    effort level lower, then with a reasoning cap, and is told why. The reasoning's end is kept."""
    cut = {"n": 0}

    def scenario(phase, step, agent, user, r):
        if step == "normalize" and cut["n"] < 2:
            cut["n"] += 1
            return CUT_OFF
        return None

    roster = ROSTER.model_copy(update={"agents": [
        a.model_copy(update={"reasoning_effort": "high", "max_tokens": 12000}) if a.id == "chair" else a for a in ROSTER.agents
    ]})
    provider = FakeProvider(scenario)
    state = RunState(run_id="test", pack_id="sha256:test", idea="a white clay mask", idea_source="text")
    pack = make_pack().model_copy(update={"roster": roster})
    asyncio.run(run_idea(provider, pack, state, tmp_path))
    intake = [c for c in provider.rec.calls if c.step == "normalize"]
    assert [(c.max_tokens, c.effort, c.reasoning_cap) for c in intake] == [
        (12000, "high", None), (24000, "medium", None), (32000, "low", None)
    ]
    notes = ["spent its whole output budget reasoning" in c.messages[-1][1] for c in intake]
    assert notes == [False, True, True]
    [t1] = [t for t in state.turns if t.n == 1]
    assert "(effort high)" in t1.errors[0] and "(effort medium)" in t1.errors[1]
    assert len(t1.cut_off_reasoning) == 2 and t1.cut_off_reasoning[0].endswith("Going round in circles.")


def test_a_fresh_retry_keeps_the_last_rejection(tmp_path):
    """Run 20261218-121433 (P01): attempt 1 was rejected, attempt 2 was cut off and retried from the
    clean messages, so attempt 3 never saw the problems and repeated them. A fresh retry carries the
    last rejection's problems as a note (without the rejected reply, which made attempt 2 too long)."""
    calls = {"n": 0}

    def scenario(phase, step, agent, user, r):
        if step != "normalize":
            return None
        calls["n"] += 1
        if calls["n"] == 1:
            r["numbers"] = [{**number("n1", 1.0), "source": ""}]
            return None
        if calls["n"] == 2:
            return CUT_OFF
        return None

    state, provider = run(scenario, tmp_path)
    intake = [c for c in provider.rec.calls if c.step == "normalize"]
    assert len(intake) == 3 and intake[1].retry and not intake[2].retry
    note = intake[2].messages[-1][1]
    assert "was rejected. Avoid these problems" in note and "has an empty source" in note
    assert "spent its whole output budget reasoning" in note
    assert all("Avoid these problems" not in m for _, m in intake[2].messages[:-1])
    [t1] = [t for t in state.turns if t.n == 1]
    assert t1.status == "ok"


def test_every_finished_turn_is_appended_to_the_journal(tmp_path):
    """The state is saved only when the run ends; turns.jsonl lets a failed turn be read before that."""
    state, _ = run(lambda *a: None, tmp_path)
    lines = (tmp_path / "turns.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["n"] for line in lines] == [t.n for t in state.turns]


def test_critic_schema_names_only_experts_and_the_critic():
    schema = strict_json_schema(message_model(step_spec(D, "review", "critic")))
    field = with_issue_targets(schema, ["critic", "raw_material"])["properties"]["issues_opened"]["items"]["properties"]["against_agent"]
    assert field["anyOf"] == [{"type": "string", "enum": ["critic", "raw_material"]}, {"type": "null"}]


def test_broken_reply_is_asked_again_fresh_with_floor_and_deadline(tmp_path):
    broken = {"n": 0}

    def scenario(phase, step, agent, user, r):
        if step == "normalize" and broken["n"] == 0:
            broken["n"] += 1
            return '{"summary": "Th'  # a stalled upstream gave up mid-reply
        return None

    state, provider = run(scenario, tmp_path)
    intake = [c for c in provider.rec.calls if c.step == "normalize"]
    assert len(intake) == 2 and not intake[1].retry and intake[1].messages == intake[0].messages
    [t1] = [t for t in state.turns if t.n == 1]
    assert t1.status == "ok" and "broken reply" in t1.errors[0]
    # The token floor applies to old rosters at turn time (fake agents have 1000 at low effort).
    assert {c.max_tokens for c in provider.rec.calls} == {4000}
    assert {c.timeout for c in provider.rec.calls} == {180.0}


def test_request_deadline_bounds_a_stalled_call():
    import httpx

    from tai.inference import InferenceError, Message
    from tai.inference.openrouter import OpenRouterProvider

    async def stall(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json={})

    async def go() -> None:
        provider = OpenRouterProvider("k", transport=httpx.MockTransport(stall))
        provider._supported = {}
        with pytest.raises(InferenceError, match="no reply within"):
            await provider.chat_model("m/x").complete(ChatRequest(messages=[Message.user("hi")], timeout=0.05))
        await provider.aclose()

    asyncio.run(go())



# --- the verdict rule, the wording checks, sources, outputs ------------------------------------


def _issue(id: str, severity: str, status: str, about: str = "idea") -> Issue:
    return Issue(id=id, phase=D, title=id, detail="d", severity=severity, opened_by="critic", against_agent="raw_material", status=status, about=about)


def test_label_follows_the_issue_list():
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    assert state.computed_label() == "valid"
    state.issues = [_issue("I1", "minor", "open"), _issue("I2", "blocking", "open", about="record")]
    assert state.computed_label() == "valid"  # minor and record issues never decide the label
    state.issues.append(_issue("I3", "blocking", "data_gap"))
    assert state.computed_label() == "valid_with_changes"  # missing data: a change (a test) settles it
    state.issues.append(_issue("I4", "blocking", "infeasible"))
    assert state.computed_label() == "not_valid"
    state.issues = [_issue("I3", "blocking", "resolved")]
    assert state.computed_label() == "valid"
    state.screen_fails = [{"agent": "raw_material", "critic_reason": "r", "checks": []}]
    assert state.computed_label() == "not_valid"


def test_infeasible_needs_a_fact_and_ends_with_the_critics_review():
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues = [_issue("I1", "blocking", "open"), _issue("I2", "minor", "open")]
    state.numbers = {
        "t001.n1": LedgerNumber(id="t001.n1", label="Fe2O3", value=4.5, unit="%", kind="fact", source="data/notes.md", by_agent="x", turn=1),
        "t001.n2": LedgerNumber(id="t001.n2", label="whiteness", value=None, unit="%", kind="missing", source="none", by_agent="x", turn=1),
    }

    def upd(issue, nums, rules=None, agent="raw_material"):
        msg = {"issue_updates": [{"issue_id": issue, "status": "infeasible", "note": "n", "number_ids": nums}]}
        return state.check_message(msg, agent, ids, rules or TurnRules())

    assert upd("I1", ["t001.n1"]) == []
    assert "missing data is a `data_gap`" in upd("I1", ["t001.n2"])[0]
    assert "only a blocking issue" in upd("I2", ["t001.n1"])[0]
    assert "final review is over" in upd("I1", ["t001.n1"], TurnRules(allow_infeasible=False))[0]
    state.issues[0].status = "infeasible"
    msg = {"issue_updates": [{"issue_id": "I1", "status": "answered", "note": "n", "number_ids": []}]}
    assert "only the critic can reopen" in state.check_message(msg, "raw_material", ids, TurnRules())[0]
    msg = {"issue_updates": [{"issue_id": "I1", "status": "open", "note": "the facts do not rule it out", "number_ids": []}]}
    assert state.check_message(msg, "critic", ids, TurnRules()) == []


def test_decision_must_cover_the_issues_and_keep_to_plain_findings():
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues = [_issue("I1", "blocking", "data_gap"), _issue("I2", "blocking", "open"), _issue("I3", "minor", "resolved"),
                    _issue("I4", "minor", "open", about="record")]
    state.numbers["t001.n1"] = LedgerNumber(id="t001.n1", label="Fe2O3", value=4.5, unit="%", kind="fact", source="data/notes.md", by_agent="x", turn=1)
    rules = TurnRules(positions_for=frozenset({"raw_material"}))
    position = {"agent": "raw_material", "stance": "valid_with_changes", "statement": "Holds once tested.", "number_ids": []}

    def check(reasons, changes):
        return state.check_message({"decision": {"reasons": reasons, "changes": changes, "positions": [position]}}, "chair", ids, rules)

    good_reason = {"finding": "Iron oxide at 4.5 % colours the clay grey-beige.", "issue_ids": ["I1", "I2"], "number_ids": ["t001.n1"]}
    good_change = {"type": "lab_test", "action": "Test whiteness and heavy metals in an accredited lab.", "issue_ids": ["I1", "I2"], "number_ids": []}
    assert check([good_reason], [good_change]) == []
    errors = check([{**good_reason, "issue_ids": ["I1"]}], [{**good_change, "issue_ids": ["I1", "I3"]}])
    assert any("must cite ['I2']" in e for e in errors)  # reasons miss I2
    assert any("cites ['I3'], which are not standing" in e for e in errors)
    assert any("missing ['I2']" in e for e in errors)  # changes miss I2
    assert any("record issues" in e for e in check([{**good_reason, "issue_ids": ["I1", "I2", "I4"]}], [good_change]))
    # A screen-fail explanation keeps record issues out too (sample C rerun, 13.12: the reasons cited two).
    explain = {"explanation": {"reasons": [{**good_reason, "issue_ids": ["I1", "I4"]}]}}
    assert any("['I4'] are record issues" in e for e in state.check_message(explain, "chair", ids, TurnRules()))
    # Wording: verdict words, ids and agents in the text, hedges, figures without a cited number.
    bad = {"finding": "Not valid: raw_material says I2 may fail at 105 degrees (t001.n1).", "issue_ids": ["I1", "I2"], "number_ids": ["t001.n1"]}
    errors = [e for e in check([bad], [good_change]) if e.startswith("wording: ")]
    text = " ".join(errors)
    assert "verdict word 'Not valid'" in text and "'I2'" in text and "'raw_material'" in text and "'t001.n1'" in text
    assert "hedges with 'may'" in text and "['105']" in text
    # A label of not_valid takes no changes; one of valid needs none either.
    state.issues[1].status = "infeasible"
    assert any("changes must be empty" in e for e in check([{**good_reason, "issue_ids": ["I2"]}], [good_change]))


def test_lint_quantities_codes_and_counts():
    from tai.run.lint import lint

    ok = lint("Meets GOST 33487-2015 and EQ-0015 at 4.5 % iron, in 3 tests since 2024.", "x", max_words=40, cited=[4.49999])
    assert ok == []
    assert "['12.5']" in lint("Costs 12.5 USD per pack.", "x", max_words=40, cited=[12.0])[0]
    assert "has 5 words" in lint("one two three four five", "x", max_words=4)[0]
    assert "Cyrillic" in lint("Соответствует ГОСТ", "x", max_words=9)[0]


def test_fact_sources_are_completed_and_checked():
    ids = {a.id for a in ROSTER.agents}
    files = {"data/02_raw_material.md": "...", "market/02_raw_material.md": "...", "data/04_market/markets.csv": "..."}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="data/01_product_profiles/P01_mask.md")
    rules = TurnRules(files=files)

    def num(**kw):
        return {"numbers": [{**number("n1", 1.0), **kw}]}

    # A figure from the prompt cites `prompt`, never where the prompt came from.
    for given in ("input, section 3", "the idea text, section 3", "Prompt, section 3"):
        msg = num(source=given)
        assert state.normalize_message(msg, "chair", ids, rules)
        assert msg["numbers"][0]["source"] == "prompt, section 3" and state.check_message(msg, "chair", ids, rules) == []
    # A file named without its folder gets its path only when one document has that name.
    msg = num(source="markets.csv, row 2")
    state.normalize_message(msg, "market_pricing", ids, rules)
    assert msg["numbers"][0]["source"] == "data/04_market/markets.csv, row 2"
    msg = num(source="02_raw_material.md, parameter table")
    state.normalize_message(msg, "raw_material", ids, rules)
    assert "not among the documents" in state.check_message(msg, "raw_material", ids, rules)[0]
    msg = num(source="data/02_raw_material.md, parameter table")
    state.normalize_message(msg, "raw_material", ids, rules)
    assert msg["numbers"][0]["source"] == "data/02_raw_material.md, parameter table"
    assert state.check_message(msg, "raw_material", ids, rules) == []
    assert "not among the documents" in state.check_message(num(source="data/prices.csv"), "raw_material", ids, rules)[0]
    assert "names no document" in state.check_message(num(source="industry knowledge"), "raw_material", ids, rules)[0]
    assert "must say how it is worked out" in state.check_message(num(kind="inference", source="t001.n1"), "raw_material", ids, rules)[0]


def test_input_ids():
    from tai.run.outputs import derive_input_id

    assert derive_input_id("data/01_product_profiles/P01_face_clay_mask.md") == "P01"
    assert derive_input_id("sample:b") == "IDEA-B"
    assert derive_input_id("text") == "IDEA"
    assert derive_input_id("ideas/new cat litter.md") == "IDEA-NEW-CAT-LITTER"


def test_wording_problems_are_accepted_on_the_last_attempt(tmp_path):
    def hedging_chair(phase, step, agent, user, r):
        if step == "decide":
            for reason in r["decision"]["reasons"]:
                reason["finding"] = "The price may be too high."

    state, _ = run(hedging_chair, tmp_path, debate={"max_rounds": 1})
    assert state.status == "done", state.error
    [decide] = [t for t in state.turns if t.step == "decide"]
    assert decide.attempts == 3 and decide.warnings and decide.warnings[0].startswith("wording: ")
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["reasons"][0]["finding"] == "The price may be too high."


# --- regressions from the determinism review (docs/harness-determinism.md) ---------------------


def test_screen_result_is_derived_and_a_fail_needs_a_fact():
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    assert "result" not in message_model(step_spec(S, "checks", "raw_material")).model_fields["screen_check"].annotation.model_fields
    whiteness = {**number("n1", None, "Whiteness"), "kind": "missing", "explanation": "a whiteness test"}

    def check(kind_number):
        msg = {"numbers": [kind_number], "screen_check": {"checks": [
            {"constraint": "white", "status": "fail", "evidence": "e", "number_ids": ["n1"], "would_stop_idea": True}]}}
        return state.check_message(msg, "raw_material", ids, TurnRules())

    assert any("a fail needs a `fact` or `inference`" in e for e in check(whiteness))
    assert check(number("n1", 4.5)) == []
    msg = {"numbers": [], "screen_check": {"checks": []}}
    assert any("one entry per hard constraint" in e for e in state.check_message(msg, "raw_material", ids, TurnRules()))


def test_a_failed_check_fails_the_screen_whatever_the_reply_says(tmp_path):
    def scenario(phase, step, agent, user, r):
        screen_fail(phase, step, agent, user, r)
        if step == "checks" and agent == "regulatory":  # one passing and one failing check
            r["numbers"] = [number("n1", 9.0, "Lead")]
            r["screen_check"]["checks"] = [
                {"constraint": "labelling", "status": "pass", "evidence": "ok", "number_ids": [], "would_stop_idea": True},
                {"constraint": "lead limit", "status": "fail", "evidence": "too high", "number_ids": ["n1"], "would_stop_idea": True},
            ]
        if step == "critic_review" and phase == "screen":
            r["fail_reviews"] = [{"agent": a, "fixable_by_change": False, "confirmed": a == "raw_material", "reason": "r"} for a in ("regulatory", "raw_material")]

    state, provider = run(scenario, tmp_path)
    review = next(c for c in first_attempts(provider) if c.step == "critic_review")
    assert "`regulatory`" in review.messages[-1][1] and "`raw_material`" in review.messages[-1][1]
    assert [f["agent"] for f in state.screen_fails] == ["raw_material"]


def test_chair_data_gap_only_on_a_standing_issue():
    ids = {a.id for a in ROSTER.agents}
    state = _state_with_issue("infeasible")
    msg = {"moderation": {"notes": [], "assignments": [], "issue_updates": [{"issue_id": "I1", "status": "data_gap", "note": "n"}],
                          "route": None, "next": {"action": "continue", "agent": None}}}
    rules = TurnRules(members=frozenset(ids))
    assert any("only an open or answered issue" in e for e in state.check_message(msg, "chair", ids, rules))
    state.issues[0].status = "open"
    # A data gap cites the missing value that would settle it (soft: accepted on the last attempt).
    assert any(e.startswith("soft: ") and "missing" in e for e in state.check_message(msg, "chair", ids, rules))
    state.numbers["t001.n1"] = LedgerNumber(id="t001.n1", label="Lead", value=None, unit="mg/kg", kind="missing", source="none",
                                            explanation="a lead test", by_agent="x", turn=1)
    msg["moderation"]["issue_updates"][0]["number_ids"] = ["t001.n1"]
    assert state.check_message(msg, "chair", ids, rules) == []
    assert any("settled" in e for e in state.check_message(msg, "chair", ids, TurnRules(members=frozenset(ids), phase=P)))


def test_issues_from_before_the_plan_are_settled():
    ids = {a.id for a in ROSTER.agents}
    state = _state_with_issue("answered")  # a debate issue
    state.numbers["t001.n1"] = LedgerNumber(id="t001.n1", label="Fe2O3", value=4.5, unit="%", kind="fact", source="data/notes.md", by_agent="x", turn=1)
    plan = TurnRules(phase=P)
    msg = {"issue_updates": [{"issue_id": "I1", "status": "resolved", "note": "the plan covers it", "number_ids": []}]}
    assert state.normalize_message(msg, "critic", ids, plan) and msg["issue_updates"][0]["status"] == "answered"
    assert state.check_message(msg, "critic", ids, plan) == []
    state.apply_turn(_record(9, "critic"), msg)
    assert state.issue("I1").status == "answered" and state.issue("I1").history[-1].action == "note"
    # Nobody marks an issue infeasible in the plan, not even one the plan opened.
    state.issues.append(Issue(id="I2", phase=P, title="t", detail="d", severity="blocking", opened_by="critic", against_agent="raw_material"))
    msg = {"issue_updates": [{"issue_id": "I2", "status": "infeasible", "note": "n", "number_ids": ["t001.n1"]}]}
    assert any("can no longer be set" in e for e in state.check_message(msg, "raw_material", ids, plan))


def test_final_answers_cannot_change_issues():
    fields = message_model(step_spec(V, "final_answer", "raw_material")).model_fields
    assert "issue_updates" not in fields and "issues_opened" not in fields and "numbers" in fields and "claims" in fields


def test_a_planner_that_delivers_nothing_fails_the_run(tmp_path):
    def broken_economics(phase, step, agent, user, r):
        if step == "drafts" and agent == "unit_economics":
            return "not json"

    with pytest.raises(RunFailed):
        run(broken_economics, tmp_path)
    state = RunState.load(tmp_path)
    assert state.status == "failed" and "no section from ['unit_economics']" in state.error
    assert not (tmp_path / "plan.json").exists()
    assert "## Plan at a glance" not in (tmp_path / "brief.md").read_text()


def test_a_planner_cannot_be_skipped_before_it_drafts(tmp_path):
    def skip_early(phase, step, agent, user, r):
        if phase == "plan" and step == "moderate" and not user.endswith("#RETRY"):
            r["moderation"]["next"] = {"action": "skip_agent", "agent": "market_pricing"}

    state, provider = run(skip_early, tmp_path, debate={"max_rounds": 1})
    assert state.status == "done", state.error
    rejected = [t for t in state.turns if t.phase == P and t.step == "moderate" and t.errors]
    assert rejected and "skip_agent must name one of" in rejected[0].errors[0]
    assert "market_pricing" in [c.agent for c in first_attempts(provider) if c.step == "drafts"]


def test_a_blocker_left_by_the_plan_under_a_valid_verdict_fails_the_run(tmp_path):
    def plan_blocker(phase, step, agent, user, r):
        if phase == "plan" and step == "critic_review":
            r["issues_opened"] = [{"title": "Line cannot reach the target", "detail": "d", "severity": "blocking", "about": "idea", "against_agent": "raw_material"}]

    with pytest.raises(RunFailed):
        run(plan_blocker, tmp_path, debate={"max_rounds": 1})
    state = RunState.load(tmp_path)
    assert state.verdict_label == "valid" and "differs from the published one" in state.error


def test_local_number_ids_that_collide_are_rejected():
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    msg = {"numbers": [number("n1", 1.0), number("t001.n1", 2.0)]}
    assert any("collide as ['t001.n1']" in e for e in state.check_message(msg, "raw_material", set(), TurnRules(turn=1)))
    assert state.check_message(msg, "raw_material", set(), TurnRules(turn=2)) == []


def test_lint_small_figures_with_units_need_a_citation():
    from tai.run.lint import lint

    assert lint("Cost is 7 USD.", "x", max_words=40)
    assert lint("Cost is 25kg.", "x", max_words=40)
    assert lint("Costs $7 per pack.", "x", max_words=40)
    assert lint("Cost is 7 USD.", "x", max_words=40, cited=[7.0]) == []
    assert lint("Run 3 tests in 2 labs since 2024.", "x", max_words=40) == []


# --- the plan fields' contract: one rule per text, typed claims and prices ---------------------


def _filled(schema: dict[str, Any]) -> Any:
    """Like `minimal`, but every list has one item and every nullable text is a string."""
    if "anyOf" in schema:
        return _filled(next(o for o in schema["anyOf"] if o != {"type": "null"}))
    if schema.get("type") == "array":
        return [_filled(schema["items"])]
    if schema.get("type") == "object":
        return {k: _filled(v) for k, v in schema["properties"].items()}
    return minimal(schema)


def _at(node: Any, path: str) -> tuple[Any, Any]:
    """(parent, key) of a dotted path with [k] indexes, below its first part."""
    parts = re.findall(r"\.(\w+)|\[(\d+)\]", path[path.index("."):])
    keys = [int(i) if i else name for name, i in parts]
    for k in keys[:-1]:
        node = node[k]
    return node, keys[-1]


def test_every_text_rule_is_shown_to_the_model_and_checked():
    from tai.orchestrator.phases import PLAN_FIELDS
    from tai.run.schema import Decision, PlanOutline, prose_fields, section_model

    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.numbers["t001.n1"] = LedgerNumber(id="t001.n1", label="price", value=4.5, unit="USD", kind="fact", source="data/notes.md", by_agent="x", turn=1)
    for key, model in [("section", section_model(PLAN_FIELDS)), ("decision", Decision), ("plan", PlanOutline)]:
        schema = strict_json_schema(model)
        sample = _filled(schema)
        found = prose_fields(model, sample, key)
        assert found, key
        for _, where, rule, _ in found:
            # The model sees the cap ...
            sub, k = _at(schema, where.replace("[0]", ".items").replace(".", ".properties.").replace(".properties.items", ".items"))
            assert f"At most {rule.max_words} words." in sub[k]["description"], where
            # ... and the checker enforces exactly that cap.
            parent, k = _at(sample, where)
            parent[k] = " ".join(["word"] * rule.max_words)
            ok = [e for e in state.check_message({key: sample}, "chair", set(), TurnRules()) if where + " has" in e]
            parent[k] = " ".join(["word"] * (rule.max_words + 1))
            bad = [e for e in state.check_message({key: sample}, "chair", set(), TurnRules()) if where + " has" in e]
            parent[k] = "word"
            assert not ok and bad and f"keep it to {rule.max_words}" in bad[0], (where, bad)


def test_claims_are_typed_and_prices_have_an_honest_gap():
    from tai.run.schema import section_model

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.numbers["t001.n1"] = LedgerNumber(id="t001.n1", label="price", value=4.5, unit="USD", kind="fact", source="data/notes.md", by_agent="x", turn=1)
    state.numbers["t001.n2"] = LedgerNumber(id="t001.n2", label="price", value=None, unit="USD", kind="missing", source="none", explanation="a quote", by_agent="x", turn=1)
    section_model(("claims", "competitor_prices")).model_validate({
        "claims": {"allowed_claims": [{"claim": "Cleansing face mask powder", "condition": None, "number_ids": []}],
                   "claims_to_avoid": [{"claim": "Detox", "why": "Unsubstantiated", "number_ids": []}]},
        "competitor_prices": {"number_ids": [], "gap": "No face-mask price in the data."},
    })

    def check(prices):
        return state.check_message({"section": {"competitor_prices": prices}}, "market_pricing", ids, TurnRules())

    assert check({"number_ids": ["t001.n1"], "gap": None}) == []
    assert check({"number_ids": [], "gap": "No comparable retail price; a shelf check would give it."}) == []
    assert any("not facts" in e for e in check({"number_ids": ["t001.n2"], "gap": None}))
    assert any("no price and no `gap`" in e for e in check({"number_ids": [], "gap": None}))
    # Ids and verdict words in a claim are still caught, on the claim itself.
    msg = {"section": {"claims": {"allowed_claims": [{"claim": "CONDITIONAL: white clay (t001.n1)", "condition": None, "number_ids": []}], "claims_to_avoid": []}}}
    errors = " ".join(state.check_message(msg, "market_pricing", ids, TurnRules()))
    assert "allowed_claims[0].claim uses the verdict word" in errors and "'t001.n1'" in errors


def test_plan_section_slips_are_fixed_before_the_checks():
    """Run 20261218 (P01): two planners lost their sections, and the run its plan, on slips whose
    intent was clear: per-100 g prices worked out from the data's pack prices listed as competitor
    prices, data ids like 'EQ-0006 / EQ-0002' or 'not listed', and ledger numbers copied into `numbers`."""
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")

    def put(id, value, unit, kind, source, turn=11):
        state.numbers[id] = LedgerNumber(id=id, label=id, value=value, unit=unit, kind=kind, source=source,
                                         explanation="" if kind == "fact" else "why", by_agent="market_pricing", turn=turn)

    put("t011.n14", 50.0, "RUB/pack", "fact", "data/market.csv, row 'Brand A'")
    put("t011.n14b", 100.0, "RUB/pack", "fact", "data/market.csv, row 'Brand A'")
    put("t011.n15", 10.0, "RUB/100 g", "inference", "t011.n14, n14b")
    put("t011.n16", 500.0, "g", "fact", "data/market.csv, row 'Brand A'")
    put("t011.n17", 65.0, "applications/pack", "inference", "t011.n16")
    put("t011.n18", 80.0, "RUB/USD", "assumption", "general industry knowledge")
    put("t011.n19", 300.0, "RUB/pack", "fact", "prompt, price section")
    put("t011.n20", 1.5, "RUB/g", "inference", "t011.n19")
    files = {"data/market.csv": "id,name\nEQ-0006,Mill\nEQ-0002,Mill\n"}
    rules = TurnRules(phase=PhaseId.PLAN, turn=60, files=files)
    msg = {
        "numbers": [{**number("t011.n14", 50.0), "unit": "RUB/pack", "kind": "fact"},
                    {**number("t011.n16", 250.0), "unit": "g"}],
        "section": {
            "competitor_prices": {"number_ids": ["t011.n15", "t011.n14", "t011.n17", "t011.n18", "t011.n20"], "gap": None},
            "equipment": [
                {"name": "Mill", "data_id": "EQ-0006 / EQ-0002", "number_id": "t011.n14"},
                {"name": "Dryer", "data_id": "not listed", "number_id": "t011.n14"},
                {"name": "Mill", "data_id": "EQ-0002", "number_id": "t011.n14"},
            ],
        },
    }
    changes = state.normalize_message(msg, "market_pricing", ids, rules)
    # The inference cites the data's prices it rests on; a prompt price, a count and an assumption are not competitor prices.
    assert msg["section"]["competitor_prices"]["number_ids"] == ["t011.n14", "t011.n14b"]
    assert [e["data_id"] for e in msg["section"]["equipment"]] == ["EQ-0006", None, "EQ-0002"]
    # An unchanged copy of a ledger number is dropped; a changed one stays, for the checks to report.
    assert [n["id"] for n in msg["numbers"]] == ["t011.n16"]
    assert len(changes) == 1 + 4 + 2
    errors = state.check_message(msg, "market_pricing", ids, rules)
    assert any("already a ledger id" in e for e in errors) and not any("not facts" in e or "not in the data" in e for e in errors)


def test_an_assumed_money_figure_needs_its_basis():
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")

    def check(source):
        n = {"id": "n1", "label": "price per pack", "value": 3.0, "unit": "USD/pack", "kind": "assumption", "source": source, "explanation": "below competitors"}
        return state.check_message({"numbers": [n], "section": {"price_per_unit": {"number_id": "n1"}}}, "market_pricing", ids, TurnRules())

    assert any("must say in its `source`" in e for e in check("none"))
    assert check("competitor prices t001.n1, t001.n3") == []
    # The data has no machine prices: an estimate from general knowledge is allowed, labelled (13.12).
    from tai.orchestrator.phases import GENERAL_KNOWLEDGE, MONEY_ESTIMATES, PHASE_BY_ID
    from tai.run.outputs import _kind_text

    assert check(GENERAL_KNOWLEDGE) == []
    assert _kind_text({"kind": "assumption", "source": GENERAL_KNOWLEDGE}) == "assumption (general knowledge)"
    assert _kind_text({"kind": "assumption", "source": "competitor prices t001.n1"}) == "assumption"
    # Planners, the critic and the chair (through the phase purpose) all get the same rule.
    for step in ("drafts", "revise", "critic_review", "critic_rereview"):
        assert MONEY_ESTIMATES in step_spec(PhaseId.PLAN, step, "critic" if "critic" in step else "market_pricing").task
    assert MONEY_ESTIMATES in PHASE_BY_ID[PhaseId.PLAN].purpose


def test_the_capacity_target_and_the_price_are_choices_not_readings():
    """P06, 14.12: the plan's target was PL-0002's nameplate 10 t/h, labelled fact. The line's rate
    is a fact; the target chosen from it is not, and it is an output per day or per year."""
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.numbers["t003.n7"] = LedgerNumber(id="t003.n7", label="PL-0002 line capacity", value=10.0, unit="t/h", kind="fact",
                                            source="data/03_equipment/production_lines.csv, PL-0002", by_agent="x", turn=3)

    def check(field, n=None, ref="n1"):
        msg = {"numbers": [n] if n else [], "section": {field: {"number_id": ref, "why": "w"}}}
        return " ".join(state.check_message(msg, "raw_material", ids, TurnRules()))

    errors = check("capacity_target", ref="t003.n7")
    assert "the plan's choice" in errors and "per day, week, month or year" in errors
    rate = {"id": "n1", "label": "target", "value": 112.0, "unit": "t/day", "kind": "inference",
            "source": "t003.n7", "explanation": "10 t/h, 16 h a day, 70 % utilisation"}
    assert check("capacity_target", rate) == ""
    for unit in ("t/year", "t/a", "packs per month", "tpa", "t/d"):
        assert check("capacity_target", {**rate, "unit": unit}) == "", unit
    assert "per day, week, month or year" in check("capacity_target", {**rate, "unit": "t/h"})
    # A figure the prompt gives may be a fact.
    assert check("capacity_target", {**rate, "kind": "fact", "source": "prompt, section 2", "explanation": ""}) == ""
    price = {"id": "n1", "label": "price", "value": 3.0, "unit": "USD/kg", "kind": "fact", "source": "data/prices.csv, row 4", "explanation": ""}
    assert "the plan's choice" in check("price_per_unit", price)
    assert "the plan's choice" not in check("price_per_unit", {**price, "source": "prompt"})
    assert "the plan's choice" not in check("price_per_unit", {**price, "source": "attachments/targets.md, budget"})


def test_a_capex_estimate_is_not_set_from_the_budget():
    """Bench 15.12: P07 revised its CAPEX to 390 000 USD under a 400 000 limit, sample B to 57 000
    under 60 000, both citing the budget in `source`."""
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.numbers["t004.n1"] = LedgerNumber(id="t004.n1", label="Board equipment budget limit", value=400000.0, unit="USD",
                                            kind="fact", source="attachments/board_note.md, budget", by_agent="x", turn=4)
    state.numbers["t009.n2"] = LedgerNumber(id="t009.n2", label="Calciner rating", value=1.0, unit="t/h",
                                            kind="fact", source="data/equipment.csv, EQ-0004", by_agent="x", turn=9)

    def check(source):
        n = {"id": "n1", "label": "CAPEX", "value": 390000.0, "unit": "USD", "kind": "assumption", "source": source,
             "explanation": "pilot train"}
        return " ".join(state.check_message({"numbers": [n], "section": {"capex": {"number_id": "n1"}}}, "unit_economics", ids, TurnRules()))

    assert "the manager's spending limit" in check("general industry knowledge, not in the data; t004.n1 board budget limit")
    assert check("general industry knowledge, not in the data; t009.n2 calciner rating") == ""
    assert check("general industry knowledge, not in the data") == ""


def test_the_brief_title_names_no_id_or_file():
    from tai.run.lint import WORDING
    from tai.run.outputs import product_name

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="data/profiles/P06_waterproofing_construction.md", input_id="P06")

    def check(title):
        return state.check_message({"brief": {"title": title}}, "chair", ids, TurnRules())

    heading = "P06_waterproofing_construction - Const Water Proof Classic: Bentonite additive for stabilization of road soil"
    for bad in (heading, "Const Water Proof Classic (P06_waterproofing_construction)",
                "Road soil stabilizer from waterproofing.md", "P06 road soil stabilizer"):
        errors = check(bad)
        assert errors and all(e.startswith(WORDING) for e in errors), bad  # accepted on the last attempt
    assert check("Bentonite road soil stabilizer") == []
    assert "has 15 words; keep it to 12" in " ".join(check("A bentonite additive that stabilizes road soil for builders in dry regions of the south"))
    # The safety net when such a title is accepted on the last attempt.
    assert product_name(heading, "P06") == "Const Water Proof Classic: Bentonite additive for stabilization of road soil"
    assert product_name("Const Water Proof Classic (P06_waterproofing_construction)", "P06") == "Const Water Proof Classic"
    assert product_name("Road soil stabilizer from P06_waterproofing_construction.md", "P06") == "Road soil stabilizer"
    assert product_name("P04: P04 Sulfur fertilizer", "P04") == "Sulfur fertilizer"
    assert product_name("Idea for a white clay mask", "IDEA") == "Idea for a white clay mask"


def test_brief_fits_one_page_with_whole_entries():
    from tai.run.outputs import BRIEF_MAX_WORDS, render_brief

    long = " ".join(["word"] * 38)
    num = {"id": "t001.n1", "label": "Whiteness", "value": None, "unit": "%", "kind": "missing", "source": "none", "what_would_resolve_it": "a test"}
    verdict = {
        "input_id": "P01", "verdict": "valid_with_changes", "method": "chair",
        "reasons": [{"effect": "must_be_settled", "finding": f"Reason {k} {long}", "number_ids": [num["id"]]} for k in range(12)],
        "changes_needed": [{"type": "lab_test", "action": f"Change {k} {long}"} for k in range(12)],
        "blocking_issues": [{"title": f"Issue {k} title", "status": "data_gap"} for k in range(12)],
        "missing_data": {"number_ids": [f"t002.n{k}" for k in range(30)]},
        "numbers": [num] + [{**num, "id": f"t002.n{k}", "label": f"Unknown {k}"} for k in range(30)],
        "positions": [{"agent": "raw_material", "stance": "valid_with_changes", "statement": "x"}],
        "critic_final_opinion": {"label": "valid_with_changes"}, "agents": [],
    }
    state = RunState(run_id="t", pack_id="p", idea="a white clay mask", idea_source="text")
    brief = render_brief(state, verdict, None)
    assert len(brief.split()) <= BRIEF_MAX_WORDS
    for section in ("## Why", "## Changes needed", "## Blocking issues", "## What we don't know", "**Team leanings:** 1 expert leans"):
        assert section in brief
    shown = [line for line in brief.splitlines() if line.startswith("- **Must be settled first.** ")]
    assert shown and all(line.endswith(long) for line in shown)  # whole findings, no figures for missing numbers
    assert f"- …and {12 - len(shown)} more in verdict.json." in brief and "missing (missing)" not in brief

    # A blocking issue the plan raised is on the page (sample A, 13.12: CAPEX over the idea's limit).
    money = {"value": 650000, "unit": "USD", "kind": "assumption", "source": "general industry knowledge, not in the data"}
    plan = {
        "capacity_target": money, "process_steps": [],
        "packaging": {"pack_size": money, "form": "bag"},
        "finance": {"price_per_unit": money, "sales_volume": money, "cost_per_unit": money, "capex": money, "payback_months": money,
                    "competitor_prices": [], "competitor_prices_gap": None},
        "open_issues": [{"title": f"Plan blocker {k}", "severity": "blocking"} for k in range(3)]
        + [{"title": "A minor one", "severity": "minor"}],
    }
    brief = render_brief(state, verdict, plan)
    assert "- **Open in the plan:** Plan blocker 0; Plan blocker 1; …and 1 more in plan.json" in brief
    assert "A minor one" not in brief and "| CAPEX | 650,000 USD | assumption (general knowledge) |" in brief
    assert len(brief.split()) <= BRIEF_MAX_WORDS


def test_the_brief_says_how_far_the_company_is_from_making_it():
    """User decision 15.12 (option C): the label stays as code sets it; the brief adds, under the
    verdict, what it takes this company: new capabilities first, the other work counted, the payback."""
    from tai.run.outputs import render_brief
    from typing import get_args

    from tai.run.schema import ChangeType

    assert "new_capability" in get_args(ChangeType)
    verdict = {
        "input_id": "P07", "verdict": "valid_with_changes", "method": "chair",
        "reasons": [{"effect": "must_be_settled", "finding": "No calcination line.", "number_ids": []}],
        "changes_needed": [
            {"type": "lab_test", "action": "Test the activity."}, {"type": "new_capability", "action": "Add a calcination step."},
            {"type": "lab_test", "action": "Test the pore size."}, {"type": "new_capability", "action": "Obtain automotive approval."},
            {"type": "supplier_quote", "action": "Get a kiln quote."},
        ],
        "blocking_issues": [{"title": "No calcination", "status": "open"}], "missing_data": {"number_ids": []}, "numbers": [], "positions": [],
        "critic_final_opinion": None, "agents": [],
    }
    state = RunState(run_id="t", pack_id="p", idea="a catalyst", idea_source="text")
    payback = {"value": 74, "unit": "months", "kind": "inference", "source": "t040.n2, t040.n3"}
    plan = {"capacity_target": payback, "process_steps": [], "packaging": {"pack_size": payback, "form": "drum"},
            "finance": {"price_per_unit": payback, "sales_volume": payback, "cost_per_unit": payback, "capex": payback, "payback_months": payback,
                        "competitor_prices": [], "competitor_prices_gap": None}, "open_issues": []}
    lines = render_brief(state, verdict, plan).splitlines()
    distance = ("**How far the company is from making it:** 2 new capabilities to add; then 2 lab tests, "
                "1 supplier quote. Payback in the plan: 74 months (inference).")
    assert lines[2].startswith("**Verdict: Valid with changes.**") and lines[4] == distance
    changes = lines.index("## Changes needed")
    assert lines[changes + 1] == "- **New capabilities the company must add:** Add a calcination step."  # listed first
    # Bench 15.12 (P07): machines with no data id are counted by code, and a payback on assumed
    # inputs says so.
    assumed = {**payback, "kind": "assumption", "source": "general industry knowledge, not in the data"}
    plan["equipment"] = [{"name": n, "data_id": d} for n, d in
                         (("Raymond mill", "EQ-0013"), ("Pillaring reactor", None), ("Filter press", None), ("Calciner", ""), ("Bagging line", None))]
    plan["finance"] = {**plan["finance"], "price_per_unit": assumed, "capex": assumed}
    assert ("2 new capabilities to add; 4 machines the documents do not list (Pillaring reactor, Filter press, Calciner, …); "
            "then 2 lab tests, 1 supplier quote. Payback in the plan: 74 months (inference, resting on an assumed price and CAPEX)."
            ) in render_brief(state, verdict, plan)
    # Bench 15.12 (P06): a payback the plan's own blocking issue disputes is not quoted.
    plan["open_issues"] = [{"title": "Payback rests on capacity volume, not demand", "severity": "blocking"},
                           {"title": "A minor one", "severity": "minor"}]
    assert "Payback in the plan: not settled (1 blocking issue still open in the plan)." in render_brief(state, verdict, plan)
    # No capability named and no machine to add: the line says only that (bench 15.12, sample B said
    # "the work uses what the company has" while its plan needed an unlisted machine).
    verdict["changes_needed"] = [{"type": "pilot_trial", "action": "Run a trial."}]
    assert "**How far the company is from making it:** no new capability named; 1 trial." in render_brief(state, verdict, None)
    # Nothing to do (valid, or not_valid with no plan): no line.
    verdict["changes_needed"] = []
    assert "How far the company is" not in render_brief(state, verdict, None)


def test_a_roster_made_for_another_contract_is_refused():
    from tai.bootstrap.pack import PackError, assemble_pack, build_environment

    env = build_environment("test", {"data/notes.md": "Our clay is grey."})
    old = ROSTER.model_copy(update={"contract": ""})
    with pytest.raises(PackError, match="bootstrap a new roster"):
        assemble_pack(env, {}, old)
    assert assemble_pack(env, {}, ROSTER).roster.contract == ROSTER_CONTRACT


# --- the environment, the prompt and the per-run team -----------------------------------------


def test_environment_is_text_only():
    from tai.bootstrap.pack import PackError, build_environment

    env = build_environment("e", {"data/clay.md": "grey", "data/market.csv": "a,b\n1,2"})
    assert sorted(env.files) == ["data/clay.md", "data/market.csv"]
    for files, problem in [
        ({"data/prices.xlsx": "?"}, "only text documents"),
        ({"../clay.md": "x"}, "unsafe path"),
        ({"attachments/a.md": "x"}, "reserved"),
        ({}, "no documents"),
        ({"pack.yaml": "team: {}", "data/clay.md": "x"}, "only text documents"),  # no team configuration file
    ]:
        with pytest.raises(PackError, match=problem):
            build_environment("e", files)


def test_a_prompt_inside_the_environment_is_a_leak():
    from tai.bootstrap.pack import find_leak

    samples = "**Idea C (bad idea test)**\n> White bentonite face powder for premium brands in the EU,\n> snow-white colour is a must.\n\nIdea C is a trap."
    env = {"data/clay.md": "Our clay is grey.", "data/samples.md": samples}
    assert find_leak(env, "white bentonite face powder for premium brands in the EU, snow-white colour is a must.") == "data/samples.md"
    assert find_leak(env, "Grey clay cat litter for Armenia") is None


def test_the_run_gets_the_creators_owners_and_sources():
    from tai.bootstrap.pack import assemble_pack, build_environment

    env = build_environment("e", {"data/rules.md": "r", "data/clay.md": "c"})
    agents = [a.model_copy(update={"sources": ["data/"] if a.id == "regulatory" else ["data/clay.md"]}) for a in ROSTER.agents]
    roster = ROSTER.model_copy(update={"agents": agents, "plan_owners": {**OWNERS, "claims": "regulatory"}})
    pack = assemble_pack(env, {"quote.csv": "price,1"}, roster)
    assert pack.phases.plan.owners["claims"] == "regulatory" and pack.phases.plan.owners["capex"] == "unit_economics"
    assert P in pack.roster.get("regulatory").phases  # an owner always plans
    assert pack.roster.get("regulatory").sources == ["data/clay.md", "data/rules.md"]  # a folder resolves to its files
    assert pack.roster.get("raw_material").sources == ["data/clay.md"] and pack.roster.get("chair").sources == []
    assert pack.files["attachments/quote.csv"] == "price,1"


def test_public_fields_name_no_record_ids():
    """Issue details, screen evidence and the critic's opinion reach verdict.json: no ledger,
    issue or agent ids in their text, and the opinion cites no record issue (13.12)."""
    from tai.run.lint import WORDING

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues += [_issue("I1", "blocking", "open"), _issue("I2", "minor", "open", about="record")]

    def issue(detail, about="idea"):
        msg = {"issues_opened": [{"title": "Whiteness unknown", "detail": detail, "severity": "minor", "about": about}]}
        return state.check_message(msg, "raw_material", ids, TurnRules())

    assert issue("Whiteness of the clay is not in the data.") == []
    for bad in ("Whiteness t003.n1 is not in the data.", "Same problem as I1.", "The raw_material area gave no figure."):
        errors = issue(bad)
        assert len(errors) == 1 and errors[0].startswith(WORDING) and "issues_opened[0].detail" in errors[0]
    assert issue("t003.n1 is cited twice.", about="record") == []  # record issues stay in the agent log

    check = {"constraint": "EU REACH", "status": "unknown", "evidence": "See t002.n4.", "number_ids": [], "would_stop_idea": True}
    assert any("screen_check.checks[0].evidence" in e for e in state.check_message({"screen_check": {"checks": [check]}}, "raw_material", ids, TurnRules()))

    def opinion(text, issue_ids):
        msg = {"final_opinion": {"label": "valid_with_changes", "reasons": [{"text": text, "issue_ids": issue_ids, "number_ids": []}]}}
        return state.check_message(msg, "critic", ids, TurnRules())

    assert opinion("The whiteness test is still open.", ["I1"]) == []
    assert any("record issues" in e for e in opinion("A number is cited twice.", ["I2"]))
    assert any(e.startswith(WORDING) and "final_opinion.reasons[0].text" in e for e in opinion("I1 is still open.", ["I1"]))
    # The own price is a producer price (user decision, 13.12).
    assert "ex-works" in step_spec(PhaseId.PLAN, "critic_review", "critic").task


def test_an_explanation_reason_may_rest_on_an_issue_alone():
    # A reason cites an issue or a number (as in the decision): requiring a number pushed agents
    # to count names into figures ("1 market"). The reason that rules the idea out still needs one.
    ids = {a.id for a in ROSTER.agents}
    state = _state_with_issue("data_gap")
    state.issues[0].severity = "minor"

    def errors(issue_ids, number_ids):
        msg = {"explanation": {"reasons": [{"finding": "No EU regulation is listed.", "issue_ids": issue_ids, "number_ids": number_ids}]}}
        return [e for e in state.check_message(msg, "chair", ids, TurnRules()) if "cites no" in e or "inference" in e]

    assert errors(["I1"], []) == []
    assert any("cites no issue and no number" in e for e in errors([], []))
    state.issues[0].severity, state.issues[0].status = "blocking", "infeasible"
    assert any("no `fact` or `inference`" in e for e in errors(["I1"], []))


def test_the_rules_say_a_name_is_not_a_number():
    from tai.run.context import RULES
    assert "not \\\n" not in RULES and "\"1 market\"" in RULES and "pack file" not in RULES


def test_an_issue_opened_again_becomes_a_note():
    # P06, 14.12: after its question was answered, an expert spoke again in the same step and
    # opened its five issues a second time. The repeat is folded into a note on the first issue.
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues.append(Issue(id="I1", phase=D, title="No production scale stated", detail="d", severity="blocking",
                              opened_by="process", against_agent="process", status="data_gap"))
    state.issues[0].opened_by = "raw_material"
    msg = {"issues_opened": [
        {"title": "No production scale stated.", "detail": "Still no scale; the chair confirmed it.", "severity": "blocking", "about": "idea"},
        {"title": "Packaging not evidenced", "detail": "d", "severity": "minor", "about": "idea"}]}
    changes = state.normalize_message(msg, "raw_material", ids, TurnRules())
    assert any("opened already as I1" in c for c in changes)
    assert [i["title"] for i in msg["issues_opened"]] == ["Packaging not evidenced"]
    assert msg["issue_updates"] == [{"issue_id": "I1", "status": "data_gap", "note": "Still no scale; the chair confirmed it.", "number_ids": []}]
    assert state.check_message(msg, "raw_material", ids, TurnRules()) == []
    state.apply_turn(_record(2, "raw_material"), msg)
    assert len(state.issues) == 2 and state.issue("I1").history[-1].action == "note"
    # Another agent may raise the same title: it is its own finding (the critic merges repeats).
    msg = {"issues_opened": [{"title": "No production scale stated", "detail": "d", "severity": "blocking", "about": "idea"}]}
    assert not state.normalize_message(msg, "regulatory", ids, TurnRules()) and len(msg["issues_opened"]) == 1


def test_the_critic_opinion_needs_a_reason():
    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    msg = {"final_opinion": {"label": "valid_with_changes", "reasons": []}}
    assert any("final_opinion.reasons: give at least one reason" in e for e in state.check_message(msg, "critic", ids, TurnRules()))


def test_the_final_review_merges_one_finding_and_the_brief_has_a_short_title(tmp_path):
    _done_critic.clear()

    def scenario(phase, step, agent, user, r):
        full_run(phase, step, agent, user, r)
        if step == "normalize":
            r["brief"]["title"] = "IDEA_white_clay - White clay mask"
        if phase == "debate" and step == "openings" and agent == "market_pricing":
            # opened before the question and again after the answer: one issue
            r["issues_opened"] = [{"title": "Price basis unclear", "detail": "No basis.", "severity": "minor", "about": "idea"}]
        if step == "critic_final":
            standing = re.search(r"Standing idea issues you may merge as duplicates: (.*)\.", user).group(1)
            if user.endswith("#RETRY"):
                r["duplicates"] = [{"keep": "I2", "merge": ["I3"], "reason": "one price finding"}]
            else:  # a record issue cannot be merged
                r["duplicates"] = [{"keep": "I2", "merge": ["I4"], "reason": "r"}]
            assert "I4" not in standing and "I1" in standing

    state, provider = run(scenario, tmp_path, pick=lambda req: ("unit_economics", 0.9))
    assert state.status == "done", state.error
    assert [i.id for i in state.issues if i.title == "Price basis unclear"] == ["I1"]  # the repeat became a note
    market = first_attempts(provider, "market_pricing")
    assert "(I1): do not open them again" in market[1].messages[-1][1]
    retry = next(c for c in provider.rec.calls if c.retry and c.step == "critic_final")
    assert "I4 cannot be merged now" in retry.messages[-1][1]
    assert (state.issue("I3").status, state.issue("I3").merged_into) == ("duplicate", "I2")
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["blocking_issues"][0]["id"] == "I2" and verdict["blocking_issues"][0]["merged_from"] == [{"id": "I3", "against_agent": "market_pricing"}]
    assert "I3" not in [i["id"] for i in verdict["minor_issues"]]
    assert (tmp_path / "brief.md").read_text().startswith("# IDEA: White clay mask\n")


def test_record_slips_from_the_bench_are_fixed_or_sent_back():
    """Bench 15.12 (sample B verdict.json): a source naming its neighbour by short id, 't per year'
    next to 'h/year', 'Data missing —' in every explanation, one finding as two issues, one missing
    value as two numbers, figures in an issue's detail with no numbers on the issue, data gaps with
    no missing value, and the team's procedure in the text."""
    from tai.run.lint import SOFT, WORDING, word_problems

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    gap = {"id": "n2", "label": "Wholesale price per 5 kg bag in Armenia and Georgia", "value": None, "unit": "USD per bag",
           "kind": "missing", "source": "none", "explanation": "Data missing — lab test needed: distributor quotes"}
    rate = {**number("n3", 20.0, "Packing rate"), "unit": "kg per h"}
    hours = {"id": "n4", "label": "Hours to pack the volume", "value": 15000.0, "unit": "h/year", "kind": "inference",
             "source": "t001.n1, n3", "explanation": "300,000 kg / 20 kg/h, see n3"}
    msg = {"numbers": [gap, rate, hours]}
    state.normalize_message(msg, "unit_economics", ids, TurnRules())
    assert (gap["unit"], rate["unit"]) == ("USD/bag", "kg/h")
    assert gap["explanation"] == "Lab test needed: distributor quotes"
    state.apply_turn(_record(9, "unit_economics"), msg)
    assert state.numbers["t009.n4"].source == "t001.n1, t009.n3" and state.numbers["t009.n4"].explanation.endswith("see t009.n3")

    # The same missing value again, under a new id: cite the one in the ledger.
    again = {"numbers": [{**gap, "id": "n1", "label": "Net wholesale price per 5 kg bag in Armenia and Georgia"}]}
    assert any(e.startswith(SOFT) and "t009.n2" in e for e in state.check_message(again, "market_pricing", ids, TurnRules()))

    # Retail and wholesale, or two countries, are two values (bench 1512c: merged into one number).
    other = {"numbers": [{**gap, "id": "n1", "label": "Retail price per 5 kg bag in Armenia and Georgia"}]}
    assert not any("is the missing value" in e for e in state.check_message(other, "market_pricing", ids, TurnRules()))
    # A label held whole in a longer one is the same value (the dryer gas, recorded twice in bench 1512c).
    state.apply_turn(_record(12, "process"), {"numbers": [{**gap, "id": "n1", "label": "Dryer gas consumption", "unit": "m3/h"}]})
    gas = {"numbers": [{**gap, "id": "n1", "label": "Dryer gas consumption for the listed lines", "unit": "USD/t"}]}
    assert any("is the missing value t012.n1" in e for e in state.check_message(gas, "unit_economics", ids, TurnRules()))

    # One finding split by country: the second title is close to the first.
    two = {"issues_opened": [
        {"title": "Mandatory regulation for cat litter in Armenia", "detail": "None listed.", "severity": "blocking", "about": "idea", "number_ids": []},
        {"title": "Mandatory regulation for cat litter in Georgia", "detail": "None listed.", "severity": "blocking", "about": "idea", "number_ids": []},
    ]}
    errors = state.check_message(two, "regulatory", ids, TurnRules())
    assert len(errors) == 1 and errors[0].startswith(SOFT) and "issues_opened[1]" in errors[0]

    # Screen checks of one constraint split by country (bench 1512c: the repeat of check 0 went unseen).
    split = {"screen_check": {"checks": [
        {"constraint": c, "status": "pass", "evidence": "ok", "number_ids": [], "would_stop_idea": True}
        for c in ("Armenia/EAEU product classification and mandatory standard for cat litter",
                  "Georgia product classification and mandatory standard for cat litter")]}}
    assert any(e.startswith(SOFT) and "checks[1] repeats checks[0]" in e for e in state.check_message(split, "regulatory", ids, TurnRules()))

    # A detail's figures are the values of the numbers the issue carries; the issue keeps them.
    issue = {"title": "Packaging bottleneck", "detail": "The packer runs at 20 kg/h, so the volume takes 15,000 hours.",
             "severity": "blocking", "about": "idea", "number_ids": []}
    errors = state.check_message({"issues_opened": [issue]}, "process", ids, TurnRules())
    assert len(errors) == 1 and errors[0].startswith(WORDING) and "issues_opened[0].detail" in errors[0]
    issue["number_ids"] = ["t009.n3", "t009.n4"]
    assert state.check_message({"issues_opened": [issue]}, "process", ids, TurnRules()) == []
    state.apply_turn(_record(10, "process"), {"issues_opened": [issue]})
    opened = state.issues[-1]
    assert opened.number_ids == ["t009.n3", "t009.n4"]

    # The figures prove the bottleneck: it is not a data gap. A gap cites its missing value, which
    # the issue then carries.
    update = {"issue_updates": [{"issue_id": opened.id, "status": "data_gap", "note": "no quote", "number_ids": []}]}
    assert any(e.startswith(SOFT) and "missing" in e for e in state.check_message(update, "critic", ids, TurnRules()))
    update["issue_updates"][0]["number_ids"] = ["t009.n2", "t009.n3"]
    assert state.check_message(update, "critic", ids, TurnRules()) == []
    state.apply_turn(_record(11, "critic"), update)
    # Only the missing value joins the issue (bench 1512c: an issue gathered 20 numbers).
    assert opened.status == "data_gap" and opened.number_ids == ["t009.n3", "t009.n4", "t009.n2"]

    # A screen check that came out unknown names the missing value.
    check = {"screen_check": {"checks": [{"constraint": "lead limit", "status": "unknown", "evidence": "No lead data.",
                                          "number_ids": [], "would_stop_idea": True}]}}
    assert any(e.startswith(SOFT) and "unknown" in e for e in state.check_message(check, "raw_material", ids, TurnRules()))

    # An issue's text states what the record shows: no hedges, no bookkeeping about the finding.
    hedged = {"issues_opened": [{"title": "Oversized line", "detail": "That use may still be acceptable.", "severity": "minor",
                                 "about": "idea", "number_ids": []}]}
    assert any("hedges with 'may'" in e for e in state.check_message(hedged, "process", ids, TurnRules()))
    assert word_problems("Cat litter does not need whiteness, so this is not treated as blocking on colour alone.", "detail")

    # An agent id that is a plain word is an agent's name only when written as one (bench 1512d:
    # an expert called `market` made every market finding a retry).
    from tai.run.lint import id_problems

    assert id_problems("No market size for cat litter is listed.", "detail", {"market"}) == []
    assert id_problems("The market expert found no price.", "detail", {"market"})
    assert id_problems("As `market` said, no price is listed.", "detail", {"market"})
    assert id_problems("As raw_material said, no swelling data.", "detail", {"raw_material"})

    # The team's procedure and its instructions stay out of the texts a reader sees.
    assert word_problems("No limit is listed, and none must be invented.", "detail")
    assert word_problems("The colour suitability pass asserts white is not required.", "detail")
    assert word_problems("The clay is grey-beige; white is not required for cat litter.", "detail") == []


def test_experts_see_what_others_recorded_and_a_number_can_be_corrected():
    """Bench 1512d's repeats: experts never saw each other's numbers or issues, a wrong cost could not
    be corrected, and the document's 'data missing' heading and number ids reached public texts."""
    from tai.run.context import deliver, first_message, turn_message
    from tai.run.outputs import cite_numbers

    ids = {a.id for a in ROSTER.agents}
    pack = make_pack()
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    bag = {**number("n1", 5.0, "Bag size"), "unit": "kg", "source": "prompt"}
    state.apply_turn(TurnRecord(n=1, phase=PhaseId.INTAKE, step="normalize", agent="chair", model="m", status="ok",
                                attempts=1, started="", finished=""), {"numbers": [bag], "brief": {"number_ids": ["n1"]}})
    # The brief's figures reach every expert with their values, not as bare ids.
    raw = next(a for a in ROSTER.agents if a.id == "raw_material")
    assert "- t001.n1: Bag size = 5 kg" in first_message(pack, state, raw, with_brief=True)

    # A number another area recorded, and an issue it raised, are listed in the expert's next turn, once.
    cost = {"id": "n1", "label": "Cost per bag", "value": 1.4, "unit": "USD/bag", "kind": "inference",
            "source": "t001.n1", "explanation": "sum of the parts"}
    state.apply_turn(_record(2, "unit_economics"), {"numbers": [cost], "issues_opened": [
        {"title": "Payback unknown", "detail": "No price.", "severity": "blocking", "against_agent": "unit_economics",
         "number_ids": ["n1"]}]})
    state.apply_turn(_record(3, "regulatory"), {"issues_opened": [
        {"title": "Wording only", "detail": "d", "severity": "minor", "about": "record", "number_ids": []}]})
    spec = step_spec(D, "rounds", "raw_material")
    text, delivery = turn_message(pack, state, raw, D, spec, 4, ask=False)
    assert "- t002.n1: Cost per bag = 1.4 USD/bag" in text and "t001.n1: Bag size" not in text.split("# Turn")[-1]
    assert "- I1 [blocking, open] Payback unknown" in text and "Wording only" not in text  # record issues stay out
    deliver(state, "raw_material", delivery)
    text, _ = turn_message(pack, state, raw, D, spec, 5, ask=False)
    assert "Cost per bag" not in text and "Payback unknown" not in text

    # The critic corrects the cost: issues and later citations follow, and the outputs cite the correction.
    fix = {**cost, "id": "n1", "value": 1.253, "source": "t002.n1", "replaces": "t002.n1"}
    assert not state.check_message({"numbers": [fix]}, "critic", ids, TurnRules())
    for bad, why in (({**fix, "unit": "USD/t"}, "has its unit"), ({**fix, "replaces": "t009.n9"}, "not a ledger id")):
        assert any(why in e for e in state.check_message({"numbers": [bad]}, "critic", ids, TurnRules()))
    state.apply_turn(_record(6, "critic"), {"numbers": [fix]})
    assert state.issue("I1").number_ids == ["t006.n1"] and state.current("t002.n1") == "t006.n1"
    msg = {"claims": [{"text": "x", "number_ids": ["t002.n1"]}]}
    assert state.normalize_message(msg, "market_pricing", ids, TurnRules()) and msg["claims"][0]["number_ids"] == ["t006.n1"]
    assert any("corrected already" in e for e in state.check_message({"numbers": [{**fix, "id": "n2"}]}, "critic", ids, TurnRules()))
    doc = cite_numbers({"reasons": [{"number_ids": ["t002.n1"]}]}, state)
    assert doc["reasons"][0]["number_ids"] == ["t006.n1"] and [n["value"] for n in doc["numbers"]] == [1.253]
    # A fact is corrected only by a fact.
    state.apply_turn(_record(7, "raw_material"), {"numbers": [number("n1", 4.5)]})
    guess = {**number("n1", 4.0), "kind": "assumption", "explanation": "e", "replaces": "t007.n1"}
    assert any("only a fact" in e for e in state.check_message({"numbers": [guess]}, "critic", ids, TurnRules()))

    # The brief names no number ids in its texts; screen evidence loses the document's "data missing".
    brief_errors = [e for e in state.check_message({"brief": {"title": "Cat litter", "product": "Bag size is stated in numbers n2",
                                                             "gaps": ["Price, see t001.n3"]}}, "chair", ids, TurnRules())]
    assert any("brief.product names ['n2']" in e for e in brief_errors) and any("brief.gaps[0]" in e for e in brief_errors)
    check = {"constraint": "Heavy metals", "status": "unknown", "evidence": "The document gives no lab data; data missing — lab test needed.",
             "number_ids": [], "would_stop_idea": True}
    state.normalize_message({"screen_check": {"checks": [check]}}, "raw_material", ids, TurnRules())
    assert check["evidence"] == "The document gives no lab data; lab test needed."


def test_team_guidance_areas_must_each_have_an_expert():
    """Bench 1512e's team had no one for safety and regulation: config/team_guidance.md lists the areas
    every team covers, and the creator names who covers each (`coverage`)."""
    from tai.bootstrap.config import BootstrapConfig, BootstrapConfigError, ModelCatalog, TeamGuidance
    from tai.bootstrap.creator import _user_message, roster_schema, validate_roster

    guidance = TeamGuidance.load(Path(__file__).parents[1] / "config" / "team_guidance.md")
    assert "safety and regulation" in guidance.areas
    with pytest.raises(BootstrapConfigError):
        TeamGuidance.parse("# Picking\n\nNo areas here.\n")
    small = TeamGuidance.parse("## Areas every team covers\n\n- **raw material**: the clay.\n- **Safety  and regulation**: rules.\n")
    assert small.areas == ("raw material", "safety and regulation")
    config = BootstrapConfig("big", ModelCatalog.parse("models:\n  big: {context_tokens: 1000000}\n"), small)
    assert roster_schema(config)["properties"]["coverage"]["required"] == ["raw material", "safety and regulation"]
    assert "<team_guidance>\n## Areas every team covers" in _user_message(config, {}, "an idea", "")

    def a(id, phases, prompt="word " * 60):
        return {"id": id, "name": id, "role": "r", "model": "big", "model_rationale": "-", "max_tokens": 2000,
                "reasoning_effort": "low", "system_prompt": prompt, "phases": phases, "sources": []}

    agents = [a("chair", []), a("critic", []), a("clay", ["screen", "debate", "plan"], "word " * 60 + "raw material"),
              a("seller", ["debate"], "word " * 60 + "market"), a("planner", ["plan"], "word " * 60 + "safety")]
    roster = {"team_rationale": "-", "agents": agents, "plan_owners": {f: "clay" for f in PLAN_FIELDS},
              "order": {"screen": ["clay"], "debate": ["clay", "seller"], "plan": ["clay", "planner"]}}

    def errors(coverage):
        return [e for e in validate_roster({**roster, "coverage": coverage}, config) if "coverage" in e]

    assert any("no expert covers 'safety and regulation'" in e for e in errors({"raw material": "clay"}))
    assert any("not an expert" in e for e in errors({"raw material": "clay", "safety and regulation": "critic"}))
    assert any("neither the screen nor the debate" in e for e in errors({"raw material": "clay", "safety and regulation": "planner"}))
    assert any("do not name" in e for e in errors({"raw material": "clay", "safety and regulation": "seller"}))
    agents[3]["system_prompt"] += " You also judge the regulatory and safety side."
    assert errors({"raw material": "clay", "safety and regulation": "seller"}) == []


def test_a_managers_figure_with_its_unit_needs_no_citation():
    """Bench 1512e: five retries were "5 kg bag" written without citing the bag-size number."""
    from tai.run.lint import quantity_problems

    given = [(5.0, "kg"), (60000.0, "USD"), (300.0, "t/year")]
    for text in ("Pack in a 5 kg bag.", "Budget of 60,000 USD.", "Budget $60,000.", "300 tonnes in the first year."):
        assert quantity_problems(text, "x", [], given) == [], text
    for text in ("Fe2O3 is 5 % here.", "300 bags a day.", "5 kg bags at 2.2 USD."):  # another unit, no unit, not given
        assert quantity_problems(text, "x", [], given), text
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.apply_turn(_record(1, "chair"), {"numbers": [{**number("n1", 5.0, "Bag size"), "unit": "kg", "source": "prompt"}]})
    issue = {"title": "Bag line missing", "detail": "No machine fills a 5 kg bag.", "severity": "minor", "number_ids": []}
    assert not [e for e in state.check_message({"issues_opened": [issue]}, "raw_material", set(), TurnRules()) if "states" in e]


def test_a_gap_can_be_corrected_and_a_listed_machine_needs_its_id():
    """Bench 1512f: the expert asked to record the dust-collection gap again with the right source
    was sent back four times to cite the old one; and the plan named two machines the documents
    list with no id, so the brief said the documents did not list them."""
    from tai.run.lint import is_soft
    from tai.run.state import listed_ids

    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    gap = {**number("n1", None, "Dust collection specification for PL-0002"), "kind": "missing", "unit": "m3/h",
           "explanation": "a supplier specification"}
    state.apply_turn(_record(1, "process_equipment"), {"numbers": [gap]})
    again = {**gap, "source": "data/notes.md, dust_collection fields blank"}
    errors = state.check_message({"numbers": [again]}, "process_equipment", set(), TurnRules())
    assert any("is the missing value t001.n1" in e and "`replaces`" in e for e in errors)
    fix = {**again, "replaces": "t001.n1"}
    assert state.check_message({"numbers": [fix]}, "process_equipment", set(), TurnRules()) == []
    state.apply_turn(_record(2, "process_equipment"), {"numbers": [fix]})
    assert state.current("t001.n1") == "t002.n1"

    files = {"data/equipment.csv": "id,name_as_listed,capacity\nEQ-0009,Disc Pelletizer,10\nEQ-0012,Automatic Packaging Machine,\n"}
    assert listed_ids("disc  pelletizer", files) == ["EQ-0009"] and listed_ids("Substitute packaging machine rated 1 t/h", files) == []
    machine = lambda name, data_id=None: {"equipment": [{"name": name, "data_id": data_id, "capacity": None}]}
    rules = TurnRules(files=files)
    errors = state._section_errors(machine("Automatic packaging machine"), rules, {})
    assert len(errors) == 1 and "EQ-0012" in errors[0] and is_soft(errors[0])
    assert state._section_errors(machine("Substitute packaging machine rated 1 t/h"), rules, {}) == []
    assert state._section_errors(machine("Disc pelletizer", "EQ-0009"), rules, {}) == []


def test_every_id_an_output_names_is_in_it(tmp_path):
    """Bench 1512g: verdict.json named the CAPEX's parts in its source without holding them, and
    plan.json named 20 ids it did not embed. A corrected id is written as its correction."""
    from tai.run.outputs import _write_json, cite_numbers

    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    part = {"id": "n1", "label": "Reactor allowance", "value": 70000.0, "unit": "USD", "kind": "assumption",
            "source": "general industry knowledge, not in the data", "explanation": "e"}
    state.apply_turn(_record(1, "unit_economics"), {"numbers": [part, {**part, "id": "n2", "label": "Dryer allowance", "value": 35000.0}]})
    total = {"id": "n1", "label": "CAPEX", "value": 105000.0, "unit": "USD", "kind": "inference",
             "source": "t001.n1, t001.n2", "explanation": "t001.n1 plus t001.n2"}
    state.apply_turn(_record(2, "unit_economics"), {"numbers": [total]})
    state.apply_turn(_record(3, "unit_economics"), {"numbers": [{**part, "value": 72000.0, "replaces": "t001.n1"}]})
    doc = cite_numbers({"reasons": [{"number_ids": ["t002.n1"]}]}, state)
    by_id = {n["id"]: n for n in doc["numbers"]}
    assert list(by_id) == ["t002.n1", "t003.n1", "t001.n2"]  # the cited number first, then what it names
    assert by_id["t002.n1"]["source"] == "t003.n1, t001.n2" and by_id["t002.n1"]["how"] == "t003.n1 plus t001.n2"
    plan = json.loads(_write_json({"finance": {"capex": {"number_id": "t002.n1"}}}, state, tmp_path, "plan.json", flatten=True).read_text())
    assert plan["finance"]["capex"]["id"] == "t002.n1" and [n["id"] for n in plan["named_numbers"]] == ["t003.n1", "t001.n2"]


# --- bench 1512i: a changeable spec at the screen, the money chain, plan repeats -----------------


def _spec_fail(would_stop: bool, fixable: bool) -> Scenario:
    """A screener fails the product's own particle size against a standard (bench 1512i, P02)."""
    def scenario(phase, step, agent, user, r):
        if step == "checks" and agent == "raw_material":
            r["numbers"] = [number("n1", 90.0, "Particle size the profile states")]
            r["screen_check"] = {"checks": [
                {"constraint": "particle size within the cosmetic limit", "status": "fail", "evidence": "90 against 40",
                 "number_ids": ["n1"], "would_stop_idea": would_stop}]}
        if step == "critic_review" and phase == "screen":
            r["fail_reviews"] = ([{"agent": "raw_material", "fixable_by_change": fixable, "confirmed": True, "reason": "A finer grind meets it."}]
                                 if would_stop else [])
    return scenario


@pytest.mark.parametrize(("would_stop", "fixable"), [(False, False), (True, True)])
def test_a_fail_a_change_can_meet_goes_to_the_debate(tmp_path, would_stop, fixable):
    """Bench 1512i (P02): a fail the screener marks `would_stop_idea` false, or one the critic finds
    a change would meet, does not end the run; it stays a blocking issue for the debate."""
    state, provider = run(_spec_fail(would_stop, fixable), tmp_path)
    assert state.status == "done" and state.screen_fails == [] and state.verdict_method == "chair"
    assert state.verdict_label == "valid_with_changes"
    fail = state.issues[0]
    assert (fail.title, fail.severity) == ("particle size within the cosmetic limit", "blocking") and fail.status != "infeasible"
    assert any(c.phase == "debate" for c in first_attempts(provider))
    if would_stop:  # the critic reviewed it; the log says it was rejected because a change meets it
        log = (tmp_path / "agent_log.jsonl").read_text()
        assert "Screen fail of raw_material: rejected. A finer grind meets it. A change would meet it" in log


def test_code_works_the_payback_out_from_the_money_chain():
    from tai.run.money import payback, unit_problems

    def n(i, v, u, k="assumption"):
        return {"id": i, "value": v, "unit": u, "kind": k}

    chain = {"price_per_unit": n("a", 3.0, "USD/5 kg bag"), "cost_per_unit": n("b", 1.9, "USD per bag"),
             "sales_volume": n("c", 60000.0, "bags/year"), "capex": n("d", 72000.0, "USD")}
    assert unit_problems(chain) == {}
    p = payback(chain)  # bench 1512h's sample B: 13.1 months, now worked out by code
    assert (p["value"], p["kind"], p["unit"], p["source"]) == (13.1, "inference", "months", "a, b, c, d")
    # A volume in a mass unit converts (P08: 1600 t/year at 67 - 34.78 RUB/kg, 60 million RUB: 14 months).
    chain = {"price_per_unit": n("a", 67.0, "RUB/kg"), "cost_per_unit": n("b", 34.78, "RUB/kg"),
             "sales_volume": n("c", 1600.0, "t/year"), "capex": n("d", 60e6, "RUB")}
    assert payback(chain)["value"] == 14.0
    assert payback({**chain, "sales_volume": n("c", 100.0, "t per month")})["value"] == round(60e6 / (32.22 * 1.2e6) * 12, 1)
    # Units that do not fit, a missing input, or no margin: no payback, and the reason.
    bad = unit_problems({**chain, "cost_per_unit": n("b", 1.0, "USD/kg"), "sales_volume": n("c", 5.0, "t/day"), "capex": n("d", 1.0, "USD")})
    assert set(bad) == {"cost_per_unit", "sales_volume", "capex"}
    assert payback({**chain, "sales_volume": n("c", None, "t/year", "missing")})["kind"] == "missing"
    assert "lacks a figure for: sales volume" in payback({**chain, "sales_volume": None})["what_would_resolve_it"]
    assert "not above the full cost" in payback({**chain, "cost_per_unit": n("b", 70.0, "RUB/kg")})["what_would_resolve_it"]


def test_the_sales_volume_is_demand_and_fits_the_price():
    """Bench 1512i: P01 and P03 counted every unit the line makes as sold, and P01's cost and price
    were per different units. Both are sent back (soft), to whoever sets either field."""
    from tai.run.lint import SOFT

    ids = {a.id for a in ROSTER.agents}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.numbers["t040.n1"] = LedgerNumber(id="t040.n1", label="output target", value=1200000.0, unit="packs/year", kind="inference",
                                            source="t009.n1", explanation="the packer's rate", by_agent="process_equipment", turn=40)
    state.numbers["t041.n1"] = LedgerNumber(id="t041.n1", label="ex-works price", value=1.8, unit="USD/100 g pack", kind="assumption",
                                            source="t013.n1", explanation="shelf less margin", by_agent="market_pricing", turn=41)
    state.plan_fields = {"capacity_target": {"number_id": "t040.n1", "why": "x"}, "price_per_unit": {"number_id": "t041.n1"}}

    def check(field, unit, source):
        n = {"id": "n1", "label": field, "value": 5.0, "unit": unit, "kind": "assumption", "source": source, "explanation": "buyers"}
        return state.check_message({"numbers": [n], "section": {field: {"number_id": "n1"}}}, "market_pricing", ids, TurnRules())

    capacity = check("sales_volume", "packs/year", "t040.n1 at full use")
    assert any(e.startswith(SOFT) and "worked out from the capacity target" in e for e in capacity)
    assert check("sales_volume", "packs/year", "two pharmacy chains, general industry knowledge, not in the data") == []
    assert any(e.startswith(SOFT) and "count the volume in the unit the price is per" in e
               for e in check("sales_volume", "t/year", "general industry knowledge, not in the data"))
    assert any(e.startswith(SOFT) and "give both per the same unit" in e for e in check("cost_per_unit", "USD/kg", "t041.n1"))
    assert check("cost_per_unit", "USD/pack", "t041.n1") == []


def test_the_plan_critic_merges_a_plan_issue_into_the_earlier_finding():
    """Bench 1512i (P08): the plan review opened again a gap the debate had recorded. In the plan
    only an issue opened in the plan can be merged, into the earlier one, which keeps its severity."""
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    state.issues = [
        Issue(id="I1", phase=PhaseId.DEBATE, title="Grinding sequence for expanded perlite undefined", detail="d", severity="minor",
              opened_by="process_equipment", against_agent="process_equipment", status="data_gap"),
        Issue(id="I2", phase=PhaseId.PLAN, title="Perlite grinding step asserted without a trial", detail="d", severity="blocking",
              opened_by="critic", against_agent="process_equipment", status="open"),
    ]
    rules = TurnRules(phase=PhaseId.PLAN, mergeable=frozenset({"I1", "I2"}))
    assert any("from before the plan" in e for e in state._duplicate_errors([{"keep": "I2", "merge": ["I1"], "reason": "r"}], rules))
    dup = [{"keep": "I1", "merge": ["I2"], "reason": "the same grinding gap"}]
    assert state._duplicate_errors(dup, rules) == []
    assert state.merge_duplicates(dup, 60) == ["I2"]
    assert state.issue("I2").status == "duplicate" and state.issue("I1").severity == "minor"  # the verdict rests on it


def test_the_brief_writes_one_unit_and_large_values_readably():
    from tai.run.outputs import _value

    assert [_value({"value": v, "unit": u}) for v, u in ((1, "mats/pack"), (2, "mats/pack"), (1, "years"), (28000000.0, "RUB"))] == [
        "1 mat/pack", "2 mats/pack", "1 year", "28,000,000 RUB"]
