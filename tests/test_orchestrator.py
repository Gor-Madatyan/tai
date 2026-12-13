"""Offline checks of the orchestrator with a scripted fake provider (no API calls).

The fake builds a minimal valid reply from the step's JSON schema, then a scenario function
edits it per (phase, step, agent). Run with: uv run pytest
"""

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import AgentSpec, Roster, TeamHints
from tai.inference import ChatModel, ChatRequest, ChatResponse, InferenceProvider, Usage
from tai.orchestrator.phases import PhaseId, PhaseSettings
from tai.run import RunState, run_idea
from tai.run.outputs import BareNumberError, check_no_bare_numbers
from tai.run.schema import message_model, step_spec, strict_json_schema

Scenario = Callable[[str, str, str, str, dict[str, Any]], Any]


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


class FakeModel(ChatModel):
    def __init__(self, scenario: Scenario, calls: list[tuple[str, str, str]]) -> None:
        super().__init__("fake/model")
        self.scenario, self.calls = scenario, calls

    async def complete(self, request: ChatRequest) -> ChatResponse:
        user = request.messages[1].content
        phase = re.search(r"Phase: `(\w+)`", user).group(1)
        step = re.search(r"Step: `(\w+)`", user).group(1)
        agent = re.search(r"You are `(\w+)`", user).group(1)
        self.calls.append((phase, step, agent))
        await asyncio.sleep(0)  # let concurrent turns interleave
        reply = minimal(request.json_schema.schema)
        out = self.scenario(phase, step, agent, user, reply)
        content = out if isinstance(out, str) else json.dumps(reply)
        return ChatResponse(content=content, model="fake/model", finish_reason="stop", usage=Usage(10, 10, 0.0))


class FakeProvider(InferenceProvider):
    name = "fake"

    def __init__(self, scenario: Scenario) -> None:
        self.scenario, self.calls = scenario, []

    def chat_model(self, model_id: str) -> ChatModel:
        return FakeModel(self.scenario, self.calls)


def agent(id: str, phases: list[PhaseId]) -> AgentSpec:
    return AgentSpec(
        id=id, name=id, role=f"{id} role", model="fake/model", model_rationale="-", max_tokens=1000,
        reasoning_effort="low", system_prompt=f"You are {id}.", phases=phases,
    )


S, D, P = PhaseId.SCREEN, PhaseId.DEBATE, PhaseId.PLAN
ROSTER = Roster(
    creator_model="fake",
    team_rationale="-",
    agents=[
        agent("chair", [PhaseId.INTAKE, PhaseId.VERDICT, P]),
        agent("critic", [S, D, P]),
        agent("raw_material", [S, D, P]),
        agent("regulatory", [S, D]),
        agent("market", [D, P]),
        agent("unit_economics", [D, P]),
    ],
)


def make_pack() -> Pack:
    return Pack(pack_id="sha256:test", name="test", files={"pack.yaml": "name: test"},
                team=TeamHints(), phases=PhaseSettings(), roster=ROSTER)


def number(id: str, value: float, label: str = "Fe2O3 content") -> dict[str, Any]:
    return {"id": id, "label": label, "value": value, "unit": "%", "kind": "fact", "source": "data/02_raw_material.md"}


def run(scenario: Scenario, tmp_path: Path) -> tuple[RunState, FakeProvider]:
    provider = FakeProvider(scenario)
    state = RunState(run_id="test", pack_id="sha256:test", idea="a white clay mask", idea_source="text")
    asyncio.run(run_idea(provider, make_pack(), state, tmp_path))
    return state, provider


def common(phase: str, step: str, agent: str, user: str, r: dict[str, Any]) -> None:
    """Edits every scenario needs: answers name their request, the chair orders the sections."""
    if step == "answer":
        r["answer"]["request_id"] = re.search(r"Request (R\d+) from", user).group(1)
    if step == "assemble":
        r["plan"]["section_order"] = re.findall(r"`(\w+)`", user.split("Agents with a section:")[1].split("\n")[0])


# --- screen fail (idea C) ---------------------------------------------------------------------


def screen_fail(phase, step, agent, user, r):
    common(phase, step, agent, user, r)
    if step == "checks" and agent == "raw_material":
        r["numbers"] = [number("n1", 4.5)]
        r["screen_check"] = {"result": "fail", "checks": [
            {"constraint": "snow-white colour", "status": "fail", "evidence": "Fe2O3 too high", "number_ids": ["n1"]}]}
    if step == "critic_confirm":
        r["fail_reviews"] = [{"agent": "raw_material", "confirmed": True, "reason": "Fe2O3 rules out white"}]
    if step == "explain":
        ledger = re.search(r"- (t\d{3}\.n1): Fe2O3", user).group(1)
        r["explanation"]["reasons"] = [{"text": "Fe2O3 too high for a white product", "number_ids": [ledger]}]


def test_screen_fail_goes_straight_to_not_valid(tmp_path):
    state, provider = run(screen_fail, tmp_path)
    assert state.status == "done"
    assert state.verdict_label == "not_valid" and state.verdict_method == "screen_fail"
    assert {p for p, _, _ in provider.calls} == {"intake", "screen", "verdict"}  # no debate, no plan
    verdict = json.loads((tmp_path / "verdict.json").read_text())
    assert verdict["reasons"][0]["numbers"][0]["value"] == 4.5
    assert verdict["reasons"][0]["numbers"][0]["kind"] == "fact"
    assert verdict["screen_fails"][0]["checks"][0]["numbers"][0]["id"].endswith(".n1")
    assert not (tmp_path / "plan.json").exists()
    assert state.outputs == ["verdict.json"]


# --- full run (ideas A and B) -----------------------------------------------------------------


def full_run(phase, step, agent, user, r):
    common(phase, step, agent, user, r)
    if step in ("openings", "rounds", "drafts", "revise") and agent != "critic":
        r["numbers"] = [number("n1", 1.0, f"{agent} figure")]  # same local id in concurrent turns
        r["claims"] = [{"text": f"{agent} claim", "number_ids": ["n1"]}]
    if phase == "debate" and step == "openings" and agent == "market":
        r["needs"] = [{"agent": "unit_economics", "question": "What is the cost per kg?"}]
    if phase == "debate" and step == "openings" and agent == "critic":
        r["issues_opened"] = [{"title": "No price source", "detail": "Unsourced price.", "severity": "blocking", "against_agent": "market"}]
    if phase == "debate" and step == "rounds" and agent == "market":
        r["issues_resolved"] = [{"issue_id": "I1", "note": "Sourced now."}]
    if phase == "debate" and step == "rounds" and agent == "unit_economics":
        r["issues_resolved"] = [{"issue_id": "I1", "note": "Also resolved."}]  # races with market
    if step == "votes":
        r["vote"]["label"] = "conditional" if agent == "market" else "valid"
    if step == "critic_review":
        r["issues_opened"] = [{"title": "", "detail": "Missing CAPEX. More text.", "severity": "minor", "against_agent": "unit_economics"}]
    if step in ("drafts", "revise"):
        r["section"]["title"] = f"{agent} {step}"


def test_full_run_writes_verdict_and_plan(tmp_path):
    state, provider = run(full_run, tmp_path)
    assert state.status == "done", state.error
    assert state.verdict_label == "valid" and state.verdict_method == "tally"
    assert len(state.votes) == 4

    # Turn numbers and ledger ids are unique although expert turns ran concurrently.
    ns = [t.n for t in state.turns]
    assert len(ns) == len(set(ns))
    assert len([n for n in state.numbers.values() if n.label.endswith("figure")]) == len(
        [t for t in state.turns if t.message and t.message.get("numbers") and t.agent != "chair"]
    )

    # The request was answered; the blocking issue was resolved once, in round 1 only.
    assert [r.status for r in state.requests] == ["answered"]
    assert state.issue("I1").status == "resolved"
    assert len(state.issue("I1").history) == 2
    assert sum(1 for p, s, a in provider.calls if s == "rounds" and a != "critic") == 4

    # The plan: unit_economics revised after the critic's issue; the empty title was filled in.
    assert state.issue("I2").title == "Missing CAPEX"
    plan = json.loads((tmp_path / "plan.json").read_text())
    titles = {s["agent"]: s["title"] for s in plan["sections"]}
    assert titles == {"raw_material": "raw_material drafts", "market": "market drafts", "unit_economics": "unit_economics revise"}
    assert plan["sections"][0]["steps"] == [] and plan["omitted_sections"] == []
    assert state.outputs == ["verdict.json", "plan.json"]


# --- failures ---------------------------------------------------------------------------------


def broken_expert(phase, step, agent, user, r):
    full_run(phase, step, agent, user, r)
    if agent == "regulatory":
        return "not json"


def test_failing_agent_is_skipped(tmp_path):
    state, _ = run(broken_expert, tmp_path)
    assert state.status == "done"
    assert any("regulatory failed" in e for e in state.events)
    assert {v["agent"] for v in state.votes} == {"raw_material", "market", "unit_economics"}


def no_brief(phase, step, agent, user, r):
    return "not json"


def test_run_fails_without_brief(tmp_path):
    from tai.run import RunFailed

    with pytest.raises(RunFailed):
        run(no_brief, tmp_path)
    state = RunState.load(tmp_path)
    assert state.status == "failed" and "no brief" in state.error


# --- the no-bare-numbers rule -----------------------------------------------------------------


def test_bare_numbers_are_refused():
    check_no_bare_numbers({"numbers": [number("t001.n1", 4.5)], "flag": True, "missing": None})
    with pytest.raises(BareNumberError):
        check_no_bare_numbers({"reasons": [{"text": "x", "score": 3}]})
    with pytest.raises(BareNumberError):  # a number object with an extra key is not a ledger entry
        check_no_bare_numbers({**number("t001.n1", 4.5), "turn": 1})


def test_schema_keeps_title_properties():
    for phase, step, who in [(S, "checks", "raw_material"), (P, "drafts", "raw_material")]:
        schema = json.dumps(strict_json_schema(message_model(step_spec(phase, step, who))))
        assert '"title": {' in schema


# --- API --------------------------------------------------------------------------------------


def test_post_runs_runs_in_background(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from tai.api.app import create_app
    from tai.bootstrap.config import BootstrapConfig, ModelCatalog

    monkeypatch.setenv("TAI_RUNS_DIR", str(tmp_path))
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
        assert client.get("/runs/../etc").status_code == 404
