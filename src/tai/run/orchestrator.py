"""The orchestrator: runs one idea through the phases, turn by turn, and writes the outputs.

    intake -> screen -+-> debate -> verdict -+-> plan -> end
                      +--(confirmed fail)--> verdict  +--(not_valid)--> end

The phase order comes from `next_phase`; this module runs the steps inside each phase. Expert
turns within one step run concurrently (they do not see each other's reply in that step; they
see everything before it). The critic and the chair run alone. After every step, the questions
agents queued for each other (`needs`) are answered before the next step starts.

A turn that hits a cap or fails is logged in `state.events` and skipped. The run fails only when
a phase cannot produce what it must: intake without a brief, a debate without votes, a verdict
without an explanation. Code, not the chair, decides the verdict label: a confirmed screen fail
means not_valid, otherwise `tally_votes` decides.
"""

import asyncio
import logging
from pathlib import Path
from typing import Any

from tai.bootstrap.pack import Pack
from tai.inference import InferenceProvider
from tai.orchestrator.phases import BUILTIN_IDS, CHAIR_ID, CRITIC_ID, PhaseId, Vote, next_phase, tally_votes
from tai.run.outputs import write_plan, write_verdict
from tai.run.schema import ANSWER_STEP
from tai.run.state import CapReached, RunState, TurnRecord
from tai.run.turn import TurnFailed, run_turn

log = logging.getLogger(__name__)


class RunFailed(Exception):
    """A phase could not produce what the run needs. The state has status failed and the reason."""


class _Run:
    def __init__(self, provider: InferenceProvider, pack: Pack, state: RunState, run_dir: Path) -> None:
        self.provider, self.pack, self.state, self.run_dir = provider, pack, state, run_dir

    # --- turns ----------------------------------------------------------------------------------

    def event(self, text: str) -> None:
        log.warning(text)
        self.state.events.append(text)

    async def turn(self, agent: str, phase: PhaseId, step: str, **kw: Any) -> TurnRecord | None:
        """One turn, or None if it hit a cap or failed (logged as an event)."""
        try:
            return await run_turn(self.provider, self.pack, self.state, self.run_dir, agent, phase, step, **kw)
        except CapReached as e:
            self.event(f"{phase}/{step}: skipped {agent}: {e}")
        except TurnFailed as e:
            self.event(f"{phase}/{step}: {agent} failed after {e.record.attempts} attempts: {e.record.errors[-1:]}")
        return None

    async def step(self, agents: list[str], phase: PhaseId, step: str, **kw: Any) -> dict[str, TurnRecord]:
        """The same step for several agents at once, then the requests they queued.
        Returns the successful turns by agent id."""
        records = await asyncio.gather(*(self.turn(a, phase, step, **kw) for a in agents))
        await self.dispatch(phase)
        return {a: r for a, r in zip(agents, records, strict=True) if r is not None}

    async def dispatch(self, phase: PhaseId) -> None:
        """Answer every queued request in this phase. Answers cannot ask further questions (the
        answer step has no `needs`), but the loop keeps going until nothing is queued."""
        while queued := self.state.queued_requests(phase):
            await asyncio.gather(*(self._answer(r.id, r.to_agent, phase) for r in queued))

    async def _answer(self, request_id: str, agent: str, phase: PhaseId) -> None:
        req = self.state.request(request_id)
        assert req is not None
        try:
            await run_turn(
                self.provider, self.pack, self.state, self.run_dir, agent, phase, ANSWER_STEP, request_id=request_id
            )
            return
        except CapReached as e:
            note = f"not answered: {e}"
        except TurnFailed as e:
            note = f"answer turn t{e.record.n:03d} failed"
        except KeyError as e:  # e.g. the request names an agent that cannot answer
            note = f"cannot be answered: {e}"
        if req.status == "queued":
            req.status, req.note = "dropped", note
            self.event(f"{phase}: request {req.id} to {agent} dropped: {note}")
            self.state.save(self.run_dir)

    def experts(self, phase: PhaseId) -> list[str]:
        return [a.id for a in self.pack.roster.members(phase) if a.id not in BUILTIN_IDS]

    def fail(self, reason: str) -> RunFailed:
        self.state.status, self.state.error = "failed", reason
        self.state.save(self.run_dir)
        return RunFailed(reason)

    # --- phases ---------------------------------------------------------------------------------

    async def intake(self) -> None:
        await self.turn(CHAIR_ID, PhaseId.INTAKE, "normalize")
        if self.state.brief is None:
            raise self.fail("intake produced no brief")

    async def screen(self) -> bool:
        """True if the critic confirmed at least one screening fail."""
        checks = await self.step(self.experts(PhaseId.SCREEN), PhaseId.SCREEN, "checks")
        failing = {a: r.message["screen_check"] for a, r in checks.items() if r.message["screen_check"]["result"] == "fail"}
        if not failing:
            return False
        names = ", ".join(f"`{a}`" for a in failing)
        review = await self.turn(
            CRITIC_ID, PhaseId.SCREEN, "critic_confirm",
            extra=f"Screeners that reported fail: {names}. Give exactly one review for each of them.",
        )
        await self.dispatch(PhaseId.SCREEN)
        if review is None:
            # Unreviewed fails are not confirmed: the debate gets to judge the idea instead.
            self.event("screen: the critic did not review the fails; continuing to the debate")
            return False
        for fr in review.message["fail_reviews"]:
            if fr["confirmed"] and fr["agent"] in failing:
                failed_checks = [c for c in failing[fr["agent"]]["checks"] if c["status"] == "fail"]
                self.state.screen_fails.append(
                    {"agent": fr["agent"], "critic_reason": fr["reason"], "checks": failed_checks}
                )
        self.state.save(self.run_dir)
        return bool(self.state.screen_fails)

    async def debate(self) -> None:
        phase, experts = PhaseId.DEBATE, self.experts(PhaseId.DEBATE)
        await self.step(experts, phase, "openings")
        await self.step([CRITIC_ID], phase, "openings")
        for n in range(1, self.pack.phases.debate.max_rounds + 1):
            if not self.state.open_issues("blocking"):
                break
            await self.step(experts, phase, "rounds", extra=f"This is rebuttal round {n}.")
            await self.step([CRITIC_ID], phase, "rounds", extra=f"This is the review of rebuttal round {n}.")
        votes = await self.step(experts, phase, "votes")
        if not votes:
            raise self.fail("the debate produced no votes")
        self.state.votes = [{"agent": a, **r.message["vote"]} for a, r in votes.items()]
        self.state.save(self.run_dir)

    async def verdict(self, screen_failed: bool) -> None:
        state = self.state
        if screen_failed:
            state.verdict_label, state.verdict_method = "not_valid", "screen_fail"
            lines = [f"- `{f['agent']}`: {f['critic_reason']}" for f in state.screen_fails]
            extra = (
                "The verdict computed by code is `not_valid`: the screen phase found a hard "
                "constraint that cannot be met, and the critic confirmed it. There was no debate.\n"
                "Confirmed fails:\n" + "\n".join(lines)
            )
        else:
            label = tally_votes(Vote(agent=v["agent"], label=v["label"], blocking_issues=v["blocking_issues"]) for v in state.votes)
            state.verdict_label, state.verdict_method = label, "tally"
            lines = [f"- `{v['agent']}`: {v['label']} (blocking issues: {', '.join(v['blocking_issues']) or 'none'})" for v in state.votes]
            extra = f"The verdict computed by code from the votes is `{label}`.\nVotes:\n" + "\n".join(lines)
        state.save(self.run_dir)
        record = await self.turn(CHAIR_ID, PhaseId.VERDICT, "explain", extra=extra)
        if record is None:
            raise self.fail("the verdict has no explanation")
        state.outputs.append(write_verdict(state, record.message["explanation"], self.run_dir).name)
        state.save(self.run_dir)

    async def plan(self) -> None:
        phase, planners = PhaseId.PLAN, self.experts(PhaseId.PLAN)
        sections = await self.step(planners, phase, "drafts")
        await self.step([CRITIC_ID], phase, "critic_review")
        for _ in range(self.pack.phases.plan.max_revisions):
            targets = [a for a in sections if any(i.against_agent == a for i in self.state.open_issues())]
            if not targets:
                break
            sections |= await self.step(targets, phase, "revise")
        if not sections:
            self.event("plan: no planner produced a section; no plan written")
            return
        ids = ", ".join(f"`{a}`" for a in sections)
        outline = await self.turn(
            CHAIR_ID, phase, "assemble",
            extra=f"Agents with a section: {ids}. `section_order` may only name these.",
        )
        if outline is None:
            self.event("plan: the chair did not assemble the plan; no plan written")
            return
        latest = {a: r.message["section"] for a, r in sections.items()}
        self.state.outputs.append(write_plan(self.state, outline.message["plan"], latest, self.run_dir).name)
        self.state.save(self.run_dir)


async def run_idea(
    provider: InferenceProvider, pack: Pack, state: RunState, run_dir: Path
) -> RunState:
    """Run a new idea (a fresh `state`) to the end. Saves `run_dir/state.json` after every turn,
    and writes verdict.json (and plan.json when there is a plan) next to it.
    Raises RunFailed when a phase cannot produce what the run needs (the state says why)."""
    run = _Run(provider, pack, state, run_dir)
    state.save(run_dir)
    phase: PhaseId | None = PhaseId.INTAKE
    screen_failed = False
    try:
        while phase is not None:
            log.info("%s: phase %s", state.run_id, phase)
            match phase:
                case PhaseId.INTAKE:
                    await run.intake()
                case PhaseId.SCREEN:
                    screen_failed = await run.screen()
                case PhaseId.DEBATE:
                    await run.debate()
                case PhaseId.VERDICT:
                    await run.verdict(screen_failed)
                case PhaseId.PLAN:
                    await run.plan()
            phase = next_phase(phase, screen_failed=screen_failed, verdict=state.verdict_label)
    except RunFailed:
        raise
    except Exception as e:
        raise run.fail(f"{type(e).__name__}: {e}") from e
    state.status = "done"
    state.save(run_dir)
    return state
