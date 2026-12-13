"""The run's outputs, in the format the brief asks for, all built by code from the run state.

    verdict.json      input_id, verdict (set by code from the issue list), reasons, blocking_issues,
                      changes_needed, agents, rounds, plus positions, minor issues, missing data
    plan.json         process_steps, equipment, capacity_target, packaging, finance (and
                      quality_checks), assembled from the planners' fields; none for not_valid
    agent_log.jsonl   one line per message: time, agent, to, message, cites
    brief.md          one page for a manager, rendered from verdict.json and plan.json

The agents write only short texts (findings, actions, statements, plan fields) that pass the
wording checks (tai.run.lint); code sets the label, picks and orders everything, and writes the
frames around those texts, so the same record always gives the same files.

Numbers: every `number_ids` list becomes `numbers` and every `number_id` becomes `number`, the
full objects {id, label, value, unit, kind, source} plus, by kind, `how` (inference), `why`
(assumption) or `what_would_resolve_it` (missing). Before a JSON file is written,
`check_no_bare_numbers` refuses any JSON number outside such an object (the hard rule in CLAUDE.md).
"""

import json
import re
from pathlib import Path
from typing import Any, get_args

from tai.bootstrap.roster import Roster
from tai.orchestrator.phases import CHAIR_ID, GENERAL_KNOWLEDGE, PLAN_FIELDS, PhaseId
from tai.run.schema import ChangeType
from tai.run.state import (
    STANDING,
    Issue,
    LedgerNumber,
    RunState,
    TurnRecord,
    collect_ids,
)

VERDICT_FILE = "verdict.json"
PLAN_FILE = "plan.json"
LOG_FILE = "agent_log.jsonl"
BRIEF_FILE = "brief.md"
REQUIRED_NUMBER_KEYS = frozenset({"value", "unit", "kind", "source"})
NUMBER_KEYS = REQUIRED_NUMBER_KEYS | {"id", "label", "how", "why", "what_would_resolve_it"}
KIND_KEY = {"inference": "how", "assumption": "why", "missing": "what_would_resolve_it"}
CHANGE_ORDER: tuple[str, ...] = get_args(ChangeType)
CHANGE_TITLES = {
    "lab_test": "Lab tests", "pilot_trial": "Trials", "supplier_quote": "Supplier quotes", "market_data": "Market data",
    "regulatory_step": "Regulatory steps", "label_change": "Label changes", "redesign": "Product or process changes",
    "internal_decision": "Decisions the company must make",
}
LABEL_TEXT = {"valid": "Valid", "valid_with_changes": "Valid with changes", "not_valid": "Not valid"}
EFFECT_TEXT = {
    "rules_out": "Rules it out", "must_be_settled": "Must be settled first",
    "should_be_improved": "Should be improved", "supports": "Supports the idea", "also_unknown": "Also unknown",
}
STATUS_TEXT = {"open": "open", "answered": "answered, not yet accepted", "data_gap": "data missing", "infeasible": "cannot be fixed"}
_INTERNAL_IDS = re.compile(r"\s*\(?\b(?:[tT]\d{3}\.n\d+|[IQ]\d{1,3})\b\)?")


class BareNumberError(ValueError):
    """An output holds a number that is not a labelled number object."""


# --- input id --------------------------------------------------------------------------------


def derive_input_id(idea_source: str) -> str:
    """The brief's input id: `P01` for a profile file, `IDEA-B` for sample B, else `IDEA-<name>`
    from a file name, or `IDEA` for typed text. Scripts and the API may pass their own."""
    if m := re.search(r"(?:^|/)(P\d{2})(?=[_.\-]|$)", idea_source, re.IGNORECASE):
        return m.group(1).upper()
    if m := re.fullmatch(r"sample:([A-Za-z])", idea_source):
        return f"IDEA-{m.group(1).upper()}"
    if idea_source in ("", "text", "api"):
        return "IDEA"
    stem = re.sub(r"\.[a-z0-9]+$", "", idea_source.rsplit("/", 1)[-1], flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Z0-9]+", "-", stem.upper()).strip("-")[:30]
    return f"IDEA-{slug}" if slug else "IDEA"


# --- numbers ---------------------------------------------------------------------------------


def number_object(n: LedgerNumber) -> dict[str, Any]:
    out: dict[str, Any] = {"id": n.id, "label": n.label, "value": n.value, "unit": n.unit, "kind": n.kind, "source": n.source}
    if key := KIND_KEY.get(n.kind):
        out[key] = n.explanation
    return out


def run_number(label: str, value: float, unit: str, source: str) -> dict[str, Any]:
    """A number about the run itself (rounds, turns), counted by code."""
    return {"label": label, "value": value, "unit": unit, "kind": "fact", "source": source}


def not_delivered(field: str, owner: str | None) -> dict[str, Any]:
    who = f"`{owner}` did not deliver it" if owner else "no agent owns it (pack.yaml phases.plan.owners)"
    return {"label": field, "value": None, "unit": "", "kind": "missing", "source": "none",
            "what_would_resolve_it": f"the plan field `{field}` is empty: {who}"}


def expand_numbers(node: Any, state: RunState) -> Any:
    """Replace every `number_ids` list with `numbers` and every `number_id` with `number`."""
    if isinstance(node, list):
        return [expand_numbers(x, state) for x in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k == "number_ids":
            out["numbers"] = [_ledger_entry(i, state) for i in v]
        elif k == "number_id" and isinstance(v, str):
            out["number"] = _ledger_entry(v, state)
        else:
            out[k] = expand_numbers(v, state)
    return out


def _ledger_entry(number_id: str, state: RunState) -> dict[str, Any]:
    n = state.numbers.get(number_id)
    if n is None:
        raise BareNumberError(f"number id {number_id!r} is not in the ledger")
    return number_object(n)


def _is_number_object(node: dict[str, Any]) -> bool:
    return REQUIRED_NUMBER_KEYS <= set(node) <= NUMBER_KEYS


def check_no_bare_numbers(node: Any, path: str = "$") -> None:
    """Raise BareNumberError for any int or float outside a number object (where only `value`
    may be numeric)."""
    if isinstance(node, bool) or node is None or isinstance(node, str):
        return
    if isinstance(node, int | float):
        raise BareNumberError(f"bare number {node!r} at {path}")
    if isinstance(node, list):
        for i, x in enumerate(node):
            check_no_bare_numbers(x, f"{path}[{i}]")
        return
    if isinstance(node, dict):
        is_number = _is_number_object(node)
        for k, v in node.items():
            if is_number and k == "value" and (v is None or isinstance(v, int | float)) and not isinstance(v, bool):
                continue
            check_no_bare_numbers(v, f"{path}.{k}")
        return
    raise BareNumberError(f"unexpected {type(node).__name__} at {path}")


def _write_json(doc: dict[str, Any], state: RunState, run_dir: Path, name: str, *, flatten: bool = False) -> Path:
    doc = expand_numbers(doc, state)
    if flatten:
        doc = _flatten_refs(doc)
    check_no_bare_numbers(doc)
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / name
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


# --- verdict.json ----------------------------------------------------------------------------


def _issue_key(issue_id: str) -> int:
    return int(issue_id[1:]) if issue_id[1:].isdigit() else 0


def _issue_out(i: Issue) -> dict[str, Any]:
    return {"id": i.id, "title": i.title, "detail": i.detail, "severity": i.severity, "status": i.status, "area": i.against_agent}


def _effect(state: RunState, issue_ids: list[str], number_ids: list[str]) -> str:
    if state.verdict_method == "screen_fail":
        # The idea is ruled out by the failed checks the critic confirmed. A reason rules it out
        # only if it cites a fact or inference that one of those checks rests on; anything else
        # (missing data, or a fact unrelated to the fail, such as a count of absent standards)
        # only adds what is not known.
        evidence = {
            x for f in state.screen_fails for c in f["checks"] for x in c["number_ids"]
            if x in state.numbers and state.numbers[x].kind in ("fact", "inference")
        }
        return "rules_out" if evidence & set(number_ids) else "also_unknown"
    cited = [i for i in (state.issue(x) for x in issue_ids) if i is not None and i.about == "idea"]
    if any(i.severity == "blocking" and i.status == "infeasible" for i in cited):
        return "rules_out"
    if any(i.severity == "blocking" and i.status in STANDING for i in cited):
        return "must_be_settled"
    if any(i.status in STANDING for i in cited):
        return "should_be_improved"
    return "supports"


def write_verdict(
    state: RunState, run_dir: Path, roster: Roster, *,
    decision: dict[str, Any] | None = None, explanation: dict[str, Any] | None = None,
) -> Path:
    """`decision`: the chair's Decision (method chair). `explanation`: the chair's Explanation of
    a not_valid verdict after a confirmed screen fail (method screen_fail). The label is
    `state.verdict_label`, set by code before the chair wrote either."""
    body = decision if decision is not None else explanation
    if body is None:
        raise ValueError("write_verdict needs a decision or an explanation")
    reasons = [
        {"effect": _effect(state, r["issue_ids"], r["number_ids"]), "finding": r["finding"], "issue_ids": r["issue_ids"], "number_ids": r["number_ids"]}
        for r in body["reasons"]
    ]
    changes = sorted(
        ({"type": c["type"], "action": c["action"], "issue_ids": sorted(c["issue_ids"], key=_issue_key), "number_ids": c["number_ids"]}
         for c in (decision or {}).get("changes", [])),
        key=lambda c: (CHANGE_ORDER.index(c["type"]), min((_issue_key(x) for x in c["issue_ids"]), default=0)),
    )
    if state.verdict_method == "screen_fail":
        blocking = [
            {"id": f"screen:{f['agent']}:{k + 1}", "title": c["constraint"], "detail": c["evidence"], "severity": "blocking",
             "status": "infeasible", "area": f["agent"], "number_ids": c["number_ids"]}
            for f in state.screen_fails for k, c in enumerate(f["checks"])
        ]
    else:
        blocking = [_issue_out(i) for i in state.idea_issues("blocking", (*STANDING, "infeasible"))]
    cited = collect_ids({"r": reasons, "c": changes}, "number_ids")
    missing = [state.numbers[x] for x in dict.fromkeys(cited) if x in state.numbers and state.numbers[x].kind == "missing"]
    took_part = {t.agent for t in state.turns if t.status == "ok"}
    doc = {
        "input_id": state.input_id,
        "verdict": state.verdict_label,
        "method": state.verdict_method,  # chair: after the debate; screen_fail: a confirmed hard-constraint fail
        "reasons": reasons,
        "blocking_issues": blocking,
        "changes_needed": changes,
        "agents": [{"id": a.id, "name": a.name, "role": a.role, "model": a.model} for a in roster.agents if a.id in took_part],
        "rounds": run_number("Debate rounds", state.debate_passes, "rounds", "this run: passes over the debating experts, see agent_log.jsonl"),
        "positions": (decision or {}).get("positions", []),
        "minor_issues": [_issue_out(i) for i in state.idea_issues("minor", STANDING)],
        "missing_data": [number_object(n) for n in missing],
        "screen_fails": state.screen_fails,
        "critic_final_opinion": state.critic_opinion,
        "final_question": state.final_question,
        "run_id": state.run_id,
        "idea_source": state.idea_source,
        "pack_id": state.pack_id,
    }
    return _write_json(doc, state, run_dir, VERDICT_FILE)


# --- plan.json -------------------------------------------------------------------------------


def write_plan(
    state: RunState, run_dir: Path, sections: dict[str, dict[str, Any]], owners: dict[str, str],
    outline: dict[str, Any] | None,
) -> Path:
    """`sections`: each planner's latest section (the plan fields it owns), by agent id.
    `outline`: the chair's summary, or None if the chair could not write it."""
    field: dict[str, Any] = {}
    for f in PLAN_FIELDS:
        owner = owners.get(f)
        field[f] = sections.get(owner, {}).get(f) if owner else None
    empty = [f for f in PLAN_FIELDS if not field[f]]

    def number(ref: dict[str, Any] | None, name: str) -> dict[str, Any]:
        return ref if ref else not_delivered(name, owners.get(name))

    fmt, claims, target = field["packaging_format"], field["claims"], field["capacity_target"]
    prices = field["competitor_prices"] or {"number_ids": [], "gap": None}
    doc = {
        "input_id": state.input_id,
        "verdict": state.verdict_label,
        "summary": {"text": outline["summary"], "number_ids": outline["number_ids"]} if outline else None,
        "process_steps": field["process_steps"] or [],
        "equipment": [
            {"name": e["name"], "data_id": e["data_id"], "capacity": {"number_id": e["number_id"]}} for e in field["equipment"] or []
        ],
        "capacity_target": {"number_id": target["number_id"], "why": target["why"]} if target else not_delivered("capacity_target", owners.get("capacity_target")),
        "packaging": {
            "form": fmt["form"] if fmt else None,
            "pack_size": {"number_id": fmt["number_id"]} if fmt else not_delivered("packaging_format", owners.get("packaging_format")),
            "allowed_claims": claims["allowed_claims"] if claims else [],
            "claims_to_avoid": claims["claims_to_avoid"] if claims else [],
        },
        "finance": {
            "cost_per_unit": number(field["cost_per_unit"], "cost_per_unit"),
            "price_per_unit": number(field["price_per_unit"], "price_per_unit"),
            "competitor_prices": {"number_ids": prices["number_ids"]},
            # Why the list is empty (or what it lacks), in the planner's words; null when it is complete.
            "competitor_prices_gap": prices["gap"],
            "capex": number(field["capex"], "capex"),
            "payback_months": number(field["payback_months"], "payback_months"),
        },
        "quality_checks": field["quality_checks"] or [],
        "fields_not_delivered": empty,
        "owners": {f: owners[f] for f in PLAN_FIELDS if f in owners},
        "open_issues": [_issue_out(i) for i in state.issues if i.phase == PhaseId.PLAN and i.about == "idea" and i.status in STANDING],
        "run_id": state.run_id,
        "idea_source": state.idea_source,
        "pack_id": state.pack_id,
    }
    return _write_json(doc, state, run_dir, PLAN_FILE, flatten=True)


def _flatten_refs(node: Any) -> Any:
    """After expansion: a reference object {"number": x} becomes x itself, {"number": x, "why": w}
    becomes x with `why` set to w (the capacity target), and {"numbers": [...]} becomes the list."""
    if isinstance(node, list):
        return [_flatten_refs(x) for x in node]
    if not isinstance(node, dict):
        return node
    node = {k: _flatten_refs(v) for k, v in node.items()}
    if set(node) in ({"number"}, {"number", "why"}):
        return {**node["number"], **({"why": node["why"]} if "why" in node else {})}
    if set(node) == {"numbers"}:
        return node["numbers"]
    return node


# --- agent_log.jsonl -------------------------------------------------------------------------


def _fmt(n: LedgerNumber) -> str:
    value = "missing" if n.value is None else f"{n.value:.10g} {n.unit}".strip()
    return f"{n.id} {n.label} = {value} ({n.kind}; {n.source})"


def _line(state: RunState, t: TurnRecord, to: str, message: str, node: Any) -> dict[str, Any]:
    numbers = [state.numbers[x] for x in dict.fromkeys(collect_ids(node, "number_ids")) if x in state.numbers]
    issues = sorted(dict.fromkeys(collect_ids(node, "issue_ids")), key=_issue_key)
    return {
        "time": t.finished, "turn": f"t{t.n:03d}", "phase": str(t.phase), "step": t.step, "agent": t.agent, "to": to,
        "message": message.strip(), "cites": [_fmt(n) for n in numbers] + issues,
    }


def _bullets(items: list[str]) -> str:
    return "".join(f"\n- {x}" for x in items if x)


def _issue_lines(m: dict[str, Any]) -> list[str]:
    out = [f"Raised {i['id']} ({i['severity']}, about the {i.get('about', 'idea')}): {i['title']}" for i in m.get("issues_opened", [])]
    out += [f"{u['issue_id']} -> {u['status']}: {u['note']}" for u in m.get("issue_updates", [])]
    return out


def _payload_text(m: dict[str, Any]) -> list[str]:
    out = []
    if p := m.get("position"):
        out.append(f"Leaning: {p['leaning']}. {p['reasoning']}")
    if sc := m.get("screen_check"):
        result = "fail" if any(c["status"] == "fail" for c in sc["checks"]) else "pass"  # derived, as in the orchestrator
        out.append(f"Screen result: {result}.")
        out += [f"{c['constraint']}: {c['status']} ({c['evidence']})" for c in sc["checks"]]
    if a := m.get("answer"):
        out.append(f"Answer to {a['question_id']}: {a['text']}")
    if fa := m.get("final_answer"):
        out.append(f"Final answer (leans {fa['leaning']}): {fa['text']}")
    if fo := m.get("final_opinion"):
        out.append(f"Recommends {fo['label']}.")
        out += [r["text"] for r in fo["reasons"]]
    for fr in m.get("fail_reviews") or []:
        out.append(f"Screen fail of {fr['agent']}: {'confirmed' if fr['confirmed'] else 'rejected'}. {fr['reason']}")
    if sec := m.get("section"):
        out.append(f"Plan fields: {', '.join(sec)}.")
    return out


def agent_log(state: RunState) -> list[dict[str, Any]]:
    """Every message of the run, in turn order, as the brief's agent_log lines."""
    lines: list[dict[str, Any]] = []
    for t in sorted(state.turns, key=lambda t: t.n):
        m = t.message
        if t.status != "ok" or m is None:
            last = t.errors[-1] if t.errors else "no reply"
            lines.append(_line(state, t, "chair", f"(turn {t.phase}/{t.step} failed after {t.attempts} attempts: {last})", {}))
            continue
        if t.agent == CHAIR_ID:
            lines += _chair_lines(state, t, m)
            continue
        to = "chair"
        if t.question_id and (q := state.question(t.question_id)) is not None:
            to = q.from_agent
        if t.agent != "critic":
            body = [m.get("summary", ""), *_payload_text(m), *(c["text"] for c in m.get("claims", [])), *_issue_lines(m)]
            lines.append(_line(state, t, to, body[0] + _bullets(body[1:]), m))
        else:
            for i in m.get("issues_opened", []):
                text = f"Issue {i['id']} ({i['severity']}, about the {i.get('about', 'idea')}): {i['title']}. {i['detail']}"
                lines.append(_line(state, t, i.get("against_agent") or "all", text, {"issue_ids": [i["id"]]}))
            updates = [f"{u['issue_id']} -> {u['status']}: {u['note']}" for u in m.get("issue_updates", [])]
            body = [m.get("summary", ""), *_payload_text(m), *(c["text"] for c in m.get("claims", [])), *updates]
            rest = {k: v for k, v in m.items() if k != "issues_opened"}
            lines.append(_line(state, t, "all", body[0] + _bullets(body[1:]), rest))
        if m.get("ask_chair"):
            lines.append(_line(state, t, "chair", f"Question to the chair: {m['ask_chair']}", {}))
    return lines


def _chair_lines(state: RunState, t: TurnRecord, m: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    if b := m.get("brief"):
        text = f"Brief: {b['product']} For: {b['application']} Markets: {', '.join(b['target_markets']) or 'not stated'}. Scale: {b['scale']}."
        out.append(_line(state, t, "all", text + _bullets([f"Gap: {g}" for g in b["gaps"]]), m))
    notes = (m.get("phase_opening") or {}).get("openings", []) + (m.get("moderation") or {}).get("notes", [])
    out += [_line(state, t, n["agent"], n["text"], n) for n in notes]
    if mod := m.get("moderation"):
        acts = [f"Assigned {a['issue_id']} to {a['against_agent']}." for a in mod["assignments"]]
        acts += [f"Marked {u['issue_id']} as a data gap: {u['note']}" for u in mod["issue_updates"]]
        if mod["route"]:
            acts.append(f"Routed the question to {mod['route']['to']}." + (f" Answer: {mod['route']['answer']}" if mod["route"]["answer"] else ""))
        if mod["next"]["action"] != "continue":
            acts.append(f"Next: {mod['next']['action']}" + (f" {mod['next']['agent']}" if mod["next"]["agent"] else "") + ".")
        if acts:
            out.append(_line(state, t, "all", " ".join(acts), {"issue_ids": [a["issue_id"] for a in mod["assignments"]]}))
    if fq := m.get("final_question"):
        out.append(_line(state, t, "all", f"Final question: {fq['question']}" if fq["question"] else "No final question.", {}))
    for key in ("decision", "explanation"):
        if d := m.get(key):
            parts = [f"Verdict {state.verdict_label} (set by code from the issue list)."]
            parts += [r["finding"] for r in d["reasons"]]
            parts += [f"Change ({c['type']}): {c['action']}" for c in d.get("changes", [])]
            parts += [f"{p['agent']} ({p['stance']}): {p['statement']}" for p in d.get("positions", [])]
            out.append(_line(state, t, "all", parts[0] + _bullets(parts[1:]), d))
    if p := m.get("plan"):
        out.append(_line(state, t, "all", f"Plan summary: {p['summary']}", p))
    if not out:
        out.append(_line(state, t, "all", m.get("summary", ""), m))
    return out


def write_agent_log(state: RunState, run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / LOG_FILE
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in agent_log(state)), encoding="utf-8")
    return path


# --- brief.md --------------------------------------------------------------------------------

BRIEF_MAX_WORDS = 500  # about one printed page
PLAN_BLOCKERS_SHOWN = 2  # blocking plan issues named in the brief's plan block
_BRIEF_SECTIONS = ("why", "changes", "blocking", "unknowns")  # whole entries are added round-robin in this order


def _value(n: dict[str, Any] | None) -> str:
    if not n or n.get("value") is None:
        return "missing"
    return f"{n['value']:.10g} {n['unit']}".strip()


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _clean(text: str) -> str:
    return _INTERNAL_IDS.sub("", text or "").strip()


def _words(lines: list[str]) -> int:
    return len("\n".join(lines).split())


def _brief_entries(verdict: dict[str, Any]) -> dict[str, list[str]]:
    """Every candidate line of each optional section, in priority order. Missing numbers are left
    out of the reasons' figures: they are what "What we don't know" lists."""
    why = []
    for r in verdict["reasons"]:
        known = [n for n in r["numbers"] if n.get("value") is not None][:2]
        nums = "; ".join(f"{n['label']}: {_value(n)} ({n['kind']})" for n in known)
        why.append(f"- **{EFFECT_TEXT[r['effect']]}.** {r['finding']}" + (f" _({nums})_" if nums else ""))
    changes = sorted(verdict["changes_needed"], key=lambda c: CHANGE_ORDER.index(c["type"]))
    return {
        "why": why,
        "changes": [f"- **{CHANGE_TITLES[c['type']]}:** {c['action']}" for c in changes],
        "blocking": [f"- {_clean(i['title'])} ({STATUS_TEXT.get(i['status'], i['status'])})" for i in verdict["blocking_issues"]],
        "unknowns": [f"- {n['label']}" for n in verdict["missing_data"]],
    }


def _kind_text(n: dict[str, Any]) -> str:
    """A number's kind for the brief; an assumption with no basis in the data says so."""
    kind = n.get("kind", "missing")
    if kind == "assumption" and (n.get("source") or "").strip().lower().startswith(GENERAL_KNOWLEDGE):
        return "assumption (general knowledge)"
    return kind


def render_brief(state: RunState, verdict: dict[str, Any], plan: dict[str, Any] | None) -> str:
    """One page (at most BRIEF_MAX_WORDS words): the verdict, then whole entries of each section
    in priority order while they fit, with a count of what is left out; the full records are in
    verdict.json and plan.json. Code renders every line; no model text is shortened."""
    label = verdict["verdict"]
    product = (state.brief or {}).get("product", "").strip() or state.idea.strip().splitlines()[0][:80]
    n_block = len(verdict["blocking_issues"])
    rule = {
        "not_valid": "A blocking problem stands that no change can fix, so no plan was made."
        if verdict["method"] == "chair" else "A hard constraint rules the idea out at the screen, so there was no debate and no plan.",
        "valid_with_changes": f"The idea can go ahead only after {_count(n_block, 'blocking issue')} "
        f"{'is' if n_block == 1 else 'are'} settled by the changes below.",
        "valid": "No blocking issue stands.",
    }[label]
    head = [f"# {verdict['input_id']}: {product}", "", f"**Verdict: {LABEL_TEXT[label]}.** {rule}"]

    plan_block: list[str] = []
    if plan:
        target, pack, fin = plan["capacity_target"], plan["packaging"], plan["finance"]
        rows = [("Capacity target", target), ("Pack size", pack["pack_size"]), ("Price per unit", fin["price_per_unit"]),
                ("Cost per unit", fin["cost_per_unit"]), ("CAPEX", fin["capex"]), ("Payback", fin["payback_months"])]
        prices = f"{len(fin['competitor_prices'])} from the data" if fin["competitor_prices"] else "none in the data"
        if fin.get("competitor_prices_gap"):
            prices += f" ({fin['competitor_prices_gap']})"
        plan_block = ["", "## Plan at a glance", "", "| Item | Value | Kind |", "|---|---|---|"]
        plan_block += [f"| {name} | {_value(n)} | {_kind_text(n)} |" for name, n in rows]
        plan_block += ["", f"- **Process:** {' → '.join(s['step'] for s in plan['process_steps']) or 'not delivered'}",
                       f"- **Pack:** {pack['form'] or 'not delivered'}", f"- **Competitor prices:** {prices}"]
        # A blocking problem the plan itself raised (sample A, 13.12: the estimated CAPEX is five
        # times the idea's limit) belongs on the page, not only in plan.json.
        plan_blockers = [i["title"] for i in plan.get("open_issues", []) if i["severity"] == "blocking"]
        if plan_blockers:
            more = len(plan_blockers) - PLAN_BLOCKERS_SHOWN
            plan_block.append(
                "- **Open in the plan:** " + "; ".join(plan_blockers[:PLAN_BLOCKERS_SHOWN])
                + (f"; …and {more} more in plan.json" if more > 0 else "")
            )

    stances: dict[str, int] = {}
    for p in verdict["positions"]:
        stances[p["stance"]] = stances.get(p["stance"], 0) + 1
    team = ", ".join(f"{_count(k, 'expert')} lean{'s' if k == 1 else ''} {LABEL_TEXT[s].lower()}" for s, k in sorted(stances.items(), key=lambda x: -x[1]))
    if (op := verdict["critic_final_opinion"]) is not None:
        team += ("; " if team else "") + f"the critic recommended {LABEL_TEXT[op['label']].lower()}"
    ok = [t for t in state.turns if t.status == "ok"]
    cost = sum(t.usage.cost_usd or 0.0 for t in state.turns)
    ideas = [i for i in state.issues if i.about == "idea"]
    resolved = sum(i.status == "resolved" for i in ideas)
    tail = (["", f"**Team leanings:** {team}."] if team else []) + ["", (
        f"_Run {state.run_id}: {_count(state.debate_passes, 'debate round')}, {_count(len(ok), 'turn')}, "
        f"{_count(len(ideas), 'issue')} raised ({resolved} settled), cost ${cost:.4f}. Full records, with every "
        f"number's kind and source: {'verdict.json, plan.json' if plan is not None else 'verdict.json'}, agent_log.jsonl._"
    )]

    entries = _brief_entries(verdict)
    titles = {"why": "Why", "changes": "Changes needed", "blocking": "Blocking issues", "unknowns": "What we don't know"}
    shown: dict[str, int] = {k: 0 for k in _BRIEF_SECTIONS}
    shown["why"] = min(1, len(entries["why"]))  # the verdict always comes with at least one reason

    def render() -> list[str]:
        body: list[str] = []
        for key in _BRIEF_SECTIONS:
            if not entries[key]:
                continue
            body += ["", f"## {titles[key]}"] + entries[key][: shown[key]]
            if (left := len(entries[key]) - shown[key]) > 0:
                body.append(f"- …and {left} more in verdict.json.")
            if key == "blocking":
                body += plan_block  # the plan sits after the issues it must settle
        if not entries["blocking"]:
            body += plan_block
        return head + body + tail

    while True:  # round-robin: one more entry per section per pass, while the page has room
        added = False
        for key in _BRIEF_SECTIONS:
            if shown[key] < len(entries[key]):
                shown[key] += 1
                if _words(render()) <= BRIEF_MAX_WORDS:
                    added = True
                else:
                    shown[key] -= 1
        if not added:
            break
    return "\n".join(render()) + "\n"


def write_brief(state: RunState, run_dir: Path) -> Path:
    verdict = json.loads((run_dir / VERDICT_FILE).read_text(encoding="utf-8"))
    # Only a plan this run wrote: a plan.json left in the directory by an earlier run is not read.
    plan_path = run_dir / PLAN_FILE
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if PLAN_FILE in state.outputs else None
    path = run_dir / BRIEF_FILE
    path.write_text(render_brief(state, verdict, plan), encoding="utf-8")
    return path
