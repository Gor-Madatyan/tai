"""The turn runner: one agent speaks once and returns a structured message.

    check caps -> pool + this turn's input -> call the agent's model with the step's JSON schema
    -> parse, validate (schema, then against the run state and the turn's rules)
    -> apply to the state -> append (turn input, applied reply) to the agent's pool

A reply that is cut off (`finish_reason == "length"`) is retried fresh with double the token
budget (up to the roster ceiling). One with no text, because the model spent the whole budget
reasoning, is most often a model that reasons in circles, which more budget alone does not cure:
its retry also reasons one effort level lower (high, medium, low), or, already at low, with
reasoning capped at half the budget, and its turn message says that the last attempt ran out
before answering. The end of the reasoning text is kept in `TurnRecord.cut_off_reasoning`. An empty reply, a reply that is not valid JSON (a broken
completion: the schema is enforced, so a model that understood the task returns JSON) and a call
that gets no reply within REQUEST_TIMEOUT are retried fresh. A reply that fails a check is sent
back with the problems. A fresh retry never resends a rejected reply, but its turn message keeps
the problems of the last rejected attempt as a note, so a cut-off or a broken reply between two
attempts does not lose them. Before the checks, `state.normalize_message` fixes slips whose intent is
clear (they are listed in `TurnRecord.adjusted`) instead of spending a retry on them. On the last
attempt, a reply whose only problems are wording or soft problems (tai.run.lint) is accepted and the
problems are kept in `TurnRecord.warnings`: a wording slip should not fail a chair turn, and with
it the run. Retries run on a temporary copy of the pool:
only the accepted reply ever enters it, so the pool only grows and its prefix never changes.
After MAX_ATTEMPTS the turn is recorded as failed and TurnFailed is raised. Every turn, failed or
not, counts against the caps. The state is not saved here; the orchestrator saves it at the end.
"""

import json
import logging
import os

from pydantic import ValidationError

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import MAX_MAX_TOKENS, MAX_TOKENS_FLOOR_BY_EFFORT
from tai.inference import (
    ChatRequest,
    InferenceAuthError,
    InferenceError,
    InferenceProvider,
    JsonSchema,
    Message,
)
from tai.orchestrator.phases import CHAIR_ID, PhaseId
from tai.run.context import chat_messages, deliver, reply_text, turn_message
from tai.run.lint import is_soft
from tai.run.schema import (
    ANSWER_STEP,
    message_model,
    step_spec,
    strict_json_schema,
    with_issue_targets,
)
from tai.run.state import (
    Pool,
    PoolMessage,
    Question,
    RunState,
    TurnRecord,
    TurnRules,
    Usage,
    now,
)

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
TEMPERATURE = 0.3
REJECTED_KEEP_CHARS = 20_000
REASONING_KEEP_CHARS = 8_000  # the end of a cut-off attempt's reasoning, where a loop shows
LOWER_EFFORT = {"high": "medium", "medium": "low"}
CUT_OFF_NOTE = (
    "Your last attempt on this turn spent its whole output budget reasoning and gave no answer. "
    "Reason briefly, then answer: settle what the documents settle, add a figure you cannot work "
    "out in a few steps as `missing` (or a labelled `assumption`), and keep to the points that "
    "matter most."
)
REJECTED_NOTE = "Your earlier attempt on this turn was rejected. Avoid these problems:"
# Wall-clock limit per model call, in seconds (TAI_TURN_TIMEOUT overrides it). The longest healthy
# turn so far took 35 s; a call that has not answered after 3 minutes is stuck upstream.
REQUEST_TIMEOUT = 180.0


def request_timeout() -> float:
    raw = os.environ.get("TAI_TURN_TIMEOUT", "").strip()
    if not raw:
        return REQUEST_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"TAI_TURN_TIMEOUT must be seconds, got {raw!r}") from None
    if value <= 0:
        raise ValueError(f"TAI_TURN_TIMEOUT must be positive, got {raw!r}")
    return value


class TurnFailed(Exception):
    def __init__(self, record: TurnRecord) -> None:
        super().__init__(f"turn t{record.n:03d} ({record.agent} {record.phase}/{record.step}) failed: {record.errors}")
        self.record = record


async def run_turn(
    provider: InferenceProvider,
    pack: Pack,
    state: RunState,
    agent_id: str,
    phase: PhaseId,
    step: str,
    *,
    ask: bool = False,
    rules: TurnRules | None = None,
    extra: str | None = None,
    question: Question | None = None,
) -> TurnRecord:
    """Run one turn. Raises CapReached before calling the model if a cap would be exceeded,
    KeyError for an unknown agent or step, TurnFailed after MAX_ATTEMPTS.

    `ask` lets the agent ask the chair one question (`ask_chair`). `rules` are the checks this
    turn's reply must pass beyond its schema. `extra` is phase-runner text added to the task.
    `question` makes this an answer turn (step must be "answer")."""
    agent = pack.roster.get(agent_id)
    spec = step_spec(phase, step, agent_id)
    rules = rules or TurnRules()
    if step == ANSWER_STEP:
        if question is None:
            raise KeyError(f"an answer turn for {agent_id} needs the question it answers")
        rules.question = question
    state.check_caps(phase, agent_id, pack.phases)
    if not rules.files:
        rules.files = pack.files

    plan_fields = pack.phases.plan.fields_of(agent_id) if spec.payload_key == "section" else ()
    model_cls = message_model(spec, ask=ask, plan_fields=plan_fields)
    roster_ids = {a.id for a in pack.roster.agents}
    raw_schema = strict_json_schema(model_cls)
    if spec.role == "critic":
        raw_schema = with_issue_targets(raw_schema, sorted(roster_ids - {CHAIR_ID}))
    schema = JsonSchema(name=f"turn_{spec.step}", schema=raw_schema)
    record = TurnRecord(
        n=state.start_turn(), phase=phase, step=step, agent=agent_id, model=agent.model,
        status="failed", attempts=0, question_id=question.id if question else None, started=now(), finished=now(),
    )
    rules.phase, rules.turn = phase, record.n
    state.phase = phase
    state.count_turn(phase, agent_id)

    pool = state.pools.get(agent_id) or Pool(with_brief=state.brief is not None)
    text, delivery = turn_message(
        pack, state, agent, phase, spec, record.n, ask=spec.envelope == "full" and ask, extra=extra, question=question
    )
    base = chat_messages(pack, state, agent, pool) + [Message.user(text)]
    messages = base
    rejected: list[str] = []  # the problems of the last rejected attempt, kept across fresh retries

    def fresh(cut_off: bool = False) -> list[Message]:
        """The clean messages again (no rejected reply in them), with the notes the retry needs:
        that the last attempt ran out reasoning, and the problems of the last rejected attempt, which
        a fresh retry would otherwise lose (P01, 18.12: a cut-off between two rejections dropped the
        feedback, and the third attempt repeated the first's mistakes)."""
        notes = ([CUT_OFF_NOTE] if cut_off else []) + (
            [REJECTED_NOTE + "\n" + "\n".join(f"- {p}" for p in rejected)] if rejected else []
        )
        if not notes:
            return base
        return base[:-1] + [Message.user(text + "\n\n## Note\n" + "\n\n".join(notes))]

    chat = provider.chat_model(agent.model)
    # The floor applies here too, so rosters saved before a floor was raised still get it.
    budget = max(agent.max_tokens, MAX_TOKENS_FLOOR_BY_EFFORT[agent.reasoning_effort])
    effort, reasoning_cap = agent.reasoning_effort, None
    timeout = request_timeout()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        record.attempts = attempt
        req = ChatRequest(
            messages=messages,
            temperature=TEMPERATURE,
            max_tokens=budget,
            reasoning_effort=effort,
            reasoning_max_tokens=reasoning_cap,
            json_schema=schema,
            session_id=f"{state.run_id}:{agent_id}",
            prompt_cache=True,
            timeout=timeout,
        )
        try:
            resp = await chat.complete(req)
        except InferenceAuthError:
            raise
        except InferenceError as e:  # bad completion, or rate limit / outage still failing after retries
            record.errors.append(f"attempt {attempt}: no usable completion: {e}")
            log.warning("t%03d %s attempt %d: %s", record.n, agent_id, attempt, e)
            continue
        if resp.usage:
            u, r = record.usage, resp.usage
            cost = u.cost_usd
            if r.cost_usd is not None:
                cost = (cost or 0.0) + r.cost_usd
            record.usage = Usage(
                prompt_tokens=u.prompt_tokens + r.prompt_tokens,
                completion_tokens=u.completion_tokens + r.completion_tokens,
                cached_tokens=u.cached_tokens + r.cached_tokens,
                cache_write_tokens=u.cache_write_tokens + r.cache_write_tokens,
                cost_usd=cost,
            )
        record.answered_by = resp.model
        if resp.finish_reason == "length":
            how = f"reasoning capped at {reasoning_cap}" if reasoning_cap else f"effort {effort}"
            empty = not resp.content.strip()
            note = " with no answer text (all spent on reasoning)" if empty else ""
            record.errors.append(f"attempt {attempt}: cut off at max_tokens={budget} ({how}){note}")
            log.warning("t%03d %s attempt %d cut off at max_tokens=%d (%s)%s", record.n, agent_id, attempt, budget, how, note)
            budget = min(budget * 2, MAX_MAX_TOKENS)  # the agent's budget was too small for this turn
            if empty:
                if resp.reasoning:
                    record.cut_off_reasoning.append(resp.reasoning[-REASONING_KEEP_CHARS:])
                # More budget alone does not stop a model that reasons in circles: lower the effort,
                # or at low, cap the reasoning so half the budget is left for the answer.
                if effort in LOWER_EFFORT:
                    effort = LOWER_EFFORT[effort]
                else:
                    reasoning_cap = budget // 2
            messages = fresh(cut_off=empty)
            continue
        try:
            data = json.loads(resp.content)
        except json.JSONDecodeError as e:
            # A broken completion (often a stalled upstream that gave up mid-reply). Sending it back
            # with "fix this" only makes the prompt longer: ask again from the clean messages.
            record.errors.append(f"attempt {attempt}: broken reply, not valid JSON (finish_reason={resp.finish_reason}): {e}")
            record.rejected.append(resp.content[:REJECTED_KEEP_CHARS])
            log.warning("t%03d %s attempt %d: broken reply (finish_reason=%s): %s", record.n, agent_id, attempt, resp.finish_reason, e)
            messages = fresh()
            continue
        msg, adjusted, problems = _check(data, model_cls, state, agent_id, roster_ids, rules)
        if problems and attempt == MAX_ATTEMPTS and msg is not None and all(is_soft(p) for p in problems):
            record.warnings = problems
            log.warning("t%03d %s: accepted with wording problems: %s", record.n, agent_id, problems)
            problems = []
        if not problems:
            assert msg is not None
            record.adjusted = adjusted
            for note in adjusted:
                log.info("t%03d %s: adjusted: %s", record.n, agent_id, note)
            record.message = state.apply_turn(record, msg)
            record.status = "ok"
            pool.messages += [PoolMessage(role="user", content=text), PoolMessage(role="assistant", content=reply_text(record.message))]
            state.pools[agent_id] = pool
            deliver(state, agent_id, delivery)
            break
        record.errors.append(f"attempt {attempt}: " + "; ".join(problems))
        record.rejected.append(resp.content[:REJECTED_KEEP_CHARS])
        log.warning("t%03d %s attempt %d rejected: %s", record.n, agent_id, attempt, problems)
        rejected = problems
        # A temporary copy: the pool itself never sees a rejected reply.
        messages = base + [
            Message.assistant(resp.content),
            Message.user(
                "Your reply was rejected. Fix these problems and return the full reply again:\n"
                + "\n".join(f"- {p}" for p in problems)
            ),
        ]

    record.finished = now()
    state.add_turn(record)
    if record.status != "ok":
        raise TurnFailed(record)
    return record


def _check(
    data: object, model_cls, state: RunState, agent_id: str, roster_ids: set[str], rules: TurnRules
) -> tuple[dict | None, list[str], list[str]]:
    """(the normalized reply, what normalizing changed, problems). Problems empty = accept."""
    try:
        msg = model_cls.model_validate(data).model_dump(mode="json")
    except ValidationError as e:
        return None, [], [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
    adjusted = state.normalize_message(msg, agent_id, roster_ids, rules)
    return msg, adjusted, state.check_message(msg, agent_id, roster_ids, rules)
