"""The turn runner: one agent speaks once and returns a structured message.

    check caps -> pool + this turn's input -> call the agent's model with the step's JSON schema
    -> parse, validate (schema, then against the run state and the turn's rules)
    -> apply to the state -> append (turn input, applied reply) to the agent's pool

A reply that is cut off (`finish_reason == "length"`) is retried fresh with double the token
budget (up to the roster ceiling); an empty one is retried fresh. A reply that is not valid JSON
or fails a check is sent back with the problems. Retries run on a temporary copy of the pool:
only the accepted reply ever enters it, so the pool only grows and its prefix never changes.
After MAX_ATTEMPTS the turn is recorded as failed and TurnFailed is raised. Every turn, failed or
not, counts against the caps. The state is not saved here; the orchestrator saves it at the end.
"""

import json
import logging

from pydantic import ValidationError

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import MAX_MAX_TOKENS
from tai.inference import ChatRequest, InferenceAuthError, InferenceError, InferenceProvider, JsonSchema, Message
from tai.orchestrator.phases import PhaseId
from tai.run.context import chat_messages, deliver, reply_text, turn_message
from tai.run.schema import ANSWER_STEP, message_model, step_spec, strict_json_schema
from tai.run.state import Pool, PoolMessage, Question, RunState, TurnRecord, TurnRules, Usage, now

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
TEMPERATURE = 0.3
REJECTED_KEEP_CHARS = 20_000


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

    model_cls = message_model(spec, ask=ask)
    schema = JsonSchema(name=f"turn_{spec.step}", schema=strict_json_schema(model_cls))
    roster_ids = {a.id for a in pack.roster.agents}
    record = TurnRecord(
        n=state.start_turn(), phase=phase, step=step, agent=agent_id, model=agent.model,
        status="failed", attempts=0, question_id=question.id if question else None, started=now(), finished=now(),
    )
    state.phase = phase
    state.count_turn(phase, agent_id)

    pool = state.pools.get(agent_id) or Pool(with_brief=state.brief is not None)
    text, delivered = turn_message(
        pack, state, agent, phase, spec, record.n, ask=spec.envelope == "full" and ask, extra=extra, question=question
    )
    base = chat_messages(pack, state, agent, pool) + [Message.user(text)]
    messages = base

    chat = provider.chat_model(agent.model)
    budget = agent.max_tokens
    for attempt in range(1, MAX_ATTEMPTS + 1):
        record.attempts = attempt
        req = ChatRequest(
            messages=messages,
            temperature=TEMPERATURE,
            max_tokens=budget,
            reasoning_effort=agent.reasoning_effort,
            json_schema=schema,
            session_id=f"{state.run_id}:{agent_id}",
            prompt_cache=True,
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
            record.errors.append(f"attempt {attempt}: cut off at max_tokens={budget}")
            log.warning("t%03d %s attempt %d cut off at max_tokens=%d", record.n, agent_id, attempt, budget)
            budget = min(budget * 2, MAX_MAX_TOKENS)  # the agent's budget was too small for this turn
            messages = base
            continue
        problems = _check(resp.content, model_cls, state, agent_id, roster_ids, rules)
        if not problems:
            msg = model_cls.model_validate_json(resp.content).model_dump(mode="json")
            record.message = state.apply_turn(record, msg)
            record.status = "ok"
            pool.messages += [PoolMessage(role="user", content=text), PoolMessage(role="assistant", content=reply_text(record.message))]
            state.pools[agent_id] = pool
            deliver(state, agent_id, delivered)
            break
        record.errors.append(f"attempt {attempt}: " + "; ".join(problems))
        record.rejected.append(resp.content[:REJECTED_KEEP_CHARS])
        log.warning("t%03d %s attempt %d rejected: %s", record.n, agent_id, attempt, problems)
        # A temporary copy: the pool itself never sees a rejected reply.
        messages = base + [
            Message.assistant(resp.content),
            Message.user(
                "Your reply was rejected. Fix these problems and return the full reply again:\n"
                + "\n".join(f"- {p}" for p in problems)
            ),
        ]

    record.finished = now()
    state.turns.append(record)
    if record.status != "ok":
        raise TurnFailed(record)
    return record


def _check(content: str, model_cls, state: RunState, agent_id: str, roster_ids: set[str], rules: TurnRules) -> list[str]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        return [f"the reply is not valid JSON: {e}"]
    try:
        msg = model_cls.model_validate(data).model_dump(mode="json")
    except ValidationError as e:
        return [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
    return state.check_message(msg, agent_id, roster_ids, rules)
