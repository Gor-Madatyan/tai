"""The run's outputs, in the format the brief asks for, all built by code from the run state.

    verdict.json      input_id, verdict (set by code from the issue list), reasons, blocking_issues,
                      changes_needed, agents, rounds, plus positions, minor issues, missing data,
                      the blocking issues the plan raised, and `numbers`: every number cited, once
    plan.json         process_steps, equipment, capacity_target, packaging, finance (and
                      quality_checks), assembled from the planners' fields; none for not_valid
    agent_log.jsonl   one line per message: time, agent, to, message, cites
    brief.md          one page for a manager, rendered from verdict.json and plan.json

The agents write only short texts (findings, actions, statements, plan fields) that pass the
wording checks (tai.run.lint); code sets the label, picks and orders everything, and writes the
frames around those texts, so the same record always gives the same files.

Numbers are full objects {id, label, value, unit, kind, source} plus, by kind, `how` (inference),
`why` (assumption) or `what_would_resolve_it` (missing). In verdict.json each is written once, in
the top-level `numbers` list, and everything else cites it by id in `number_ids` (bench 15.12: 133
number objects for 37 numbers when every citation repeated the object); a figure recorded under
several ids is cited by its earliest id. In plan.json, where a number mostly stands in one field,
every `number_ids` list becomes `numbers` and every `number_id` becomes `number`, the object itself.
Every ledger id a number's source or explanation names is in the file too: after the cited numbers
in verdict.json, and in a final `named_numbers` list in plan.json (`named_numbers`).
Before a JSON file is written, `check_no_bare_numbers` refuses any JSON number outside a number
object (the hard rule in CLAUDE.md).
"""

import json
import re
from pathlib import Path
from typing import Any, get_args

from tai.bootstrap.roster import Roster
from tai.orchestrator.phases import CHAIR_ID, GENERAL_KNOWLEDGE, PLAN_FIELDS, PhaseId
from tai.run.money import MONEY_CHAIN, payback
from tai.run.schema import ChangeType
from tai.run.state import (
    STANDING,
    Issue,
    LedgerNumber,
    RunState,
    TurnRecord,
    collect_ids,
    figure_key,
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
    "new_capability": "New capabilities the company must add", "lab_test": "Lab tests", "pilot_trial": "Trials", "supplier_quote": "Supplier quotes", "market_data": "Market data",
    "regulatory_step": "Regulatory steps", "label_change": "Label changes", "redesign": "Product or process changes",
    "internal_decision": "Decisions the company must make",
}
MACHINES_SHOWN = 3  # machines the documents do not list, named in the "How far" line
# The other changes, counted in the brief's "How far the company is" line: (singular, plural).
CHANGE_NOUNS = {
    "lab_test": ("lab test", "lab tests"), "pilot_trial": ("trial", "trials"), "supplier_quote": ("supplier quote", "supplier quotes"),
    "market_data": ("market study", "market studies"), "regulatory_step": ("regulatory step", "regulatory steps"),
    "label_change": ("label change", "label changes"), "redesign": ("product or process change", "product or process changes"),
    "internal_decision": ("company decision", "company decisions"),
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


def number_object(n: LedgerNumber, state: RunState | None = None) -> dict[str, Any]:
    """The number as an output writes it. With `state`, the ledger ids its source and explanation
    name are written as their corrections (`RunState.current`), as `number_ids` are."""
    source, explanation = n.source, n.explanation
    if state is not None:
        source, explanation = _current_refs(source, state), _current_refs(explanation, state)
    out: dict[str, Any] = {"id": n.id, "label": n.label, "value": n.value, "unit": n.unit, "kind": n.kind, "source": source}
    if key := KIND_KEY.get(n.kind):
        out[key] = explanation
    return out


_LEDGER_ID = re.compile(r"\b[tT]\d{3}\.n\d+\b")


def _current_refs(text: str, state: RunState) -> str:
    return _LEDGER_ID.sub(lambda m: state.current(m.group(0)) if m.group(0) in state.numbers else m.group(0), text or "")


def _named_ids(obj: dict[str, Any], state: RunState) -> list[str]:
    """The ledger ids a number object names in its source and its explanation."""
    text = " ".join(str(obj.get(k) or "") for k in ("source", *KIND_KEY.values()))
    return [x for x in dict.fromkeys(_LEDGER_ID.findall(text)) if x in state.numbers]


def _number_objects(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [o for x in node for o in _number_objects(x)]
    if not isinstance(node, dict):
        return []
    here = [node] if _is_number_object(node) and "id" in node else []
    return here + [o for v in node.values() for o in _number_objects(v)]


def named_numbers(held: list[dict[str, Any]], state: RunState) -> list[dict[str, Any]]:
    """The numbers that the numbers in `held` name in their sources and explanations (and those
    name in turn) but that `held` lacks, so that every id an output names can be looked up in it
    (bench 1512g: verdict.json named the CAPEX's seven parts in its source without holding them,
    and plan.json named 20 ids it did not embed)."""
    have = {o["id"] for o in held}
    queue, out = list(held), []
    while queue:
        for x in _named_ids(queue.pop(0), state):
            if x not in have:
                have.add(x)
                obj = number_object(state.numbers[x], state)
                out.append(obj)
                queue.append(obj)
    return out


def run_number(label: str, value: float, unit: str, source: str) -> dict[str, Any]:
    """A number about the run itself (rounds, turns), counted by code."""
    return {"label": label, "value": value, "unit": unit, "kind": "fact", "source": source}


def not_delivered(field: str, owner: str | None) -> dict[str, Any]:
    who = f"`{owner}` did not deliver it" if owner else "no agent owns it (the roster's plan_owners)"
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
    n = state.numbers.get(state.current(number_id))
    if n is None:
        raise BareNumberError(f"number id {number_id!r} is not in the ledger")
    return number_object(n, state)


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


def cite_numbers(doc: dict[str, Any], state: RunState) -> dict[str, Any]:
    """`doc` with each figure cited by one id (the earliest of the ids that record it, see
    `distinct_numbers`) and a `numbers` list holding every cited number once, in order of first
    citation."""
    for x in collect_ids(doc, "number_ids"):
        if x not in state.numbers:
            raise BareNumberError(f"number id {x!r} is not in the ledger")
    # A corrected number is cited as its correction.
    doc = _recite(doc, {x: state.current(x) for x in collect_ids(doc, "number_ids")})
    cited = list(dict.fromkeys(collect_ids(doc, "number_ids")))
    keep = set(distinct_numbers(state, cited))
    same = {x: next(k for k in keep if _figure_key(state, k) == _figure_key(state, x)) for x in cited if x not in keep}
    doc = _recite(doc, same)
    numbers = [number_object(state.numbers[x], state) for x in dict.fromkeys(collect_ids(doc, "number_ids"))]
    return {**doc, "numbers": numbers + named_numbers(numbers, state)}


def _recite(node: Any, same: dict[str, str]) -> Any:
    if isinstance(node, list):
        return [_recite(x, same) for x in node]
    if not isinstance(node, dict):
        return node
    return {k: list(dict.fromkeys(same.get(x, x) for x in v)) if k == "number_ids" and isinstance(v, list) else _recite(v, same)
            for k, v in node.items()}


def _write_json(
    doc: dict[str, Any], state: RunState, run_dir: Path, name: str, *, flatten: bool = False, cite: bool = False,
) -> Path:
    if cite:
        doc = cite_numbers(doc, state)
    else:
        doc = expand_numbers(doc, state)
    if flatten:
        doc = _flatten_refs(doc)
    if not cite and (named := named_numbers(_number_objects(doc), state)):
        # plan.json embeds its numbers where they stand; the ones they name go in one list at the end.
        doc = {**doc, "named_numbers": named}
    check_no_bare_numbers(doc)
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / name
    path.write_text(_one_line_ids(json.dumps(doc, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")
    return path


_ID_LIST = re.compile(r'\[\n\s+((?:"[\w.-]{1,20}",\n\s+)*"[\w.-]{1,20}")\n\s+\]')


def _one_line_ids(text: str) -> str:
    """A list of ids on one line (`"issue_ids": ["I1", "I10"]`), not one id per line."""
    return _ID_LIST.sub(lambda m: "[" + ", ".join(x.strip().rstrip(",") for x in m.group(1).split("\n")) + "]", text)


# --- verdict.json ----------------------------------------------------------------------------


def _issue_key(issue_id: str) -> int:
    return int(issue_id[1:]) if issue_id[1:].isdigit() else 0


def _issue_out(state: RunState, i: Issue) -> dict[str, Any]:
    # merged_from: the same finding recorded by other screeners, merged into this issue (their
    # texts stay in state.json and the agent log; the numbers moved here).
    # against_agent: the expert whose work the issue concerns (it was called `area`, which read as
    # the topic: bench 15.12 listed "Activation recipe" under unit_economics).
    merged = [{"id": x, "against_agent": m.against_agent} for x in i.merged_from if (m := state.issue(x)) is not None]
    return {"id": i.id, "title": i.title, "detail": i.detail, "severity": i.severity, "status": i.status,
            "against_agent": i.against_agent, "merged_from": merged, "number_ids": distinct_numbers(state, i.number_ids)}


def _beyond_issues(state: RunState, issue_ids: list[str], number_ids: list[str]) -> list[str]:
    """The numbers of a position or of a critic's reason that its cited issues do not carry already.
    The reasons, the changes, the positions and the critic's opinion each group the same issues for
    their own question (why, what to do, who leans where, does the critic agree); bench 1512c listed
    the same numbers under all four. The positions and the opinion now add only what is new; the
    reasons and changes keep theirs, which brief.md quotes."""
    carried: set[Any] = set()
    for x in issue_ids:
        if (i := state.issue(state.kept(x))) is not None:
            for n in i.number_ids:
                carried |= {n, _figure_key(state, n)}
    carried.discard(None)
    return [n for n in distinct_numbers(state, number_ids) if n not in carried and _figure_key(state, n) not in carried]


def plan_blocking_issues(state: RunState) -> list[Issue]:
    """Blocking idea issues the plan raised and left standing (a CAPEX over the budget, bench 15.12).
    They do not change the label, which the issues before the plan settle, but a reader of
    verdict.json must see them."""
    return [i for i in state.issues if i.phase == PhaseId.PLAN and i.about == "idea" and i.severity == "blocking"
            and i.status in STANDING and not i.merged_into]


def distinct_numbers(state: RunState, ids: list[str]) -> list[str]:
    """`ids` with repeats of one figure dropped, keeping the earliest id. Experts who do not see each
    other (in the screen, for example) record the same document figure under their own ids; a
    reason then cites it twice. A repeat has the same `figure_key` (tai.run.state): the ledger
    already keeps most repeats under their first id when they are recorded; this also merges what
    it leaves apart, such as two readings of a markdown table with no row id. Missing values (no
    value to compare) and other figures with no document are kept: code cannot tell them apart."""
    return [x for x in dict.fromkeys(ids) if x in _firsts(state, ids)]


def _figure_key(state: RunState, number_id: str) -> tuple | None:
    n = state.numbers.get(number_id)
    return None if n is None else figure_key(n)


def _firsts(state: RunState, ids: list[str]) -> set[str]:
    """The ids of `ids` that are the earliest record of their figure (or have no comparable key)."""
    order = sorted(dict.fromkeys(ids), key=lambda x: (state.numbers[x].turn if x in state.numbers else 0))
    first: dict[tuple, str] = {}
    for x in order:
        if (k := _figure_key(state, x)) is not None:
            first.setdefault(k, x)
    return {x for x in ids if (k := _figure_key(state, x)) is None or first[k] == x}


def _ids_of(issues: list[Issue]) -> set[str]:
    return {i.id for i in issues}


def _effect(state: RunState, issue_ids: list[str], number_ids: list[str]) -> str:
    if state.verdict_method == "screen_fail":
        # The idea is ruled out by the failed checks the critic confirmed, each now an infeasible
        # issue. A reason citing one rules it out (it must rest on a fact or inference, see
        # RunState._reason_errors); anything else only adds what is not known.
        ruling = _ids_of(state.idea_issues("blocking", ("infeasible",)))
        return "rules_out" if ruling & set(issue_ids) else "also_unknown"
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
        {"effect": _effect(state, r["issue_ids"], r["number_ids"]), "finding": r["finding"], "issue_ids": r["issue_ids"],
         "number_ids": distinct_numbers(state, r["number_ids"])}
        for r in body["reasons"]
    ]
    changes = sorted(
        ({"type": c["type"], "action": c["action"], "issue_ids": sorted(c["issue_ids"], key=_issue_key),
          "number_ids": distinct_numbers(state, c["number_ids"])}
         for c in (decision or {}).get("changes", [])),
        key=lambda c: (CHANGE_ORDER.index(c["type"]), min((_issue_key(x) for x in c["issue_ids"]), default=0)),
    )
    # One entry per issue: a failed screen check is its issue (opened by code), so a confirmed
    # fail is listed once, as infeasible, with the check's numbers.
    plan_ids = {i.id for i in plan_blocking_issues(state)}
    blocking = [_issue_out(state, i) for i in state.idea_issues("blocking", (*STANDING, "infeasible")) if i.id not in plan_ids]
    cited = collect_ids({"r": reasons, "c": changes}, "number_ids")
    missing = [state.numbers[x] for x in dict.fromkeys(cited) if x in state.numbers and state.numbers[x].kind == "missing"]
    took_part = {t.agent for t in state.turns if t.status == "ok"}
    # A position says where an expert leans; the issues are listed under the reasons, so a position
    # names none and keeps only the numbers the reasons do not cite or carry in their issues.
    reason_issues = [x for r in reasons for x in r["issue_ids"]]
    reason_numbers = {x for r in reasons for x in r["number_ids"]}
    positions = [{k: v for k, v in p.items() if k != "issue_ids"}
                 | {"number_ids": [x for x in _beyond_issues(state, reason_issues, p["number_ids"]) if x not in reason_numbers]}
                 for p in (decision or {}).get("positions", [])]
    opinion = state.critic_opinion
    if opinion is not None:
        opinion = {**opinion, "reasons": [{**r, "number_ids": _beyond_issues(state, r["issue_ids"], r["number_ids"])}
                                          for r in opinion["reasons"]]}
    doc = {
        "input_id": state.input_id,
        "verdict": state.verdict_label,
        "method": state.verdict_method,  # chair: after the debate; screen_fail: a confirmed hard-constraint fail
        "reasons": reasons,
        "blocking_issues": blocking,
        "changes_needed": changes,
        "agents": [{"id": a.id, "name": a.name, "role": a.role, "model": a.model} for a in roster.agents if a.id in took_part],
        "rounds": run_number("Debate rounds", state.debate_passes, "rounds", "this run: passes over the debating experts, see agent_log.jsonl"),
        "positions": positions,
        "minor_issues": [_issue_out(state, i) for i in state.idea_issues("minor", STANDING) if i.phase != PhaseId.PLAN],
        # Written again after the plan (see the orchestrator), with what the plan left blocking.
        "plan_blocking_issues": [_issue_out(state, i) for i in plan_blocking_issues(state)],
        "missing_data": {"number_ids": [n.id for n in missing]},
        "screen_fails": state.screen_fails,
        "critic_final_opinion": opinion,
        "final_question": state.final_question,
        "run_id": state.run_id,
        "idea_source": state.idea_source,
        "pack_id": state.pack_id,
    }
    return _write_json(doc, state, run_dir, VERDICT_FILE, cite=True)


# --- plan.json -------------------------------------------------------------------------------


def plan_payback(state: RunState, field: dict[str, Any]) -> dict[str, Any]:
    """The payback, worked out by code from the plan's price, cost, sales volume and CAPEX (each as
    its latest correction); `missing`, saying why, when one is lacking or they do not fit."""
    chain: dict[str, dict[str, Any] | None] = {}
    for f in MONEY_CHAIN:
        ref = field.get(f)
        n = state.numbers.get(state.current(ref["number_id"])) if isinstance(ref, dict) and ref.get("number_id") else None
        chain[f] = n.model_dump() if n is not None else None
    return payback(chain)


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
            "sales_volume": number(field["sales_volume"], "sales_volume"),
            "competitor_prices": {"number_ids": prices["number_ids"]},
            # Why the list is empty (or what it lacks), in the planner's words; null when it is complete.
            "competitor_prices_gap": prices["gap"],
            "capex": number(field["capex"], "capex"),
            "payback_months": plan_payback(state, field),
        },
        "quality_checks": field["quality_checks"] or [],
        "fields_not_delivered": empty,
        "owners": {f: owners[f] for f in PLAN_FIELDS if f in owners},
        "open_issues": [_issue_out(state, i) for i in state.issues if i.phase == PhaseId.PLAN and i.about == "idea" and i.status in STANDING],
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
        out += [f"{c['constraint']}: {c['status']} ({c['evidence']})" + (f" Opened {c['issue_id']}." if c.get("issue_id") else "")
                for c in sc["checks"]]
    if a := m.get("answer"):
        out.append(f"Answer to {a['question_id']}: {a['text']}")
    if fa := m.get("final_answer"):
        out.append(f"Final answer (leans {fa['leaning']}): {fa['text']}")
    if fo := m.get("final_opinion"):
        out.append(f"Recommends {fo['label']}.")
        out += [r["text"] for r in fo["reasons"]]
    for fr in m.get("fail_reviews") or []:
        confirmed = fr["confirmed"] and not fr.get("fixable_by_change", False)
        word = "confirmed" if confirmed else "rejected"
        reason = re.sub(r"(?i)^\s*(?:confirmed|rejected)[.:,]\s*", "", fr["reason"])  # "Confirmed. The record..." would repeat the word
        fix = " A change would meet it; it goes to the debate." if fr["confirmed"] and not confirmed else ""
        out.append(f"Screen fail of {fr['agent']}: {word}. {reason}{fix}")
    for d in m.get("duplicates") or []:
        out.append(f"Same finding: {', '.join(d['merge'])} merged into {d['keep']}. {d['reason']}")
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
        fields = (b["product"], b["application"], ", ".join(b["target_markets"]) or "not stated", b["scale"])
        product, use, markets, scale = (f.strip().rstrip(".") for f in fields)
        text = f"Brief: {product}. For: {use}. Markets: {markets}. Scale: {scale}."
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
            how = "a hard constraint fail the critic confirmed" if key == "explanation" else "the issue list"
            parts = [f"Verdict {state.verdict_label} (set by code from {how})."]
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
    value, unit = n["value"], n["unit"].strip()
    if value == 1 and (m := re.match(r"([A-Za-z]{3,}?)s\b(?=\s*(?:/|per\b|$))", unit)):
        unit = m.group(1) + unit[m.end():]  # "1 mats/pack" -> "1 mat/pack"
    return f"{value:,.10g} {unit}".strip()


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _clean(text: str) -> str:
    return _INTERNAL_IDS.sub("", text or "").strip()


def _words(lines: list[str]) -> int:
    return len("\n".join(lines).split())


def _numbers(verdict: dict[str, Any], node: dict[str, Any]) -> list[dict[str, Any]]:
    """The number objects `node` cites, from verdict.json's `numbers` list."""
    by_id = {n["id"]: n for n in verdict.get("numbers", [])}
    return [by_id[x] for x in node.get("number_ids", []) if x in by_id]


def _brief_entries(verdict: dict[str, Any]) -> dict[str, list[str]]:
    """Every candidate line of each optional section, in priority order. Missing numbers are left
    out of the reasons' figures: they are what "What we don't know" lists."""
    why = []
    for r in verdict["reasons"]:
        known = [n for n in _numbers(verdict, r) if n.get("value") is not None][:2]
        nums = "; ".join(f"{n['label']}: {_value(n)} ({n['kind']})" for n in known)
        why.append(f"- **{EFFECT_TEXT[r['effect']]}.** {r['finding']}" + (f" _({nums})_" if nums else ""))
    changes = sorted(verdict["changes_needed"], key=lambda c: CHANGE_ORDER.index(c["type"]))
    return {
        "why": why,
        "changes": [f"- **{CHANGE_TITLES[c['type']]}:** {c['action']}" for c in changes],
        "blocking": [f"- {_clean(i['title'])} ({STATUS_TEXT.get(i['status'], i['status'])})" for i in verdict["blocking_issues"]],
        "unknowns": _unknowns(verdict),
    }


def _unknowns(verdict: dict[str, Any]) -> list[str]:
    """What we don't know: the minor data gaps (a screen check that came out unknown is one; a
    blocking data gap is under Blocking issues already), then the missing numbers the reasons and
    changes cite that no listed issue carries."""
    issues = verdict["blocking_issues"] + verdict.get("minor_issues", [])
    gaps = [i for i in verdict.get("minor_issues", []) if i.get("status") == "data_gap"]
    carried = {x for i in issues for x in i.get("number_ids", [])}
    missing = _numbers(verdict, verdict["missing_data"])
    return [f"- {_clean(i['title'])}" for i in gaps] + [f"- {n['label']}" for n in missing if n.get("id") not in carried]


def _kind_text(n: dict[str, Any]) -> str:
    """A number's kind for the brief; an assumption with no basis in the data says so."""
    kind = n.get("kind", "missing")
    if kind == "assumption" and (n.get("source") or "").strip().lower().startswith(GENERAL_KNOWLEDGE):
        return "assumption (general knowledge)"
    return kind


def product_name(title: str, input_id: str) -> str:
    """The brief's heading names the product only: the input id is in front of it already
    ("P04: P04 ..."), and a profile's file name is no name. The intake check (RunState._title_errors)
    asks the model again; this is the safety net for a title accepted on the last attempt. It drops
    the id or file name wherever it stands: "P06_waterproofing_construction - X", "X (P06_...)",
    "X from P06_....md"."""
    file = rf"(?<![\w-]){re.escape(input_id)}(?:_[\w-]*)?(?i:\.[a-z]{{2,4}})?(?![\w-])"
    out = re.sub(rf"\s*(?i:\b(?:from|in|of)\s+)?[(\[]?{file}[)\]]?", " ", title.strip())
    out = re.sub(r"\s+", " ", out).strip(" :.,;-–—")
    return out or title.strip()


def _distance(verdict: dict[str, Any], plan: dict[str, Any] | None) -> list[str]:
    """How far the company is from making the product (user decision 15.12, option C): the label
    says whether the idea can work, this line says what it takes this company. Code builds it from
    the record: the verdict's `new_capability` changes, the plan's machines that no document lists
    (`data_id` null: code knows this without the chair's typing), the other changes counted by
    type, and the plan's payback, said to be unsettled while a blocking plan issue stands and
    naming the assumed inputs it rests on (bench 15.12: P06 quoted 2.9 months the plan disputed,
    P07 11.1 months on an assumed price). Empty when there is nothing to say."""
    changes = verdict["changes_needed"]
    new = sum(c["type"] == "new_capability" for c in changes)
    machines = [e["name"] for e in (plan or {}).get("equipment", []) if not (e.get("data_id") or "").strip()]
    counts = {t: sum(c["type"] == t for c in changes) for t in CHANGE_NOUNS}
    work = [f"{k} {CHANGE_NOUNS[t][k != 1]}" for t, k in counts.items() if k]
    if not (new or machines or work):
        return []
    parts = []
    if new:
        parts.append(f"{new} new {'capability' if new == 1 else 'capabilities'} to add")
    if machines:
        names = ", ".join(machines[:MACHINES_SHOWN]) + (", …" if len(machines) > MACHINES_SHOWN else "")
        parts.append(f"{_count(len(machines), 'machine')} the documents do not list ({names})")
    if not parts:
        parts.append("no new capability named")
    if work:
        parts.append(("then " if new or machines else "") + ", ".join(work))
    line = "**How far the company is from making it:** " + "; ".join(parts) + "."
    if plan:
        fin = plan.get("finance") or {}
        blockers = sum(i["severity"] == "blocking" for i in plan.get("open_issues", []))
        payback = fin.get("payback_months")
        if blockers:
            line += f" Payback in the plan: not settled ({_count(blockers, 'blocking issue')} still open in the plan)."
        elif payback and payback.get("value") is not None:
            assumed = [name for name, key in (("price", "price_per_unit"), ("sales volume", "sales_volume"),
                                              ("cost", "cost_per_unit"), ("CAPEX", "capex"))
                       if (fin.get(key) or {}).get("kind") == "assumption"]
            basis = f", resting on an assumed {_and(assumed)}" if assumed else ""
            line += f" Payback in the plan: {_value(payback)} ({_kind_text(payback)}{basis})."
        elif payback and payback.get("kind") == "missing":
            line += f" Payback in the plan: not worked out ({payback.get('what_would_resolve_it') or 'an input is missing'})."
    return ["", line]


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def render_brief(state: RunState, verdict: dict[str, Any], plan: dict[str, Any] | None) -> str:
    """One page (at most BRIEF_MAX_WORDS words): the verdict, then whole entries of each section
    in priority order while they fit, with a count of what is left out; the full records are in
    verdict.json and plan.json. Code renders every line; no model text is shortened."""
    label = verdict["verdict"]
    brief = state.brief or {}
    product = product_name(brief.get("title") or brief.get("product") or "", str(verdict["input_id"]))
    product = product or state.idea.strip().splitlines()[0][:80]
    n_block = len(verdict["blocking_issues"])
    rule = {
        "not_valid": "A blocking problem stands that no change can fix, so no plan was made."
        if verdict["method"] == "chair" else "A hard constraint rules the idea out at the screen, so there was no debate and no plan.",
        "valid_with_changes": f"The idea can go ahead only after {_count(n_block, 'blocking issue')} "
        f"{'is' if n_block == 1 else 'are'} settled by the changes below.",
        "valid": "No blocking issue stands.",
    }[label]
    head = [f"# {verdict['input_id']}: {product}", "", f"**Verdict: {LABEL_TEXT[label]}.** {rule}"] + _distance(verdict, plan)

    plan_block: list[str] = []
    if plan:
        target, pack, fin = plan["capacity_target"], plan["packaging"], plan["finance"]
        rows = [("Capacity target", target), ("Sales volume", fin["sales_volume"]), ("Pack size", pack["pack_size"]),
                ("Price per unit", fin["price_per_unit"]), ("Cost per unit", fin["cost_per_unit"]), ("CAPEX", fin["capex"]),
                ("Payback", fin["payback_months"])]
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
    ideas = [i for i in state.issues if i.about == "idea" and not i.merged_into]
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
