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
from tai.bootstrap.roster import AgentSpec, Roster, TeamHints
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
from tai.run.schema import message_model, step_spec, strict_json_schema, with_issue_targets
from tai.run.state import Issue, TurnRecord, TurnRules

Scenario = Callable[[str, str, str, str, dict[str, Any]], Any]
S, D, V, P = PhaseId.SCREEN, PhaseId.DEBATE, PhaseId.VERDICT, PhaseId.PLAN
EXPERTS = ("raw_material", "regulatory", "market_pricing", "unit_economics")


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
    return Pack(
        pack_id="sha256:test", name="test", files={"pack.yaml": "name: test", "data/notes.md": "Our clay is grey."},
        team=TeamHints(), phases=PhaseSettings.model_validate(settings), roster=ROSTER,
    )


def number(id: str, value: float, label: str = "Fe2O3 content") -> dict[str, Any]:
    return {"id": id, "label": label, "value": value, "unit": "%", "kind": "fact", "source": "data/notes.md"}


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
        r["decision"]["label"] = "not_valid"
        r["decision"]["reasons"] = [{"text": "weak", "issue_ids": [], "number_ids": [next(iter(_ledger(user)), "t001.n1")]}]
        r["decision"]["positions"] = [
            {"agent": a, "stance": "conditional", "text": "-", "issue_ids": [], "number_ids": []}
            for a in ids_in(user, "Debate experts (give one position for each):")
        ]
    if step == "assemble":
        r["plan"]["section_order"] = ids_in(user, "Agents with a section:")
    if step == "normalize":
        r["numbers"] = [number("n1", 2.0, "budget")]
        r["brief"]["number_ids"] = ["n1"]


def _ledger(text: str) -> list[str]:
    return re.findall(r"\bt\d{3}\.n\d+\b", text)


def first_attempts(provider: FakeProvider, agent: str | None = None) -> list[Call]:
    return [c for c in provider.rec.calls if not c.retry and (agent is None or c.agent == agent)]


# --- screen fail (idea C) ---------------------------------------------------------------------


def screen_fail(phase, step, agent, user, r):
    if step == "checks" and agent == "raw_material":
        r["numbers"] = [number("n1", 4.5)]
        r["screen_check"] = {"result": "fail", "checks": [
            {"constraint": "snow-white colour", "status": "fail", "evidence": "Fe2O3 too high", "number_ids": ["n1"]}]}
    if step == "critic_review" and phase == "screen":
        r["fail_reviews"] = [{"agent": "raw_material", "confirmed": True, "reason": "Fe2O3 rules out white"}]
    if step == "explain":
        ledger = re.search(r"- (t\d{3}\.n1): Fe2O3", user).group(1)
        r["explanation"]["reasons"] = [{"text": "Fe2O3 too high for a white product", "number_ids": [ledger]}]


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
    assert not (tmp_path / "plan.json").exists()
    assert json.loads((tmp_path / "state.json").read_text())["status"] == "done"


# --- full run ---------------------------------------------------------------------------------


def full_run(phase, step, agent, user, r):
    retry = user.endswith("#RETRY")
    expert = agent in EXPERTS
    if expert and step in ("openings", "rounds", "drafts", "revise", "answer", "final_answer"):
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
            {"title": "No price source", "detail": "The price is not sourced; unit_economics relies on it.", "severity": "blocking", "against_agent": "market_pricing"},
            {"title": "Channel unclear", "detail": "No channel named.", "severity": "minor", "against_agent": "market_pricing"},
        ]
    if phase == "debate" and step == "rounds" and agent == "market_pricing":
        r["issue_updates"] = [{"issue_id": "I1", "status": "answered", "note": "Sourced from markets.csv."}]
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
        r["final_opinion"] = {"label": "conditional", "reasons": [{"text": "price", "issue_ids": ["I1"], "number_ids": []}]}
    if step == "final_question":
        r["final_question"]["question"] = "Where do you stand on the price?"
    if step == "final_answer":
        r["final_answer"] = {"text": "Conditional on the price.", "leaning": "conditional"}
    if step == "decide":
        r["decision"]["label"] = "conditional"
        r["decision"]["conditions"] = [{"text": "A sourced price.", "issue_ids": ["I1"], "number_ids": []}]
    if phase == "plan" and step == "critic_review":
        r["issues_opened"] = [{"title": "", "detail": "Missing CAPEX. More text.", "severity": "minor", "against_agent": "unit_economics"}]
    if step in ("drafts", "revise"):
        r["section"]["title"] = f"{agent} {step}"
    if step == "critic_rereview":
        r["issue_updates"] = [{"issue_id": "I3", "status": "resolved", "note": "CAPEX added."}]


_done_critic: set[str] = set()


def test_full_run(tmp_path):
    _done_critic.clear()
    state, provider = run(full_run, tmp_path, pick=lambda req: ("unit_economics", 0.9))
    assert state.status == "done", state.error
    calls = first_attempts(provider)

    # One turn at a time, except the screen checks and the answers to the final question.
    assert provider.rec.overlapped == {("screen", "checks"), ("verdict", "final_answer")}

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

    # The verdict: the chair decided after the critic's final opinion and the final question.
    assert state.verdict_label == "conditional" and state.verdict_method == "chair"
    verdict_steps = [(c.step, c.agent) for c in calls if c.phase == "verdict"]
    assert verdict_steps[:2] == [("critic_final", "critic"), ("final_question", "chair")]
    assert [a for s, a in verdict_steps if s == "final_answer"] == ["raw_material", "market_pricing", "unit_economics", "regulatory"]
    assert verdict_steps[-1] == ("decide", "chair")
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["method"] == "chair" and len(verdict["positions"]) == 4
    assert verdict["critic_final_opinion"]["label"] == "conditional"
    added = [c for c in verdict["conditions"] if c.get("added_by") == "code"]
    assert [c["issue_ids"] for c in added] == [["I2"]]  # still open, not cited by the chair

    # The plan: only the plan-phase issue causes a revision (I2 is a debate issue against
    # market_pricing); the critic re-reviewed it.
    plan_steps = [(c.step, c.agent) for c in calls if c.phase == "plan"]
    assert [a for s, a in plan_steps if s == "drafts"] == ["unit_economics", "raw_material", "market_pricing"]
    assert [a for s, a in plan_steps if s == "revise"] == ["unit_economics"]
    assert ("critic_rereview", "critic") in plan_steps
    assert state.issue("I3").title == "Missing CAPEX" and state.issue("I3").status == "resolved"
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert {s["agent"]: s["title"] for s in plan["sections"]}["unit_economics"] == "unit_economics revise"
    assert state.outputs == ["verdict.json", "plan.json"]
    for doc in (verdict, plan):
        check_no_bare_numbers(doc)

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
    assert validate_roster({"team_rationale": "-", "agents": agents,
                            "order": {"screen": ["xx"], "debate": ["yy", "xx"], "plan": ["xx"]}}, config, hints) == []


# --- the no-bare-numbers rule -----------------------------------------------------------------


def test_bare_numbers_are_refused():
    check_no_bare_numbers({"numbers": [number("t001.n1", 4.5)], "flag": True, "missing": None})
    with pytest.raises(BareNumberError):
        check_no_bare_numbers({"reasons": [{"text": "x", "score": 3}]})
    with pytest.raises(BareNumberError):  # a number object with an extra key is not a ledger entry
        check_no_bare_numbers({**number("t001.n1", 4.5), "turn": 1})


def test_schema_keeps_title_properties_and_ask_is_optional():
    for phase, step, who in [(S, "checks", "raw_material"), (P, "drafts", "raw_material")]:
        schema = json.dumps(strict_json_schema(message_model(step_spec(phase, step, who))))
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
        if step == "checks":
            r["screen_check"]["result"] = "fail"
            r["screen_check"]["checks"] = [{"requirement": "x", "status": "fail", "reason": "y", "number_ids": []}]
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

