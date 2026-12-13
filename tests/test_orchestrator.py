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
from tai.bootstrap.roster import ROSTER_CONTRACT, AgentSpec, Roster, TeamHints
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
from tai.orchestrator.phases import PhaseId, PhaseSettings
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
    "capex": "unit_economics", "payback_months": "unit_economics",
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


@dataclass
class Call:
    phase: str
    step: str
    agent: str
    messages: list[tuple[str, str]]
    retry: bool  # the request carries a rejected reply (a temporary copy of the pool)
    max_tokens: int | None = None
    timeout: float | None = None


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
            Call(phase, step, agent, [(m.role.value, m.content) for m in request.messages], retry, request.max_tokens, request.timeout)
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
        pack_id="sha256:test", name="test", files={"pack.yaml": "name: test", "data/notes.md": "Our clay is grey."},
        team=TeamHints(), phases=PhaseSettings.model_validate(settings), roster=ROSTER,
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
    if step == "decide":
        must = _issue_list(user, "Issues your reasons must cite, together:")
        r["decision"]["reasons"] = [{"finding": "The record shows a gap.", "issue_ids": must, "number_ids": [next(iter(_ledger(user)), "t001.n1")]}]
        changes = _issue_list(user, "Standing blocking issues your changes must cite, together:")
        r["decision"]["changes"] = [{"type": "lab_test", "action": "Run the test.", "issue_ids": changes, "number_ids": []}] if changes else []
        r["decision"]["positions"] = [
            {"agent": a, "stance": "valid_with_changes", "statement": "Holds with the tests.", "issue_ids": [], "number_ids": []}
            for a in ids_in(user, "Debate experts (give one position for each):")
        ]
    if step in ("drafts", "revise"):
        r["numbers"] = [number("p1", 1.0, f"{agent} plan figure")]
        _set_number_refs(r["section"], "p1")
        if "competitor_prices" in r["section"]:
            r["section"]["competitor_prices"]["gap"] = "No comparable retail price in the data."
    if step == "normalize":
        r["numbers"] = [number("n1", 2.0, "budget")]
        r["brief"]["number_ids"] = ["n1"]
    if step == "checks":
        r["screen_check"]["checks"] = [{"constraint": "colour", "status": "pass", "evidence": "ok", "number_ids": []}]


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
        r["numbers"] = [number("n1", 4.5), whiteness, eu]
        r["screen_check"] = {"checks": [
            {"constraint": "snow-white colour", "status": "fail", "evidence": "Fe2O3 too high", "number_ids": ["n1"]}]}
    if step == "critic_review" and phase == "screen":
        r["fail_reviews"] = [{"agent": "raw_material", "confirmed": True, "reason": "Fe2O3 rules out white"}]
    if step == "explain":
        ledger = re.search(r"- (t\d{3}\.n1): Fe2O3", user).group(1)
        missing = re.search(r"- (t\d{3}\.n2): Whiteness", user).group(1)
        eu = re.search(r"- (t\d{3}\.n3): EU cosmetics", user).group(1)
        r["explanation"]["reasons"] = [
            {"finding": "Fe2O3 too high for a white product", "issue_ids": [], "number_ids": [ledger]},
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
    assert verdict["reasons"][0]["numbers"][0]["value"] == 4.5
    assert verdict["screen_fails"][0]["checks"][0]["numbers"][0]["id"].endswith(".n1")
    # Only a reason citing the confirmed fail's evidence rules the idea out: not one resting on
    # missing data, nor one citing an inference unrelated to the fail (sample C, 13.12).
    assert [r["effect"] for r in verdict["reasons"]] == ["rules_out", "also_unknown", "also_unknown"]
    assert verdict["changes_needed"] == []
    assert [b["title"] for b in verdict["blocking_issues"]] == ["snow-white colour"]
    assert verdict["rounds"]["value"] == 0 and verdict["input_id"] == "IDEA"
    assert not (tmp_path / "plan.json").exists()
    assert "plan.json" not in (tmp_path / "brief.md").read_text()
    brief = (tmp_path / "brief.md").read_text()
    assert "**Verdict: Not valid.** A hard constraint rules the idea out at the screen" in brief
    assert "- **Also unknown.** Whiteness of the deposit is not measured" in brief
    assert "**Rules it out.** Fe2O3 too high for a white product _(Fe2O3 content: 4.5 % (fact))_" in brief
    assert json.loads((tmp_path / "state.json").read_text())["status"] == "done"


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
    if step == "revise":
        r["section"]["capex"] = {"number_id": "p1"}
    if step == "critic_rereview":
        r["issue_updates"] = [{"issue_id": "I4", "status": "resolved", "note": "CAPEX added.", "number_ids": []}]


_done_critic: set[str] = set()


def test_full_run(tmp_path):
    _done_critic.clear()
    state, provider = run(full_run, tmp_path, pick=lambda req: ("unit_economics", 0.9))
    assert state.status == "done", state.error
    calls = first_attempts(provider)

    # One turn at a time, except the answers to the final question (the screen checks run in
    # order unless the pack sets screen.parallel).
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

    # The plan: only the plan-phase issue causes a revision (I2 is a debate issue against
    # market_pricing); the critic re-reviewed it.
    plan_steps = [(c.step, c.agent) for c in calls if c.phase == "plan"]
    assert [a for s, a in plan_steps if s == "drafts"] == ["unit_economics", "raw_material", "market_pricing"]
    assert [a for s, a in plan_steps if s == "revise"] == ["unit_economics"]
    assert ("critic_rereview", "critic") in plan_steps
    assert state.issue("I4").title == "Missing CAPEX" and state.issue("I4").status == "resolved"
    # Each planner's schema holds exactly the plan fields it owns.
    ue = next(c for c in calls if c.step == "drafts" and c.agent == "unit_economics")
    assert "Your plan fields: `cost_per_unit`, `capex`, `payback_months`." in ue.messages[-1][1]
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert plan["fields_not_delivered"] == ["process_steps", "equipment", "quality_checks"]  # empty lists in the fake
    assert plan["finance"]["capex"]["label"] == "unit_economics plan figure"
    assert plan["capacity_target"]["kind"] == "fact" and plan["capacity_target"]["why"] == "text"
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
    # The documents are in every first message; pack.yaml is not.
    first = first_attempts(provider, "regulatory")[0].messages[1][1]
    assert '<file path="data/notes.md">' in first and "pack.yaml" not in first

    # Usage is summed, with cached tokens.
    assert all(t.usage.cached_tokens >= 4 for t in state.turns)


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
    hints = TeamHints(min_agents=4, max_agents=4)

    def a(id, phases, model="big"):
        return {"id": id, "name": id, "role": "r", "model": model, "model_rationale": "-", "max_tokens": 2000,
                "reasoning_effort": "low", "system_prompt": "word " * 60, "phases": phases}

    agents = [a("chair", [], "small"), a("critic", []), a("xx", ["screen", "debate", "plan"]), a("yy", ["debate"])]
    errors = validate_roster({"team_rationale": "-", "agents": agents,
                              "order": {"screen": ["xx"], "debate": ["xx"], "plan": ["xx"]}}, config, hints)
    assert any("order.debate" in e for e in errors)
    assert any("'chair' uses small" in e for e in errors)
    agents[0]["model"] = "big"
    # A role prompt that names a verdict label would go stale when the process changes.
    agents[1]["system_prompt"] = "word " * 60 + "Recommend valid_with_changes when tests are missing."
    assert any("names 'valid_with_changes'" in e for e in validate_roster(
        {"team_rationale": "-", "agents": agents, "order": {"screen": ["xx"], "debate": ["yy", "xx"], "plan": ["xx"]}}, config, hints))
    agents[1]["system_prompt"] = "word " * 60
    assert validate_roster({"team_rationale": "-", "agents": agents,
                            "order": {"screen": ["xx"], "debate": ["yy", "xx"], "plan": ["xx"]}}, config, hints) == []


# --- the no-bare-numbers rule -----------------------------------------------------------------


def test_bare_numbers_are_refused():
    out = {k: v for k, v in number("t001.n1", 4.5).items() if k != "explanation"}
    check_no_bare_numbers({"numbers": [out, {**out, "kind": "missing", "value": None, "what_would_resolve_it": "a test"}], "flag": True})
    with pytest.raises(BareNumberError):
        check_no_bare_numbers({"reasons": [{"text": "x", "score": 3}]})
    with pytest.raises(BareNumberError):  # a number object with an extra key is not a ledger entry
        check_no_bare_numbers({**out, "turn": 1})


def test_schema_keeps_title_properties_and_ask_is_optional():
    for phase, step, who in [(S, "checks", "raw_material"), (P, "drafts", "raw_material")]:
        schema = json.dumps(strict_json_schema(message_model(step_spec(phase, step, who), plan_fields=("capex",))))
        assert '"title": {' in schema
    spec = step_spec(D, "openings", "raw_material")
    assert "ask_chair" in message_model(spec, ask=True).model_fields
    assert "ask_chair" not in message_model(spec, ask=False).model_fields
    assert "against_agent" not in json.dumps(strict_json_schema(message_model(spec)))  # experts know no agents
    assert "numbers" not in message_model(step_spec(D, "moderate", "chair")).model_fields  # the chair adds no facts


# --- API --------------------------------------------------------------------------------------


def test_post_runs_runs_in_background(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from tai.api.app import create_app
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog

    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))
    monkeypatch.setenv("TAI_ROUTER_MODEL", "off")
    config = BootstrapConfig("fake/model", ModelCatalog(text="", model_ids=("fake/model",)))
    app = create_app(provider=FakeProvider(screen_fail), bootstrap_config=config)
    with TestClient(app) as client:
        assert client.post("/runs", json={"idea": "x"}).status_code == 404  # no pack yet
        app.state.pack = make_pack()
        resp = client.post("/runs", json={"idea": "a white clay mask", "idea_source": "sample:C"})
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]
        for _ in range(100):
            body = client.get(f"/runs/{run_id}").json()
            if body["status"] != "running":
                break
            time.sleep(0.05)
        assert body["status"] == "done" and body["verdict"] == "not_valid"
        assert body["outputs"]["verdict.json"]["method"] == "screen_fail"
        assert (tmp_path / run_id / "state.json").exists() and run_id not in app.state.live_runs
        assert client.get(f"/runs/{run_id}").json()["verdict_method"] == "screen_fail"  # now from disk
        assert client.get("/runs/../etc").status_code == 404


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
    msg = {"issues_opened": [{"title": "t", "detail": "d", "severity": "minor", "against_agent": "chair"}]}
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
    position = {"agent": "raw_material", "stance": "valid_with_changes", "statement": "Holds once tested.", "issue_ids": [], "number_ids": []}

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
    files = {"data/02_raw_material.md": "...", "data/01_product_profiles/P01_mask.md": "..."}
    state = RunState(run_id="t", pack_id="p", idea="x", idea_source="data/01_product_profiles/P01_mask.md",
                     input_ref="data/01_product_profiles/P01_mask.md")
    rules = TurnRules(files=files)

    def num(**kw):
        return {"numbers": [{**number("n1", 1.0), **kw}]}

    msg = num(source="input, section 3")
    assert state.normalize_message(msg, "chair", ids, rules)
    assert msg["numbers"][0]["source"] == "data/01_product_profiles/P01_mask.md, section 3"
    msg = num(source="02_raw_material.md, parameter table")
    state.normalize_message(msg, "raw_material", ids, rules)
    assert msg["numbers"][0]["source"] == "data/02_raw_material.md, parameter table"
    assert state.check_message(msg, "raw_material", ids, rules) == []
    assert "not files in the pack" in state.check_message(num(source="data/prices.csv"), "raw_material", ids, rules)[0]
    assert "names no pack file" in state.check_message(num(source="industry knowledge"), "raw_material", ids, rules)[0]
    assert "must say how it is worked out" in state.check_message(num(kind="inference", source="t001.n1"), "raw_material", ids, rules)[0]
    # A typed idea: its facts cite the idea text.
    typed = RunState(run_id="t", pack_id="p", idea="x", idea_source="text")
    msg = num(source="input")
    typed.normalize_message(msg, "chair", ids, rules)
    assert msg["numbers"][0]["source"] == "idea text" and typed.check_message(msg, "chair", ids, rules) == []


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
            {"constraint": "white", "status": "fail", "evidence": "e", "number_ids": ["n1"]}]}}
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
                {"constraint": "labelling", "status": "pass", "evidence": "ok", "number_ids": []},
                {"constraint": "lead limit", "status": "fail", "evidence": "too high", "number_ids": ["n1"]},
            ]
        if step == "critic_review" and phase == "screen":
            r["fail_reviews"] = [{"agent": a, "confirmed": a == "raw_material", "reason": "r"} for a in ("regulatory", "raw_material")]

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


def test_brief_fits_one_page_with_whole_entries():
    from tai.run.outputs import BRIEF_MAX_WORDS, render_brief

    long = " ".join(["word"] * 38)
    num = {"id": "t001.n1", "label": "Whiteness", "value": None, "unit": "%", "kind": "missing", "source": "none", "what_would_resolve_it": "a test"}
    verdict = {
        "input_id": "P01", "verdict": "valid_with_changes", "method": "chair",
        "reasons": [{"effect": "must_be_settled", "finding": f"Reason {k} {long}", "numbers": [num]} for k in range(12)],
        "changes_needed": [{"type": "lab_test", "action": f"Change {k} {long}"} for k in range(12)],
        "blocking_issues": [{"title": f"Issue {k} title", "status": "data_gap"} for k in range(12)],
        "missing_data": [{**num, "label": f"Unknown {k}"} for k in range(30)],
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
        "finance": {"price_per_unit": money, "cost_per_unit": money, "capex": money, "payback_months": money,
                    "competitor_prices": [], "competitor_prices_gap": None},
        "open_issues": [{"title": f"Plan blocker {k}", "severity": "blocking"} for k in range(3)]
        + [{"title": "A minor one", "severity": "minor"}],
    }
    brief = render_brief(state, verdict, plan)
    assert "- **Open in the plan:** Plan blocker 0; Plan blocker 1; …and 1 more in plan.json" in brief
    assert "A minor one" not in brief and "| CAPEX | 650000 USD | assumption (general knowledge) |" in brief
    assert len(brief.split()) <= BRIEF_MAX_WORDS


def test_a_roster_made_for_another_contract_is_refused():
    from tai.bootstrap.pack import PackError, assemble_pack

    pack = make_pack()
    old = ROSTER.model_copy(update={"contract": ""})
    with pytest.raises(PackError, match="bootstrap a new roster"):
        assemble_pack("test", pack.files, pack.team, pack.phases, old)
    assert assemble_pack("test", pack.files, pack.team, pack.phases, ROSTER).roster.contract == ROSTER_CONTRACT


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

    check = {"constraint": "EU REACH", "status": "unknown", "evidence": "See t002.n4.", "number_ids": []}
    assert any("screen_check.checks[0].evidence" in e for e in state.check_message({"screen_check": {"checks": [check]}}, "raw_material", ids, TurnRules()))

    def opinion(text, issue_ids):
        msg = {"final_opinion": {"label": "valid_with_changes", "reasons": [{"text": text, "issue_ids": issue_ids, "number_ids": []}]}}
        return state.check_message(msg, "critic", ids, TurnRules())

    assert opinion("The whiteness test is still open.", ["I1"]) == []
    assert any("record issues" in e for e in opinion("A number is cited twice.", ["I2"]))
    assert any(e.startswith(WORDING) and "final_opinion.reasons[0].text" in e for e in opinion("I1 is still open.", ["I1"]))
    # The own price is a producer price (user decision, 13.12).
    assert "ex-works" in step_spec(PhaseId.PLAN, "critic_review", "critic").task
