"""Wording checks on the texts that go into verdict.json, plan.json and brief.md.

The label and the structure of the outputs come from code; the agents write only short findings,
actions and statements. These checks keep those texts plain and consistent with the label:

- no verdict words (valid, not valid, conditional, ...): code sets the label and its frame;
- no internal ids (ledger ids such as t003.n1, issue ids such as I5, question ids, agent ids):
  citations go in `issue_ids` and `number_ids`, never in the prose;
- no hedging (may, might, possibly, likely, ...): a finding is stated or left out;
- every quantity in the text is the value of a number the text cites (small counts up to 10,
  years and codes such as GOST 33487-2015 or EQ-0015 excepted; a figure with a unit or currency,
  such as "7 USD", "$7" or "25kg", is never a count);
- English only (no Cyrillic), and a word limit per field.

Every problem starts with WORDING, so the turn runner can tell wording problems from the others:
on the last attempt a reply whose only problems are wording problems is accepted, and the
problems are kept in `TurnRecord.warnings` (a chair turn that fails would fail the run).
"""

import re
from collections.abc import Iterable

WORDING = "wording: "

_VERDICT_WORDS = re.compile(
    r"\b(not[\s_-]+valid|invalid|valid[\s_]+with[\s_]+changes|conditional(?:ly)?|validity|valid)\b", re.IGNORECASE
)
_HEDGES = re.compile(
    r"\b(may|might|perhaps|possibly|probably|likely|unlikely|seems?|appears?|apparently|arguably|"
    r"presumably|potentially|could\s+be)\b",
    re.IGNORECASE,
)
_INTERNAL_IDS = re.compile(r"\b[tT]\d{3}\.n\d+\b|\b[IQ]\d{1,3}\b")
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")
# Codes whose digits are not quantities: standards, HS codes, data ids.
_CODES = re.compile(
    r"\b(?:GOST(?:\s?R)?|ISO|EN|ASTM|TU|TR\s?(?:CU|EAEU)|HS|EC|EU|No\.?|[A-Z]{2,4}-)[\s-]*\d[\d\s./:-]*", re.IGNORECASE
)
# A figure, optionally with a currency sign before it or a unit written straight after it ("25kg").
_QUANTITY = re.compile(
    r"(?<![\w.,/-])([$€£₽]\s?)?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)([a-zA-Zµ°%]+)?(?![\w/-])"
)
# Money and physical units: a figure carrying one is a quantity, however small.
_UNIT = re.compile(
    r"(?:%|percent|usd|eur|rub|amd|gel|kzt|dollars?|euros?|roubles?|rubles?|drams?|"
    r"t|tonnes?|tons?|kg|g|mg|µg|ug|l|litres?|liters?|ml|m3|m|mm|cm|µm|um|microns?|°c|c|ppm|ppb|mesh|kw|kwh|w)$",
    re.IGNORECASE,
)
_UNIT_AFTER = re.compile(r"\s*([a-zA-Zµ°%]+)")
FREE_COUNT = 10  # integers up to this are counts ("two tests", "3 suppliers") and need no citation


def lint(
    text: str,
    where: str,
    *,
    max_words: int,
    cited: Iterable[float | None] = (),
    banned_ids: Iterable[str] = (),
    hedges: bool = True,
    quantities: bool = True,
) -> list[str]:
    """Problems with one text field, each starting with WORDING. Empty = fine."""
    problems: list[str] = []
    text = text or ""
    if not text.strip():
        return [f"{WORDING}{where} is empty"]
    if (n := len(text.split())) > max_words:
        problems.append(f"{WORDING}{where} has {n} words; keep it to {max_words}")
    if m := _VERDICT_WORDS.search(text):
        problems.append(
            f"{WORDING}{where} uses the verdict word {m.group(0)!r}; code sets the label, so state the finding only"
        )
    problems += id_problems(text, where, banned_ids)
    if hedges and (m := _HEDGES.search(text)):
        problems.append(f"{WORDING}{where} hedges with {m.group(0)!r}; state what the record shows, or leave it out")
    if _CYRILLIC.search(text):
        problems.append(f"{WORDING}{where} contains Cyrillic; write it in English (GOST, not ГОСТ)")
    if quantities:
        values = [v for v in cited if v is not None]
        stray = [q for q in _quantities(text) if not _matches(q, values)]
        if stray:
            problems.append(
                f"{WORDING}{where} states {stray}, which are not values of the numbers it cites; cite the "
                "number (`number_ids`) or leave the figure out"
            )
    return problems


def id_problems(text: str, where: str, banned_ids: Iterable[str] = ()) -> list[str]:
    """The internal-id check alone, for public texts with no word rule of their own (issue
    titles and details, screen evidence, the critic's opinion): ledger, issue, question and
    agent ids belong in the id lists and the agent log, never in text a reader sees."""
    ids = sorted(set(_INTERNAL_IDS.findall(text or "")))
    ids += sorted(a for a in set(banned_ids) if re.search(rf"\b{re.escape(a)}\b", text or ""))
    if not ids:
        return []
    return [
        f"{WORDING}{where} names {ids} in the text; cite issues and numbers in `issue_ids` and "
        "`number_ids` (or name the figure or finding itself), and speak of findings, not of agents"
    ]


def _quantities(text: str) -> list[str]:
    masked = _CODES.sub(" ", text)
    out = []
    for m in _QUANTITY.finditer(masked):
        currency, q, joined = m.groups()
        value = float(q.replace(",", ""))
        after = joined or ((u.group(1) if (u := _UNIT_AFTER.match(masked, m.end())) else ""))
        has_unit = bool(currency) or bool(_UNIT.match(after))
        if value.is_integer() and not has_unit and (value <= FREE_COUNT or 1900 <= value <= 2099):
            continue  # a small count or a year
        out.append(q)
    return out


def _matches(q: str, values: list[float]) -> bool:
    t = float(q.replace(",", ""))
    places = len(q.split(".", 1)[1]) if "." in q else 0
    return any(abs(v - t) <= 1e-9 * max(1.0, abs(v)) or round(v, places) == t for v in values)
