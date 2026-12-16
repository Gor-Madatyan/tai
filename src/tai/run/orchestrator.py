"""The orchestrator: runs one idea through the phases, one turn at a time, and writes the outputs.

    intake -> screen -+-> debate -> verdict -+-> plan -> end
                      +--(confirmed fail)--> verdict  +--(not_valid)--> end

The phase order comes from `next_phase`; this module runs the turns inside each phase (see
docs/speaking-model.md). No two turns run at once, except the debaters' answers to the chair's
final question, which change no issue, and the screen checks when `screen.parallel` is set.

    intake:  chair normalize
    screen:  chair open -> screeners' checks (in creator order, or concurrent) -> critic review
             -> a confirmed fail: verdict, with the label fixed at not_valid by code. Code derives
             each screener's result: any check with status fail fails it
    debate:  chair open; for each pass: each expert in creator order (minus skipped ones) speaks,
             then the chair moderates; a question to the chair is routed (decision model, else the
             chair), answered, delivered, and the asker continues; the chair's `next` may call the
             critic, skip an expert or end the phase
    verdict: critic final opinion (settles the issue statuses) -> chair final question (optional)
             -> experts answer (concurrently; no issue changes) -> code sets the label from the issue list
             -> chair writes the reasons, changes and every expert's position
    plan:    chair open -> drafts in order (each planner fills the plan fields it owns), with
             moderation -> critic review (+ moderation) -> revise (planners with open plan
             issues) -> critic re-review -> chair summary; code assembles plan.json. Issues from
             before the plan are settled: their statuses no longer change

A chair turn that fails fails the run (RunFailed). An expert or critic turn that fails, or hits a
cap, is logged in `state.events` and skipped, with two exceptions that also fail the run: a
planner that owns plan fields and delivers no section, and a plan that leaves a blocking issue
standing under a `valid` verdict (the label computed at the end must equal the published one). The state is kept in memory and saved to
`<trace_dir>/state.json` once, when the run ends or fails (every finished turn is also appended to
`<trace_dir>/turns.jsonl` as the run goes); agent_log.jsonl and brief.md are
written then too (see tai.run.outputs).
"""

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tai.bootstrap.pack import Pack
from tai.inference import InferenceProvider
from tai.orchestrator.phases import (
    BUILTIN_IDS,
    CHAIR_ID,
    CRITIC_ID,
    PhaseId,
    next_phase,
)
from tai.run.outputs import (
    VERDICT_FILE,
    derive_input_id,
    write_agent_log,
    write_brief,
    write_plan,
    write_verdict,
)
from tai.run.router import CHAIR_OPTION, Router
from tai.run.schema import ANSWER_STEP, CHAIR_SELF, MODERATE_STEP, OPEN_STEP
from tai.run.state import (
    CapReached,
    InboxItem,
    Question,
    RunState,
    STANDING,
    TURNS_FILE,
    TurnRecord,
    TurnRules,
)
from tai.run.turn import TurnFailed, run_turn

log = logging.getLogger(__name__)

CONTINUE_AFTER_ANSWER = "The chair has answered your question (below). Continue your task with it."
CONTINUE_ANSWER = "The chair has answered the question you asked while answering (below). Now give your full answer."
PLAN_CLOSING_TURNS = 3  # critic review, critic re-review, assemble


def _ends_run(check: dict[str, Any]) -> bool:
    """A screen check that can end the run once the critic confirms it: a fail that would stop the
    idea. A fail of something the company can change is a blocking issue for the debate."""
    return check["status"] == "fail" and bool(check.get("would_stop_idea", True))


class RunFailed(Exception):
    """The run cannot go on: a chair turn failed, or a phase could not produce what the run needs.
    The state has status failed and the reason."""


class _PhaseCapped(Exception):
    """The chair cannot take another turn in this phase: the phase cap is reached."""


@dataclass
class _Ctx:
    """Where an open-ended phase (debate, plan stages) stands, for moderation rules and texts."""

    phase: PhaseId
    order: list[str]
    skipped: set[str] = field(default_factory=set)
    pass_no: int = 1
    passes: int = 1
    ended: bool = False
    chain: list[str] = field(default_factory=list)  # askers waiting for an answer, outermost first
    require_openings: bool = False  # debate: end_phase only after every expert has spoken
    can_call_critic: bool = True
    ignore_next: bool = False  # the caller does not act on `next` (e.g. after the plan's critic review)


class _Run:
    def __init__(self, provider: InferenceProvider, pack: Pack, state: RunState, run_dir: Path, router: Router | None) -> None:
        self.provider, self.pack, self.state, self.router = provider, pack, state, router
        self.run_dir = run_dir
        self.decision: dict[str, Any] | None = None  # the chair's decision, kept to write verdict.json again after the plan
        self.settings = pack.phases

    # --- helpers --------------------------------------------------------------------------------

    def event(self, text: str) -> None:
        log.warning(text)
        self.state.events.append(text)

    def fail(self, reason: str) -> RunFailed:
        self.state.status, self.state.error = "failed", reason
        return RunFailed(reason)

    def members(self, phase: PhaseId) -> list[str]:
        return [a.id for a in self.pack.roster.members(phase)]

    def experts(self, phase: PhaseId) -> list[str]:
        """The phase's experts in the creator's speaking order."""
        tagged = [a.id for a in self.pack.roster.members(phase) if a.id not in BUILTIN_IDS]
        order = [a for a in self.pack.roster.order.get(phase, []) if a in tagged]
        return order + [a for a in tagged if a not in order]

    def room(self, phase: PhaseId, need: int) -> bool:
        return self.state.turns_left(phase, self.settings) >= need

    def left(self, phase: PhaseId, agent: str) -> int:
        return self.state.agent_turns_left(phase, agent, self.settings)

    async def turn(self, agent: str, phase: PhaseId, step: str, **kw: Any) -> TurnRecord | None:
        """One turn. None if an expert or critic turn hit a cap or failed (logged as an event).
        A chair turn that fails raises RunFailed; one that hits the phase cap raises _PhaseCapped."""
        try:
            return await run_turn(self.provider, self.pack, self.state, agent, phase, step, **kw)
        except CapReached as e:
            if agent == CHAIR_ID:
                raise _PhaseCapped(str(e)) from None
            self.event(f"{phase}/{step}: skipped {agent}: {e}")
        except TurnFailed as e:
            if agent == CHAIR_ID:
                raise self.fail(f"chair turn {phase}/{step} failed after {e.record.attempts} attempts: {e.record.errors[-1:]}") from None
            self.event(f"{phase}/{step}: {agent} failed after {e.record.attempts} attempts: {e.record.errors[-1:]}")
        return None

    # --- the chair's opening and moderation -----------------------------------------------------

    async def open_phase(self, phase: PhaseId, order: list[str]) -> None:
        members = self.members(phase)
        others = [a for a in members if a != CHAIR_ID]
        extra = (
            f"Members of this phase who get an opening: {', '.join(f'`{a}`' for a in others)}.\n"
            f"Experts' speaking order: {', '.join(f'`{a}`' for a in order) or '(none)'}."
        )
        await self.turn(CHAIR_ID, phase, OPEN_STEP, rules=TurnRules(members=frozenset(members)), extra=extra)

    def end_error(self, ctx: _Ctx) -> str | None:
        if ctx.require_openings:
            silent = [a for a in ctx.order if a not in ctx.skipped and self.state.ok_turns(ctx.phase, a) == 0 and self.left(ctx.phase, a) > 0]
            if silent:
                return f"{silent} have not spoken in this phase yet"
        scope = PhaseId.PLAN if ctx.phase == PhaseId.PLAN else None
        blocking = [i.id for i in self.state.open_issues("blocking", phase=scope)]
        if blocking:
            return f"blocking issues {blocking} are open; they must be answered, resolved or marked as data gaps first"
        return None

    def route_targets(self, phase: PhaseId, ctx: _Ctx, q: Question) -> list[str]:
        waiting = set(ctx.chain) | {q.from_agent}
        return [a for a in self.members(phase) if a != CHAIR_ID and a not in waiting and self.left(phase, a) > 0]

    async def moderate(self, ctx: _Ctx, pending: Question | None) -> dict[str, Any]:
        phase, state = ctx.phase, self.state
        in_chain = bool(ctx.chain) or pending is not None
        unused_next = in_chain or ctx.ignore_next
        needs_route = pending is not None and pending.to_agent is None
        targets = self.route_targets(phase, ctx, pending) if pending is not None else []
        # Only an expert that has spoken in this phase may be skipped (in the plan: has drafted).
        experts = [
            a for a in ctx.order
            if a not in ctx.skipped and (not ctx.require_openings or state.ok_turns(phase, a) > 0)
        ]
        if unused_next:  # `next` is ignored (until the question chain ends), so do not police it
            rules = TurnRules(skippable=frozenset(ctx.order), can_call_critic=True)
        else:
            rules = TurnRules(
                skippable=frozenset(experts), end_phase_error=self.end_error(ctx),
                can_call_critic=ctx.can_call_critic and CRITIC_ID in self.members(phase) and self.left(phase, CRITIC_ID) > 0,
            )
        rules.members = frozenset(self.members(phase))
        rules.route_question = pending if needs_route else None
        rules.route_targets = frozenset(targets)

        lines = [
            f"Experts' speaking order: {', '.join(f'`{a}`' for a in ctx.order)}"
            + (f"; skipped: {', '.join(f'`{a}`' for a in sorted(ctx.skipped))}" if ctx.skipped else "")
            + f". Pass {ctx.pass_no} of {ctx.passes}.",
            f"Turns left in this phase: {state.turns_left(phase, self.settings)}; per agent: "
            + ", ".join(f"`{a}` {self.left(phase, a)}" for a in self.members(phase) if a != CHAIR_ID) + ".",
        ]
        blocking = [i.id for i in state.open_issues("blocking")]
        lines.append(f"Open blocking issues: {', '.join(blocking) or 'none'}.")
        last_chair = max((t.n for t in state.turns if t.agent == CHAIR_ID and t.status == "ok"), default=0)
        unassigned = [
            i.id for i in state.issues
            if i.against_agent is None and i.status == "open" and i.history and i.history[0].turn > last_chair
        ]
        if unassigned:
            lines.append(f"New issues that concern no agent yet (assign them if they concern one): {', '.join(unassigned)}.")
        if pending is not None:
            if needs_route:
                hint = f" The decision model's note: {pending.decider_note}." if pending.decider_note else ""
                lines.append(
                    f"Question {pending.id} from `{pending.from_agent}` is waiting for a route: \"{pending.question}\". "
                    f"Set `route.to` to one of {', '.join(f'`{a}`' for a in targets) or '(nobody can answer)'}, or "
                    f"`{CHAIR_SELF}` to answer it yourself in `route.answer` (procedural or scope questions only).{hint}"
                )
            else:
                lines.append(
                    f"Question {pending.id} from `{pending.from_agent}` (\"{pending.question}\") was routed by code "
                    f"to `{pending.to_agent}`; leave `route` null."
                )
        if in_chain:
            lines.append("A question is being answered: `next` takes effect only after it is answered, so use `continue`.")
        elif ctx.ignore_next:
            lines.append("`next` is not used after this turn; set it to `continue`.")
        elif rules.end_phase_error:
            lines.append(f"end_phase is not allowed now: {rules.end_phase_error}.")
        else:
            lines.append("end_phase is allowed now.")
        if not rules.can_call_critic:
            lines.append("call_critic is not available now.")
        if not unused_next:
            lines.append(f"skip_agent may name: {', '.join(f'`{a}`' for a in experts) or 'nobody now'}.")

        rec = await self.turn(CHAIR_ID, phase, MODERATE_STEP, rules=rules, extra="\n".join(lines))
        assert rec is not None and rec.message is not None
        mod = rec.message["moderation"]
        if needs_route and pending is not None and mod["route"] is not None:
            pending.to_agent, pending.chosen_by = mod["route"]["to"], "chair"
            if pending.to_agent == CHAIR_SELF:
                pending.status, pending.answer, pending.answer_turn = "answered", mod["route"]["answer"], rec.n
        return mod

    # --- turns with moderation and questions ----------------------------------------------------

    async def speak(
        self, agent: str, ctx: _Ctx, step: str, *, ask: bool, question: Question | None = None,
        extra: str | None = None, rules: TurnRules | None = None,
    ) -> tuple[TurnRecord | None, dict[str, Any] | None]:
        """An expert or critic turn, then the chair's moderation; if the turn asked the chair a
        question, route it, get it answered, and let the agent continue. Returns the agent's last
        successful turn and the last moderation."""
        phase = ctx.phase
        if question is not None:
            ask = ask and question.depth < self.settings.max_request_depth
        rec = await self.turn(agent, phase, step, ask=ask, question=question, extra=extra, rules=rules)
        if rec is None or rec.message is None:
            return None, None
        q = None
        if ask and rec.message.get("ask_chair"):
            depth = question.depth + 1 if question else 1
            q = self.state.new_question(phase, agent, rec.message["ask_chair"], depth, rec.n)
            await self.route_by_model(ctx, q)
        mod = await self.moderate(ctx, q)
        if q is None:
            return rec, mod
        ctx.chain.append(agent)
        try:
            await self.resolve(ctx, q)
        finally:
            ctx.chain.pop()
        cont = CONTINUE_ANSWER if question is not None else CONTINUE_AFTER_ANSWER
        if opened := [i["id"] for i in rec.message.get("issues_opened", []) if i.get("id")]:
            cont += (f" Your reply before the question is recorded, with the issues it opened ({', '.join(opened)}): "
                     "do not open them again; update them if the answer changes them.")
        cont_extra = f"{extra}\n{cont}" if extra else cont
        rec2, mod2 = await self.speak(agent, ctx, step, ask=False, question=question, extra=cont_extra, rules=rules)
        return (rec2 or rec), (mod2 or mod)

    async def route_by_model(self, ctx: _Ctx, q: Question) -> None:
        targets = self.route_targets(ctx.phase, ctx, q)
        q.candidates = targets
        if self.router is None or not targets:
            return
        res = await self.router.route(q.question, {a: self.pack.roster.get(a).role for a in targets})
        q.probabilities, q.confidence, q.decider_model = res.probabilities, res.confidence, res.model
        if res.choice is not None and res.choice != CHAIR_OPTION and res.choice in targets:
            q.to_agent, q.chosen_by = res.choice, "decider"
        else:
            q.decider_note = res.note or "the decision model suggests that you answer it yourself"

    async def resolve(self, ctx: _Ctx, q: Question) -> None:
        """Get `q` answered (unless the chair already answered it) and deliver the answer."""
        if q.to_agent is None:
            q.status, q.note = "unanswered", "nobody was routed"
        elif q.to_agent != CHAIR_SELF:
            if self.left(ctx.phase, q.to_agent) <= 0:
                q.status, q.note = "unanswered", f"{q.to_agent} has no turns left"
            else:
                rec, _ = await self.speak(q.to_agent, ctx, ANSWER_STEP, ask=True, question=q)
                if rec is not None and rec.message is not None:
                    q.status, q.answer, q.answer_turn = "answered", rec.message["answer"]["text"], rec.n
                else:
                    q.status, q.note = "unanswered", f"{q.to_agent}'s answer turn failed"
        if q.status == "answered":
            self.state.send(q.from_agent, InboxItem(kind="answer", question_id=q.id, text=q.answer or ""))
        else:
            self.event(f"{ctx.phase}: question {q.id} from {q.from_agent} not answered: {q.note}")
            self.state.send(q.from_agent, InboxItem(kind="info", text=f"Your question {q.id} could not be answered: {q.note}."))

    async def apply_next(self, ctx: _Ctx, mod: dict[str, Any] | None, critic_step: str) -> None:
        """Act on the chair's `next` after a turn (and its question chain) is over."""
        critic_called = False
        while mod is not None and not ctx.ended:
            nxt = mod["next"]
            match nxt["action"]:
                case "skip_agent" if nxt["agent"] in ctx.order:
                    ctx.skipped.add(nxt["agent"])
                    self.state.skipped.setdefault(ctx.phase, []).append(nxt["agent"])
                case "end_phase":
                    if (err := self.end_error(ctx)) is None:
                        ctx.ended = True
                    else:  # the state changed since the check; carry on
                        self.event(f"{ctx.phase}: end_phase ignored: {err}")
                case "call_critic" if not critic_called and ctx.can_call_critic and self.room(ctx.phase, 2):
                    critic_called = True
                    _, mod = await self.speak(CRITIC_ID, ctx, critic_step, ask=True)
                    continue
            return

    # --- phases ---------------------------------------------------------------------------------

    async def intake(self) -> None:
        await self.turn(CHAIR_ID, PhaseId.INTAKE, "normalize")
        if self.state.brief is None:
            raise self.fail("intake produced no brief")

    async def screen(self) -> bool:
        """True if the critic confirmed at least one screening fail."""
        phase, order = PhaseId.SCREEN, self.experts(PhaseId.SCREEN)
        await self.open_phase(phase, order)
        if self.settings.screen.parallel:
            records = await asyncio.gather(*(self.turn(a, phase, "checks") for a in order))
        else:
            records = [await self.turn(a, phase, "checks") for a in order]
        checks = {a: r for a, r in zip(order, records, strict=True) if r is not None and r.message is not None}
        # Every failed or unknown check becomes one issue, opened by code in speaking order: the
        # finding is recorded once, and the debate or the verdict picks it up from the issue list.
        opened = [x for r in checks.values() for x in self.state.open_check_issues(r)]
        # The result is derived here, never taken from the model: a failed check fails the screener
        # only when the screener says the fail would stop the idea. A fail of a specification the
        # company can meet by its own work (would_stop_idea false) is a blocking issue for the debate,
        # not a reason to end the run (bench 1512i: P02 ended not_valid on the profile's 90 µm against
        # a 40 µm standard the listed mills reach, a check its own screener marked false).
        failing = {
            a: r.message["screen_check"] for a, r in checks.items()
            if any(_ends_run(c) for c in r.message["screen_check"]["checks"])
        }
        names = ", ".join(f"`{a}`" for a in failing)
        listed = "; ".join(f"{x} ({i.severity}, {i.status}, from `{i.opened_by}`): {i.title}" for x in opened if (i := self.state.issue(x)))
        extra = f"Screeners that reported fail: {names}. Give exactly one review for each of them." if failing \
            else "No screener reported fail; `fail_reviews` stays empty."
        if listed:
            extra += f"\nIssues code opened from the checks (do not open them again): {listed}."
        review = await self.turn(
            CRITIC_ID, phase, "critic_review", rules=TurnRules(fail_agents=frozenset(failing), mergeable=frozenset(opened)),
            extra=extra,
        )
        if review is not None and review.message is not None:
            # One finding seen by two screeners becomes one issue (the critic names the sets).
            self.state.merge_duplicates(review.message.get("duplicates") or [], review.n)
        if not failing:
            return False
        if review is None or review.message is None:
            # Unreviewed fails are not confirmed: the debate gets to judge the idea instead.
            self.event("screen: the critic did not review the fails; continuing to the debate")
            return False
        for fr in review.message["fail_reviews"]:
            # A fail the critic finds a change would meet is not confirmed, whatever `confirmed` says.
            if fr["confirmed"] and not fr["fixable_by_change"] and fr["agent"] in failing:
                ids = list(dict.fromkeys(self.state.kept(c["issue_id"]) for c in failing[fr["agent"]]["checks"] if _ends_run(c)))
                for x in ids:
                    self.state.confirm_fail(x, review.n, fr["reason"])
                self.state.screen_fails.append({"agent": fr["agent"], "critic_reason": fr["reason"], "issue_ids": ids})
        return bool(self.state.screen_fails)

    async def debate(self) -> None:
        phase = PhaseId.DEBATE
        passes = self.settings.debate.max_rounds
        ctx = _Ctx(phase, order=self.experts(phase), passes=passes, require_openings=True)
        try:
            await self.open_phase(phase, ctx.order)
            for p in range(1, passes + 1):
                ctx.pass_no = p
                self.state.debate_passes = p
                step = "openings" if p == 1 else "rounds"
                for a in ctx.order:
                    if ctx.ended:
                        break
                    if not self.room(phase, 2):
                        self.event("debate: the phase turn cap is reached")
                        ctx.ended = True
                        break
                    if a in ctx.skipped or self.left(phase, a) <= 0:
                        continue
                    _, mod = await self.speak(a, ctx, step, ask=True, extra=f"This is pass {p} of {passes}.")
                    await self.apply_next(ctx, mod, "review")
                if ctx.ended:
                    break
                if not self.room(phase, 2):
                    self.event("debate: the phase turn cap is reached")
                    break
                if all(a in ctx.skipped or self.left(phase, a) <= 0 for a in ctx.order):
                    break
        except _PhaseCapped as e:
            self.event(f"debate: ended by the cap: {e}")

    async def verdict(self, screen_failed: bool) -> None:
        try:
            if screen_failed:
                await self._explain_screen_fail()
            else:
                await self._decide()
        except _PhaseCapped as e:
            raise self.fail(f"verdict: {e}") from None

    async def _explain_screen_fail(self) -> None:
        state = self.state
        state.verdict_label, state.verdict_method = state.computed_label(), "screen_fail"
        lines = [f"- `{f['agent']}` ({', '.join(f['issue_ids'])}): {f['critic_reason']}" for f in state.screen_fails]
        ruling = ", ".join(i.id for i in state.idea_issues("blocking", ("infeasible",)))
        extra = (
            f"The verdict set by code is `{state.verdict_label}`. There was no debate.\nConfirmed fails:\n" + "\n".join(lines)
            + f"\nIssues that rule the idea out (your reasons must cite them, together): {ruling}."
        )
        record = await self.turn(CHAIR_ID, PhaseId.VERDICT, "explain", extra=extra)
        assert record is not None and record.message is not None
        explanation = record.message["explanation"]
        state.outputs.append(write_verdict(state, self.run_dir, self.pack.roster, explanation=explanation).name)

    async def _decide(self) -> None:
        phase, state = PhaseId.VERDICT, self.state
        debaters = [a for a in self.experts(PhaseId.DEBATE) if state.ok_turns(PhaseId.DEBATE, a) > 0]
        if not debaters:
            raise self.fail("the debate produced no expert turn")
        names = ", ".join(f"`{a}`" for a in debaters)
        to_settle = [i.id for i in state.issues if i.about == "idea" and i.status in ("answered", "infeasible")]
        standing = [i.id for i in state.issues if i.about == "idea" and i.status in STANDING and not i.merged_into]
        opinion = await self.turn(
            CRITIC_ID, phase, "critic_final", rules=TurnRules(mergeable=frozenset(standing)),
            extra=f"Debate experts: {names}.\nIssues to settle (answered or infeasible): {', '.join(to_settle) or 'none'}."
                  f"\nStanding idea issues you may merge as duplicates: {', '.join(standing) or 'none'}.",
        )
        if opinion is not None and opinion.message is not None:
            state.critic_opinion = opinion.message["final_opinion"]
            # One finding recorded by several experts becomes one issue before the label is set.
            state.merge_duplicates(opinion.message.get("duplicates") or [], opinion.n)
        fq = await self.turn(CHAIR_ID, phase, "final_question", extra=f"Debate experts who would answer, in order: {names}.")
        assert fq is not None and fq.message is not None
        question = (fq.message["final_question"]["question"] or "").strip()
        if question:
            state.final_question = question
            # The debaters answer the same question independently and see no one else's answer,
            # so they answer at the same time. One turn is kept for the decision.
            room = max(self.state.turns_left(phase, self.settings) - 1, 0)
            answering = debaters[:room]
            for a in debaters[room:]:
                self.event(f"verdict: no room for {a}'s final answer")
            for a in answering:
                state.send(a, InboxItem(kind="note", turn=fq.n, text=f"Final question: {question}"))
            # After the critic's final review nobody may mark an issue infeasible: it would be unreviewed.
            await asyncio.gather(*(
                self.turn(a, phase, "final_answer", rules=TurnRules(allow_infeasible=False)) for a in answering
            ))
        # The label follows from the issue list; the chair only writes the texts around it.
        state.verdict_label, state.verdict_method = state.computed_label(), "chair"
        record = await self.turn(
            CHAIR_ID, phase, "decide", rules=TurnRules(positions_for=frozenset(debaters)), extra=self.decide_extra(names),
        )
        assert record is not None and record.message is not None
        self.decision = decision = record.message["decision"]
        state.outputs.append(write_verdict(state, self.run_dir, self.pack.roster, decision=decision).name)

    def rewrite_verdict(self) -> None:
        """verdict.json again, after the plan, with the blocking issues the plan left standing
        (bench 15.12: the plan's CAPEX was over the budget, verdict.json said only that the fit
        was unproven). The label and the chair's texts stay as they were."""
        if self.decision is not None:
            write_verdict(self.state, self.run_dir, self.pack.roster, decision=self.decision)

    def decide_extra(self, names: str) -> str:
        state, label = self.state, self.state.verdict_label

        def ids(issues: list[Any]) -> str:
            return ", ".join(i.id for i in issues) or "none"

        infeasible = state.idea_issues("blocking", ("infeasible",))
        blocking = state.idea_issues("blocking", ("open", "answered", "data_gap"))
        minor = state.idea_issues("minor", ("open", "answered", "data_gap"))
        rule = {
            "not_valid": "a blocking issue is marked infeasible: the cited facts show no change can fix it",
            "valid_with_changes": "blocking issues still stand that a change, test, quote or figure could settle",
            "valid": "no blocking issue stands",
        }[label]
        lines = [
            f"The verdict set by code is `{label}`: {rule}. Do not name it in any text.",
            f"Debate experts (give one position for each): {names}.",
        ]
        if label == "not_valid":
            lines.append(f"Issues your reasons must cite, together: {ids(infeasible)}. `changes` stays empty.")
        elif label == "valid_with_changes":
            lines.append(f"Issues your reasons must cite, together: {ids(blocking)}.")
            lines.append(f"Standing blocking issues your changes must cite, together: {ids(blocking)}.")
            lines.append(f"Standing minor issues your changes may also cite: {ids(minor)}.")
        else:
            lines.append("`changes` stays empty; the reasons say why the idea holds, citing numbers or settled issues.")
        recommended = f"The critic recommends `{state.critic_opinion['label']}`." if state.critic_opinion else "The critic gave no final opinion."
        issues = "\n".join(
            f"- {i.id} [{i.severity}, {i.status}] against `{i.against_agent}`: {i.title}"
            for i in state.issues if i.about == "idea"
        ) or "(none)"
        return "\n".join(lines) + f"\n{recommended}\nIssues about the idea now:\n{issues}"

    async def plan(self) -> None:
        phase, state = PhaseId.PLAN, self.state
        owners = self.settings.plan.owners
        order = [a for a in self.experts(phase) if self.settings.plan.fields_of(a)]
        for a in self.experts(phase):
            if a not in order:
                self.event(f"plan: {a} owns no plan field (the roster's plan_owners); it does not draft")
        if not order:
            self.event("plan: no planner owns a plan field; no plan written")
            return
        # require_openings: the chair cannot end the drafting or skip a planner before it has drafted.
        ctx = _Ctx(phase, order=order, can_call_critic=False, require_openings=True)
        sections: dict[str, dict[str, Any]] = {}
        try:
            await self.open_phase(phase, order)
            for a in order:
                if ctx.ended:
                    break
                if not self.room(phase, 2 + PLAN_CLOSING_TURNS):
                    self.event("plan: drafting stopped to leave room for the closing turns")
                    break
                if a in ctx.skipped or self.left(phase, a) <= 0:
                    continue
                fields = ", ".join(f"`{f}`" for f in self.settings.plan.fields_of(a))
                rec, mod = await self.speak(a, ctx, "drafts", ask=True, extra=f"Your plan fields: {fields}.")
                if rec is not None and rec.message is not None and "section" in rec.message:
                    sections[a] = rec.message["section"]
                await self.apply_next(ctx, mod, "critic_review")
            if lost := [a for a in order if a not in sections]:
                fields = ", ".join(f for a in lost for f in self.settings.plan.fields_of(a))
                raise self.fail(f"plan: no section from {lost}, who own {fields}; no plan written")
            if self.room(phase, 1 + PLAN_CLOSING_TURNS):
                review = _Ctx(phase, order=order, can_call_critic=False, ignore_next=True)
                rules, extra = self._plan_review_rules()
                rec, _ = await self.speak(CRITIC_ID, review, "critic_review", ask=False, rules=rules, extra=extra)
                if rec is not None and rec.message is not None:
                    state.merge_duplicates(rec.message.get("duplicates") or [], rec.n)
            revised: list[str] = []
            for _ in range(self.settings.plan.max_revisions):
                targets = [
                    a for a in order
                    if a in sections and any(i.against_agent == a for i in state.open_issues(phase=phase))
                ]
                if not targets:
                    break
                rctx = _Ctx(phase, order=targets, can_call_critic=False)
                for a in targets:
                    if rctx.ended or a in rctx.skipped:
                        continue
                    if not self.room(phase, 2 + 2):
                        self.event("plan: revising stopped to leave room for the closing turns")
                        break
                    rec, mod = await self.speak(a, rctx, "revise", ask=True)
                    if rec is not None and rec.message is not None and "section" in rec.message:
                        sections[a] = rec.message["section"]
                        revised.append(a)
                    await self.apply_next(rctx, mod, "critic_review")
            if revised and self.room(phase, 2):
                names = ", ".join(f"`{a}`" for a in dict.fromkeys(revised))
                rules, extra = self._plan_review_rules()
                rec = await self.turn(CRITIC_ID, phase, "critic_rereview", rules=rules, extra=f"Revised sections: {names}.\n{extra}")
                if rec is not None and rec.message is not None:
                    state.merge_duplicates(rec.message.get("duplicates") or [], rec.n)
        except _PhaseCapped as e:
            self.event(f"plan: the phase cap stopped the plan before the summary: {e}")
            state.outputs.append(write_plan(state, self.run_dir, sections, owners, None).name)
            self.rewrite_verdict()
            return
        delivered = ", ".join(f"`{f}`" for f in owners if owners[f] in sections) or "none"
        outline: dict[str, Any] | None = None
        try:
            rec = await self.turn(CHAIR_ID, phase, "assemble", extra=f"Plan fields delivered: {delivered}.")
            assert rec is not None and rec.message is not None
            outline = rec.message["plan"]
        except _PhaseCapped as e:
            self.event(f"plan: no room for the plan summary: {e}")
        state.outputs.append(write_plan(state, self.run_dir, sections, owners, outline).name)
        self.rewrite_verdict()

    def _plan_review_rules(self) -> tuple[TurnRules, str]:
        """The plan critic's review sees the issues still standing from before the plan, so that it
        cites them instead of opening them again, and may merge an issue opened in the plan into the
        earlier one it repeats (bench 1512i: P08's plan review opened "Perlite grinding step asserted
        without a grinding-sequence trial" next to the debate's "Grinding sequence for expanded
        perlite undefined"; the titles share too few words for the lexical repeat check)."""
        state = self.state
        standing = [i for i in state.issues if i.about == "idea" and i.status in STANDING and not i.merged_into]
        earlier = [i for i in standing if i.phase != PhaseId.PLAN]
        lines = "\n".join(f"- {i.id} ({i.severity}, {i.status}, `{i.against_agent or 'unassigned'}`): {i.title}" for i in earlier)
        extra = (
            "Issues still standing from before the plan (cite them; do not open them again):\n" + (lines or "(none)")
            + f"\nIssues you may merge as duplicates: {', '.join(i.id for i in standing) or 'none'}."
        )
        return TurnRules(mergeable=frozenset(i.id for i in standing)), extra

    def check_label(self) -> None:
        """The published label must still follow from the issue list at the end of the run. Issues
        from before the plan are settled, so only a blocking issue the plan opened and left standing
        can change it, and only under a `valid` verdict."""
        state = self.state
        if state.verdict_label is not None and (now := state.computed_label()) != state.verdict_label:
            standing = [i.id for i in state.idea_issues("blocking", ("open", "answered", "data_gap", "infeasible")) if i.phase == PhaseId.PLAN]
            raise self.fail(
                f"the label computed at the end ({now}) differs from the published one ({state.verdict_label}): "
                f"the plan left blocking issues {standing} standing"
            )


async def run_idea(
    provider: InferenceProvider, pack: Pack, state: RunState, run_dir: Path, *,
    router: Router | None = None, trace_dir: Path | None = None,
) -> RunState:
    """Run a new idea (a fresh `state`) to the end. verdict.json (and plan.json when there is a
    plan), agent_log.jsonl and brief.md go to `run_dir`; state.json, which quotes the data, goes to
    `trace_dir` (default: `run_dir`), once, at the end or on failure. `router` routes questions
    with a decision model; None: the chair always routes. Raises RunFailed when the run cannot go
    on (the state says why)."""
    trace_dir = trace_dir or run_dir
    if not state.input_id:
        state.input_id = derive_input_id(state.idea_source)
    state.journal_to(trace_dir / TURNS_FILE)
    run = _Run(provider, pack, state, run_dir, router)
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
        run.check_label()
    except RunFailed:
        _finish(state, run_dir, trace_dir)
        raise
    except Exception as e:
        failure = run.fail(f"{type(e).__name__}: {e}")
        _finish(state, run_dir, trace_dir)
        raise failure from e
    state.status = "done"
    _finish(state, run_dir, trace_dir)
    return state


def _finish(state: RunState, run_dir: Path, trace_dir: Path) -> None:
    """The log of every message, the one-page brief (when there is a verdict) and the state."""
    state.outputs.append(write_agent_log(state, run_dir).name)
    if (run_dir / VERDICT_FILE).exists() and VERDICT_FILE in state.outputs:
        state.outputs.append(write_brief(state, run_dir).name)
    state.save(trace_dir)
