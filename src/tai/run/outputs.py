"""verdict.json and plan.json, built from the run state.

Every `number_ids` list in what the agents wrote is replaced by `numbers`: the full ledger
entries {id, label, value, unit, kind, source}. Before a file is written, `check_no_bare_numbers`
walks it and refuses any JSON number outside such an entry (the hard rule in CLAUDE.md).

The verdict comes from the chair's decision (method `chair`) or, after a confirmed screen fail,
from code with the chair's explanation (method `screen_fail`). Code adds every issue that is
still `open` (to the conditions) or a `data_gap` (to the open questions) and that the chair did
not cite, so nothing open is lost.
"""

import json
from pathlib import Path
from typing import Any

from tai.run.state import Issue, RunState, collect_ids

VERDICT_FILE = "verdict.json"
PLAN_FILE = "plan.json"
NUMBER_KEYS = frozenset({"id", "label", "value", "unit", "kind", "source"})


class BareNumberError(ValueError):
    """An output holds a number that is not a labelled ledger entry."""


def expand_numbers(node: Any, state: RunState) -> Any:
    """Replace every `number_ids` list with `numbers`: the ledger entries it names."""
    if isinstance(node, list):
        return [expand_numbers(x, state) for x in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k == "number_ids":
            out["numbers"] = [_ledger_entry(i, state) for i in v]
        else:
            out[k] = expand_numbers(v, state)
    return out


def _ledger_entry(number_id: str, state: RunState) -> dict[str, Any]:
    n = state.numbers.get(number_id)
    if n is None:
        raise BareNumberError(f"number id {number_id!r} is not in the ledger")
    return n.model_dump(include=set(NUMBER_KEYS))


def check_no_bare_numbers(node: Any, path: str = "$") -> None:
    """Raise BareNumberError for any int or float outside a {id, label, value, unit, kind, source}
    object (where only `value` may be numeric)."""
    if isinstance(node, bool) or node is None or isinstance(node, str):
        return
    if isinstance(node, int | float):
        raise BareNumberError(f"bare number {node!r} at {path}")
    if isinstance(node, list):
        for i, x in enumerate(node):
            check_no_bare_numbers(x, f"{path}[{i}]")
        return
    if isinstance(node, dict):
        is_number = set(node) == NUMBER_KEYS
        for k, v in node.items():
            if is_number and k == "value" and (v is None or isinstance(v, int | float)) and not isinstance(v, bool):
                continue
            check_no_bare_numbers(v, f"{path}.{k}")
        return
    raise BareNumberError(f"unexpected {type(node).__name__} at {path}")


def _issue(i: Issue) -> dict[str, Any]:
    return {
        "id": i.id, "phase": i.phase.value, "title": i.title, "detail": i.detail, "severity": i.severity,
        "status": i.status, "opened_by": i.opened_by, "against_agent": i.against_agent,
        "last_note": i.history[-1].note if i.history else "",
    }


def _write(doc: dict[str, Any], state: RunState, run_dir: Path, name: str) -> Path:
    doc = expand_numbers(doc, state)
    check_no_bare_numbers(doc)
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / name
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def write_verdict(
    state: RunState, run_dir: Path, *, decision: dict[str, Any] | None = None, explanation: dict[str, Any] | None = None
) -> Path:
    """`decision`: the chair's Decision (method chair). `explanation`: the chair's Explanation of
    a verdict code fixed after a confirmed screen fail (method screen_fail)."""
    body = decision if decision is not None else explanation
    if body is None:
        raise ValueError("write_verdict needs a decision or an explanation")
    conditions = list(body["conditions"])
    open_questions = list(body["open_questions"])
    cited = set(collect_ids(body, "issue_ids"))
    for i in state.issues:
        if i.id in cited:
            continue
        note = f" ({i.history[-1].note})" if len(i.history) > 1 else ""
        if i.status == "open":
            conditions.append({
                "text": f"Still open ({i.severity}): {i.title}. {i.detail}", "issue_ids": [i.id], "number_ids": [],
                "added_by": "code",
            })
        elif i.status == "data_gap":
            open_questions.append(f"{i.id} (data gap, added by code): {i.title}{note}")
    doc = {
        "run_id": state.run_id,
        "idea_source": state.idea_source,
        "pack_id": state.pack_id,
        "verdict": state.verdict_label,
        "method": state.verdict_method,  # chair: the chair decided; screen_fail: a confirmed hard-constraint fail
        "screen_fails": state.screen_fails,
        "reasons": body["reasons"],
        "conditions": conditions,
        "open_questions": open_questions,
        "positions": decision["positions"] if decision is not None else [],
        "critic_final_opinion": state.critic_opinion,
        "final_question": state.final_question,
        "open_blocking_issues": [_issue(i) for i in state.open_issues("blocking")],
        "issues": [_issue(i) for i in state.issues],
    }
    return _write(_with_issue_lists(doc), state, run_dir, VERDICT_FILE)


def _with_issue_lists(doc: dict[str, Any]) -> dict[str, Any]:
    """Explanation claims have no `issue_ids`; give every condition the same shape."""
    doc["conditions"] = [{"issue_ids": [], **c} for c in doc["conditions"]]
    doc["reasons"] = [{"issue_ids": [], **r} for r in doc["reasons"]]
    return doc


def write_plan(state: RunState, outline: dict[str, Any], sections: dict[str, dict[str, Any]], run_dir: Path) -> Path:
    """`sections`: each planner's latest section, by agent id. The chair's `section_order` picks
    and orders them; sections it leaves out are listed under `omitted_sections`."""
    order = [a for a in dict.fromkeys(outline["section_order"]) if a in sections]
    doc = {
        "run_id": state.run_id,
        "idea_source": state.idea_source,
        "pack_id": state.pack_id,
        "verdict": state.verdict_label,
        "summary": outline["summary"],
        "sections": [{"agent": a, **sections[a]} for a in order],
        "milestones": outline["milestones"],
        "open_points": outline["open_points"],
        "omitted_sections": [a for a in sections if a not in order],
        "open_issues": [_issue(i) for i in state.open_issues()],
    }
    return _write(doc, state, run_dir, PLAN_FILE)
