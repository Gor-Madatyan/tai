"""What an agent sees: its message pool and the message for its next turn.

Every agent has one pool for the whole run, which only grows:

    system     the agent's system prompt (roster)
    user       first message: all documents (the environment and the prompt's attachments), the
               rules, its primary files, (chair and critic: the team), the prompt, the brief
    user       turn input     \\  one pair per accepted turn
    assistant  applied reply  /

The prefix never changes, so the provider's prompt cache stays valid. The turn input is built
from the agent's inbox (see tai.run.state): the chair's notes with the issues and numbers they
cite inserted word for word by code, answers to its questions, and for the chair and the critic
the other agents' turns. Experts know only the chair: code removes other agents' ids from every
text it inserts for an expert.

The agents never see where the prompt came from (`RunState.idea_source`, e.g. a test file's name)
nor the manager's notes on the team, which only shape the team.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from tai.bootstrap.pack import ATTACHMENTS_DIR, Pack
from tai.bootstrap.roster import AgentSpec
from tai.inference import Message, Role
from tai.orchestrator.phases import CHAIR_ID, PHASE_BY_ID, PhaseId
from tai.run.schema import StepSpec, agent_role
from tai.run.state import Issue, LedgerNumber, Pool, Question, RunState, TurnRecord

RULES = """\
- Reply with one JSON object that matches the response schema. No text outside it.
- Write in English, even when the input or the documents are in Russian.
- Use only the prompt, the documents and what you are told in this conversation. Never \
invent a fact or a supplier: a `fact` comes only from a document or the prompt. Where a figure \
is needed and the data lacks it, you may estimate it as an `assumption`: say in `explanation` why \
this value, and in `source` the numbers or files it rests on (e.g. a price set against cited \
competitor prices), or, when the data has nothing to build on, "general industry knowledge, not \
in the data" (and in `explanation` the reference used). An assumption is never presented as a \
fact, never stands in for a test result, and never settles an issue: a gap only data can close \
stays a data gap. Where there is no defensible basis, add the number with kind `missing` and say \
in `explanation` which test, quote or data would give it.
- Every number you state goes into `numbers` with a short local id (n1, n2, ...; code turns it \
into a ledger id), value, unit, kind, source and explanation. A `fact` names the document's file and \
the row, id or section it is read from, or `prompt` for a figure the prompt gives; code checks \
that the file exists. A figure no file \
states is an `inference` (explanation: how it is worked out), an `assumption` (explanation: why \
this value) or `missing`. Claims and payload fields refer to numbers by id in `number_ids`; to \
reuse a number that already has a ledger id (e.g. t003.n1), cite that id instead of adding it again: \
your messages list the numbers recorded so far. A number you add that the ledger holds already (the \
same document row, the same manager's figure, or the same value worked out from the same numbers) is \
kept under its first id. To correct a ledger number (an arithmetic slip, a misread value), add the \
right one with `replaces` set to the old id.
- A number is a quantity that is measured, stated or estimated: a content, a limit, a price, a \
capacity. A name, a category, or whether something exists or is listed is said in words, not \
counted into a number: write "the idea targets the EU" and "no EU regulation is listed", not \
"1 market" or "0 standards". Never count markets, files, rows or listed items to have a figure to cite.
- What the manager states in the prompt or an attached file about the company itself (a budget, a \
date, a process or market it will not add) is given: judge the idea against it, and never mark an \
issue that rests on it a data gap because the documents do not confirm it. When the documents list \
the company's equipment or lines, a machine, line or process step none of them lists is one the \
company does not have, unless the prompt says otherwise: that is a finding (something to add), not \
missing data.
- The documents may call themselves "this pack"; in your texts say "the documents" or "the data".
- Raise a problem as an issue; change an issue's status only with evidence. Cite issues in \
`issue_ids` and numbers in `number_ids` (I2, t003.n1). Texts that reach the outputs (reasons, \
changes, positions, plan fields) never write an id: their field descriptions say so.
- Stay in your own area, as your system prompt defines it.
- Be brief and decisive. Settle what the documents settle and say plainly what they leave open. \
Do not try one way after another to build a figure the data lacks: add it as `missing` (or a \
labelled `assumption` with its basis) and move on. Raise the points that matter most, not every \
point you can find.
- Never suggest contacting any company or supplier named in the data."""

HOW_EXPERT = """\
You work with the chair, who runs the process. Each turn you get one message with your task, \
what the chair passed on to you and the answer to any question you asked. You may ask the chair \
one question in `ask_chair` when the step allows it; the chair gets you an answer. You answer \
only to the chair.
Issue statuses you may set: `answered` when your work addresses the issue, `data_gap` when only \
missing data could settle it, `infeasible` on a blocking issue whose cited facts (in \
`number_ids`) show that no change, test or redesign can fix it, and `resolved` only on an issue \
you opened; whether an answer holds on any other issue is decided in review. Missing data is \
never infeasible. Leave a status alone when nothing changed.
An issue is `about: idea` when it concerns the product idea, `about: record` when it concerns how \
something was written down (a miscited or duplicated number, a wrong kind)."""

HOW_CRITIC = """\
You review the other agents' work. Each turn you get every turn the other agents took since your \
last one, and what the chair passed on to you. Name the agent each problem comes from \
(`against_agent`: an expert or yourself, never the chair). You may ask the chair one question in \
`ask_chair` when the step allows it.
Issue statuses you may set: `resolved` when an answer holds, `data_gap` when only missing data \
could settle the issue, `infeasible` on a blocking issue whose cited facts show no change can fix \
it, and `open` to reopen an `answered`, `data_gap` or `infeasible` issue that does not hold. Never \
`answered`: that is the experts' status. Leave a status alone when nothing changed.
A problem with the idea is `about: idea`; a problem with the record (a miscited, duplicated or \
mislabelled number, an unclear wording) is `about: record`, never blocking. Code sets the verdict \
from the statuses: an `infeasible` blocking issue makes it not_valid, any other standing blocking \
issue makes it valid_with_changes."""

HOW_CHAIR = """\
You run the process; code enforces it. You open each phase with a note for each member, and \
after each turn you moderate: you pass each agent what it needs to know (experts know only you, \
so never name another agent to an expert), assign new issues, route questions, and choose who \
speaks next. At the end of the debate code sets the verdict label from the issue list and you \
write the reasons, the changes and the positions; at the end of the plan you write its summary. \
You add no facts of your own: cite issue ids and ledger number ids, and code inserts them word for \
word. The texts that reach the outputs are short plain findings: no hedging, no verdict words, \
no ids or agent names in the text."""

# What a phase is, as an expert is told it (the full purpose texts name the other agents).
EXPERT_PHASE_TEXT = {
    PhaseId.SCREEN: "a quick check of hard constraints before the full assessment",
    PhaseId.DEBATE: "the assessment of the idea, over a few passes",
    PhaseId.VERDICT: "the last question before the chair decides the verdict",
    PhaseId.PLAN: "writing the build plan, one section per area",
}


def documents(pack: Pack) -> list[str]:
    """Every document an agent gets: all of the run's files."""
    return sorted(pack.files)


def first_message(pack: Pack, state: RunState, agent: AgentSpec, with_brief: bool) -> str:
    role = agent_role(agent.id)
    parts = [
        "# Documents",
        "All documents for this run. Your primary files are named further down; the rest is background. "
        f"Files under `{ATTACHMENTS_DIR}` came with the prompt.",
    ]
    parts += [f'<file path="{p}">\n{pack.files[p].strip()}\n</file>' for p in documents(pack)]
    parts += ["", "# Rules", RULES, "", "# How this works", {"expert": HOW_EXPERT, "critic": HOW_CRITIC, "chair": HOW_CHAIR}[role]]
    parts += ["", "# Your primary files"]
    parts += [f"- {p}" for p in agent.sources] or ["(none: you work across all documents)"]
    if role != "expert":
        parts += ["", "# The team"]
        parts += [f"- `{a.id}` ({a.name}): {a.role}" for a in pack.roster.agents]
    parts += ["", "# The prompt", "What the team is asked to judge.", "<prompt>", state.idea.strip(), "</prompt>"]
    if with_brief and state.brief is not None:
        parts += ["", "# Brief (from intake)", _json(state.brief)]
        # The brief cites its figures by id; an expert who never saw the intake turn needs their
        # values, or it records them again (bench 1512c: the budget, the bag size and the volume).
        if given := _numbers(state, state.brief.get("number_ids") or []):
            parts += ["Its numbers:"] + [number_line(x, agent.id) for x in given]
    return "\n".join(parts)


def chat_messages(pack: Pack, state: RunState, agent: AgentSpec, pool: Pool) -> list[Message]:
    """The agent's whole pool as chat messages (without the next turn's input)."""
    return [
        Message.system(agent.system_prompt),
        Message.user(first_message(pack, state, agent, pool.with_brief)),
        *(Message(Role(m.role), m.content) for m in pool.messages),
    ]


# --- the per-turn message ----------------------------------------------------------------------


def turn_message(
    pack: Pack,
    state: RunState,
    agent: AgentSpec,
    phase: PhaseId,
    spec: StepSpec,
    n: int,
    *,
    ask: bool,
    extra: str | None = None,
    question: Question | None = None,
) -> tuple[str, "Delivery"]:
    """The user message for turn `n`, and what it delivers (inbox items are removed from the inbox,
    and the numbers and issues shown marked seen, only when the turn succeeds)."""
    viewer = agent.id
    expert = agent_role(viewer) == "expert"
    ids = {a.id for a in pack.roster.agents}
    s = (lambda text: scrub(text, viewer, ids)) if expert else (lambda text: text)
    inbox = list(state.inboxes.get(viewer, []))

    phase_text = EXPERT_PHASE_TEXT.get(phase, "") if expert else PHASE_BY_ID[phase].purpose
    parts = [f"# Turn t{n:03d}: phase `{phase}`, step `{spec.step}`. You are `{viewer}`.", f"Phase: {phase_text}", "", "## Task", spec.task]
    if ask:
        parts.append("You may ask the chair one question in `ask_chair` (null if you have none).")
    if extra:
        parts += ["", extra]
    if question is not None:
        asker = "" if expert else f" from `{question.from_agent}`"
        parts += ["", f"## Question {question.id}{asker}, forwarded by the chair", f"> {s(question.question)}"]

    notes = [i for i in inbox if i.kind == "note"]
    if notes:
        parts += ["", "## From the chair"]
        for item in notes:
            parts += ["", s(item.text)]
            if item.issue_ids:
                parts += ["Issues cited:"] + [issue_line(i, viewer, s) for i in _issues(state, item.issue_ids)]
            if item.number_ids:
                parts += ["Numbers cited:"] + [number_line(x, viewer, s) for x in _numbers(state, item.number_ids)]
    for item in (i for i in inbox if i.kind == "answer"):
        parts += ["", f"## Answer to your question {item.question_id} (from the chair)", s(item.text)]
    infos = [i for i in inbox if i.kind == "info"]
    if infos:
        parts += ["", "## Notices"] + [f"- {s(i.text)}" for i in infos]
    delivery = Delivery(inbox=len(inbox), ledger=len(state.numbers))
    if expert:
        changed = issue_changes(state, viewer)
        if changed:
            parts += ["", "## Issue changes since your last turn"] + [issue_line(i, viewer, s) for i in changed]
        # Experts never see each other's turns. Without the numbers and issues the others recorded,
        # each recorded its own copy (bench 1512d: PL-0001's capacity, power and footprint twice, and
        # a heavy-metals issue raised in two areas).
        others = other_issues(state, viewer)
        delivery.issues = [i.id for i in others]
        if others:
            parts += ["", "## Issues raised in other areas since your last turn",
                      "Do not raise these again; raise only what your own area adds."]
            parts += [f"- {i.id} [{i.severity}, {i.status}] {s(i.title)}" for i in others]
        noted = {x for item in notes for x in item.number_ids}  # listed under the chair's notes already
        recorded = [x for x in new_numbers(state, viewer) if x.id not in noted]
        if recorded:
            parts += ["", "## Numbers recorded since your last turn",
                      "Cite these ids instead of recording the same figures again."]
            parts += [number_line(x, viewer, s) for x in recorded]
    turns = [state.turn(i.turn) for i in inbox if i.kind == "turn" and i.turn is not None]
    turns = [t for t in turns if t is not None and t.message is not None]
    if turns:
        parts += ["", "## Turns since your last turn"] + [render_turn(t, viewer) for t in turns]
    return "\n".join(parts), delivery


@dataclass
class Delivery:
    """What one turn message delivered: inbox items, the ledger up to this many numbers, and the
    ids of other areas' issues it listed."""

    inbox: int
    ledger: int
    issues: list[str] = field(default_factory=list)


def deliver(state: RunState, agent_id: str, delivered: Delivery) -> None:
    """After a successful turn: drop the delivered inbox items and remember the issue statuses and
    the numbers seen."""
    inbox = state.inboxes.get(agent_id, [])
    del inbox[:delivered.inbox]
    if agent_role(agent_id) == "expert":
        seen = state.issue_seen.setdefault(agent_id, {})
        for i in _relevant_issues(state, agent_id):
            seen[i.id] = i.status
        shown = state.issues_shown.setdefault(agent_id, [])
        shown += [x for x in delivered.issues if x not in shown]
        state.numbers_seen[agent_id] = max(state.numbers_seen.get(agent_id, 0), delivered.ledger)


def new_numbers(state: RunState, agent_id: str) -> list[LedgerNumber]:
    """Numbers other agents recorded since this expert's last turn, the brief's excepted (its first
    message lists them); a corrected number is shown as its correction, once."""
    given = set((state.brief or {}).get("number_ids") or [])
    out = {}
    for x in list(state.numbers.values())[state.numbers_seen.get(agent_id, 0):]:
        current = state.numbers[state.current(x.id)]
        if current.by_agent != agent_id and current.id not in given:
            out.setdefault(current.id, current)
    return list(out.values())


def other_issues(state: RunState, agent_id: str) -> list[Issue]:
    """Idea issues of other areas this expert has not been shown: their titles, so that it does not
    raise them again."""
    shown = set(state.issues_shown.get(agent_id, []))
    mine = {i.id for i in _relevant_issues(state, agent_id)}
    return [i for i in state.issues
            if i.id not in shown and i.id not in mine and i.about == "idea" and not i.merged_into]


def issue_changes(state: RunState, agent_id: str) -> list[Issue]:
    """Issues about this expert's work or opened by it that are new or changed status since its last turn."""
    seen = state.issue_seen.get(agent_id, {})
    return [i for i in _relevant_issues(state, agent_id) if seen.get(i.id) != i.status]


def _relevant_issues(state: RunState, agent_id: str) -> list[Issue]:
    return [i for i in state.issues if agent_id in (i.against_agent, i.opened_by)]


# --- rendering ---------------------------------------------------------------------------------


def scrub(text: str, viewer: str, ids: set[str]) -> str:
    """Replace other agents' ids in a text an expert will see (experts know only the chair)."""
    for a in sorted(ids - {viewer, CHAIR_ID}, key=len, reverse=True):
        text = re.sub(rf"`?\b{re.escape(a)}\b`?", "another area", text)
    return text


def issue_line(i: Issue, viewer: str, s=lambda x: x) -> str:
    if agent_role(viewer) == "expert":
        tags = [i.severity, i.status]
        if i.against_agent == viewer:
            tags.append("about your work")
        if i.opened_by == viewer:
            tags.append("raised by you")
        line = f"- {i.id} [{', '.join(tags)}] {s(i.title)}: {s(i.detail)}"
    else:
        against = f" against `{i.against_agent}`" if i.against_agent else ""
        about = ", about the record" if i.about == "record" else ""
        line = f"- {i.id} [{i.severity}, {i.status}{about}] opened by `{i.opened_by}`{against}: {i.title}: {i.detail}"
    if i.status != "open" and i.history:
        line += f" (last: {i.history[-1].action}: {s(i.history[-1].note)})"
    return line


def number_line(x: LedgerNumber, viewer: str, s=lambda v: v) -> str:
    value = "missing" if x.value is None else f"{x.value:.10g} {x.unit}"
    by = "" if agent_role(viewer) == "expert" else f"; by `{x.by_agent}`"
    why = f"; {s(x.explanation)}" if x.explanation else ""
    fix = f"; corrects {x.replaces}" if x.replaces else ""
    return f"- {x.id}: {s(x.label)} = {value} ({x.kind}; {s(x.source)}{why}{fix}{by})"


def render_turn(t: TurnRecord, viewer: str) -> str:
    """Compact view of an applied turn, for the chair and the critic."""
    msg = t.message or {}
    lines = [f"### t{t.n:03d} `{t.agent}` ({t.phase}/{t.step})", msg.get("summary", "")]
    for c in msg.get("claims", []):
        refs = f" [{', '.join(c['number_ids'])}]" if c["number_ids"] else ""
        lines.append(f"- {c['text']}{refs}")
    if msg.get("numbers"):
        lines.append("Numbers:")
        for n in msg["numbers"]:
            value = "missing" if n["value"] is None else f"{n['value']:.10g} {n['unit']}"
            why = f"; {n['explanation']}" if n.get("explanation") else ""
            fix = f"; corrects {n['replaces']}" if n.get("replaces") else ""
            kept = " (in the ledger already: kept under this id)" if n.get("kept_as") else ""
            lines.append(f"- {n['id']}: {n['label']} = {value} ({n['kind']}; {n['source']}{why}{fix}){kept}")
    if msg.get("issues_opened"):
        lines.append("Issues opened:")
        for i in msg["issues_opened"]:
            against = f" against `{i['against_agent']}`" if i.get("against_agent") else ""
            lines.append(f"- {i['id']} [{i['severity']}, about the {i.get('about', 'idea')}]{against}: {i['title']}: {i['detail']}")
    if msg.get("issue_updates"):
        lines.append("Issue updates:")
        lines += [f"- {u['issue_id']} -> {u['status']}: {u['note']}" for u in msg["issue_updates"]]
    if msg.get("ask_chair"):
        lines.append(f"Asked the chair: {msg['ask_chair']}")
    if (mod := msg.get("moderation")) is not None:
        lines += [_note_line(n) for n in mod["notes"] if n["agent"] != viewer]
        lines += [f"- assigned {a['issue_id']} to `{a['against_agent']}`" for a in mod["assignments"]]
        lines += [f"- marked {u['issue_id']} as a data gap: {u['note']}" for u in mod["issue_updates"]]
        if mod["route"]:
            lines.append(f"- routed the pending question to `{mod['route']['to']}`")
        nxt = mod["next"]
        lines.append(f"- next: {nxt['action']}" + (f" `{nxt['agent']}`" if nxt["agent"] else ""))
    elif (opening := msg.get("phase_opening")) is not None:
        lines += [_note_line(n) for n in opening["openings"] if n["agent"] != viewer]
    skip = {"summary", "claims", "numbers", "issues_opened", "issue_updates", "ask_chair", "moderation", "phase_opening"}
    for key, value in msg.items():
        if key not in skip:
            lines.append(f"{key}: {_json(value)}")
    return "\n".join(lines)


def _note_line(n: dict[str, Any]) -> str:
    refs = [*n["issue_ids"], *n["number_ids"]]
    return f"- to `{n['agent']}`: {n['text']}" + (f" [{', '.join(refs)}]" if refs else "")


def _issues(state: RunState, ids: list[str]) -> list[Issue]:
    return [i for i in (state.issue(x) for x in dict.fromkeys(ids)) if i is not None]


def _numbers(state: RunState, ids: list[str]) -> list[LedgerNumber]:
    return [n for n in (state.numbers.get(x) for x in dict.fromkeys(ids)) if n is not None]


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def reply_text(msg: dict[str, Any]) -> str:
    """The applied reply as it is stored in the pool."""
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":"))

