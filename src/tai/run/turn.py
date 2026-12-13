"""The turn runner: one agent speaks once and returns a structured message.

    check caps -> build the user message -> call the agent's model with the step's JSON schema
    -> parse, validate (schema, then against the run state) -> apply to the state -> save

A reply that is cut off (`finish_reason == "length"`) is retried fresh with double the token
budget (up to the roster ceiling); an empty one is retried fresh. A reply that
is not valid JSON or fails a check is sent back with the problems, as the agent creator does.
After MAX_ATTEMPTS the turn is recorded as failed and TurnFailed is raised. Every turn, failed
or not, counts against the caps.
"""

import json
import logging
from pathlib import Path

from pydantic import ValidationError

from tai.bootstrap.pack import Pack
from tai.bootstrap.roster import MAX_MAX_TOKENS
from tai.inference import ChatRequest, InferenceAuthError, InferenceError, InferenceProvider, JsonSchema, Message
from tai.orchestrator.phases import PhaseId
from tai.run.context import build_user_message
from tai.run.schema import ANSWER_STEP, message_model, step_spec, strict_json_schema
from tai.run.state import RunState, TurnRecord, Usage, now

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
    run_dir: Path,
    agent_id: str,
    phase: PhaseId,
    step: str,
    *,
    request_id: str | None = None,
    extra: str | None = None,
) -> TurnRecord:
    """Run one turn and save the state. Raises CapReached before calling the model if a cap
    would be exceeded, KeyError for an unknown agent or step, TurnFailed after MAX_ATTEMPTS.

    `request_id` makes this an answer to a queued request (step must be "answer").
    `extra` is phase-runner text added to the task (e.g. the computed verdict)."""
    agent = pack.roster.get(agent_id)
    spec = step_spec(phase, step, agent_id)
    request = None
    if step == ANSWER_STEP:
        request = state.request(request_id or "")
        if request is None or request.status != "queued" or request.to_agent != agent_id:
            raise KeyError(f"no queued request {request_id!r} for {agent_id}")
    state.check_caps(phase, agent_id, pack.phases)

    model_cls = message_model(spec)
    schema = JsonSchema(name=f"turn_{spec.step}", schema=strict_json_schema(model_cls))
    messages = [
        Message.system(agent.system_prompt),
        Message.user(build_user_message(pack, state, agent, phase, spec, request=request, extra=extra)),
    ]
    roster_ids = {a.id for a in pack.roster.agents}
    record = TurnRecord(
        n=state.start_turn(), phase=phase, step=step, agent=agent_id, model=agent.model,
        status="failed", attempts=0, request_id=request_id, started=now(), finished=now(),
    )
    state.phase = phase
    state.count_turn(phase, agent_id)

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
            cost = record.usage.cost_usd
            if resp.usage.cost_usd is not None:
                cost = (cost or 0.0) + resp.usage.cost_usd
            record.usage = Usage(
                prompt_tokens=record.usage.prompt_tokens + resp.usage.prompt_tokens,
                completion_tokens=record.usage.completion_tokens + resp.usage.completion_tokens,
                cost_usd=cost,
            )
        record.answered_by = resp.model
        if resp.finish_reason == "length":
            record.errors.append(f"attempt {attempt}: cut off at max_tokens={budget}")
            log.warning("t%03d %s attempt %d cut off at max_tokens=%d", record.n, agent_id, attempt, budget)
            budget = min(budget * 2, MAX_MAX_TOKENS)  # the agent's budget was too small for this turn
            continue
        problems = _check(resp.content, model_cls, state, agent_id, roster_ids, request_id)
        if not problems:
            msg = model_cls.model_validate_json(resp.content).model_dump(mode="json")
            record.message = state.apply_turn(record, msg, pack.phases, request)
            record.status = "ok"
            break
        record.errors.append(f"attempt {attempt}: " + "; ".join(problems))
        record.rejected.append(resp.content[:REJECTED_KEEP_CHARS])
        log.warning("t%03d %s attempt %d rejected: %s", record.n, agent_id, attempt, problems)
        messages = messages[:2] + [
            Message.assistant(resp.content),
            Message.user(
                "Your reply was rejected. Fix these problems and return the full reply again:\n"
                + "\n".join(f"- {p}" for p in problems)
            ),
        ]

    record.finished = now()
    state.turns.append(record)
    state.save(run_dir)
    if record.status != "ok":
        raise TurnFailed(record)
    return record


def _check(content: str, model_cls, state: RunState, agent_id: str, roster_ids: set[str], request_id: str | None) -> list[str]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        return [f"the reply is not valid JSON: {e}"]
    try:
        msg = model_cls.model_validate(data).model_dump(mode="json")
    except ValidationError as e:
        return [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
    return state.check_message(msg, agent_id, roster_ids, request_id)
