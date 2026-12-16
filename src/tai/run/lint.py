"""Wording checks on the texts that go into verdict.json, plan.json and brief.md.

The label and the structure of the outputs come from code; the agents write only short findings,
actions and statements. These checks keep those texts plain and consistent with the label:

- no verdict words (valid, not valid, conditional, ...): code sets the label and its frame;
- no internal ids (ledger ids such as t003.n1, issue ids such as I5, question ids, agent ids):
  citations go in `issue_ids` and `number_ids`, never in the prose; no internal words ("in the
  pack", "data pack": the reader knows documents, not packs);
- no hedging (may, might, possibly, likely, ...): a finding is stated or left out;
- every quantity in the text is the value of a number the text cites (small counts up to 10,
  years and codes such as GOST 33487-2015 or EQ-0015 excepted; a figure with a unit or currency,
  such as "7 USD", "$7" or "25kg", is never a count). A figure the manager gives (the prompt or an
  attached file: the bag size, the budget) may be stated without a citation when it is written
  with its unit ("5 kg bag", "60,000 USD"): every reader knows it, and in bench 1512e five
  retries were "5 kg bag" written without the bag-size number;
- English only (no Cyrillic), and a word limit per field.

Every problem starts with WORDING, so the turn runner can tell wording problems from the others:
on the last attempt a reply whose only problems are wording problems is accepted, and the
problems are kept in `TurnRecord.warnings` (a chair turn that fails would fail the run).
Problems with the shape of the record that are just as harmless to accept once (an issue close to
one already raised, a data gap that cites no missing number) start with SOFT and are treated the
same way (`is_soft`).
"""

import re
from collections.abc import Iterable

WORDING = "wording: "
SOFT = "soft: "  # not a wording problem, but accepted on the last attempt like one


def is_soft(problem: str) -> bool:
    """A problem the turn runner accepts on the last attempt (kept in `TurnRecord.warnings`)."""
    return problem.startswith((WORDING, SOFT))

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
# The team's own word for the documents ("in the pack", "this data pack"); packaging ("a 1 kg pack")
# is not caught.
_INTERNAL_WORDS = re.compile(r"\b(?:data[\s-]pack|(?:in|from|of|within)\s+(?:the|this|our)\s+pack)\b", re.IGNORECASE)
# The team's procedure and its instructions, which leaked into issue texts (bench 15.12: "none must
# be invented", "the colour suitability pass asserts ..."): a reader wants the finding.
_PROCEDURE_WORDS = re.compile(
    r"\binvent(?:ed|ing)?\b|\b(?:suitability|screen(?:ing)?|constraint)\s+(?:pass(?:es)?|checks?)\b"
    r"|\bcolou?r\s+(?:suitability\s+)?pass\b"
    # The team's bookkeeping about a finding ("not treated as blocking on colour alone", bench 1512c).
    r"|\b(?:treated|counted|marked|classed|rated|recorded)\s+as\s+(?:an?\s+)?(?:blocking|minor|data[\s_]gap)\b"
    r"|\bnot\s+(?:a\s+)?blocking\b",
    re.IGNORECASE,
)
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
    given: Iterable[tuple[float, str]] = (),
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
    if hedges:
        problems += hedge_problems(text, where)
    if _CYRILLIC.search(text):
        problems.append(f"{WORDING}{where} contains Cyrillic; write it in English (GOST, not ГОСТ)")
    if quantities:
        problems += quantity_problems(text, where, cited, given)
    return problems


def quantity_problems(
    text: str, where: str, cited: Iterable[float | None], given: Iterable[tuple[float, str]] = ()
) -> list[str]:
    """Figures in `text` that are not values of the cited numbers, nor a manager's figure (`given`:
    value and unit) written with its unit."""
    values = [v for v in cited if v is not None]
    given = list(given)
    stray = [q for q, unit in _quantity_units(text or "")
             if not _matches(q, values) and not (unit and _matches(q, [v for v, u in given if _unit_key(u) == unit]))]
    if not stray:
        return []
    return [
        f"{WORDING}{where} states {stray}, which are not values of the numbers it cites; cite the "
        "number (`number_ids`) or leave the figure out"
    ]


def hedge_problems(text: str, where: str) -> list[str]:
    """Hedging (may, might, likely, ...): a finding is stated, or left out. A document's own
    hedge is reported as what the document says ("the document says activation can be needed")."""
    if m := _HEDGES.search(text or ""):
        return [f"{WORDING}{where} hedges with {m.group(0)!r}; state what the record shows, or leave it out"]
    return []


_AGENT_NOUN = r"(?:expert|agent|screener|specialist|reviewer|member)s?"


def names_id(text: str, an_id: str) -> bool:
    """Whether `text` names `an_id`. An id that is a plain English word (an agent called `market` or
    `regulation`) counts only when written as a name: in backticks, or followed by expert, agent,
    screener, ... (bench 1512d: five retries for the word "market" in market findings). Any other id
    (`raw_material`, `n1`) counts wherever it stands."""
    text = text or ""
    if re.fullmatch(r"[a-z]+", an_id):
        return bool(re.search(rf"`{an_id}`|\b{an_id}\s+{_AGENT_NOUN}\b", text, re.IGNORECASE))
    return bool(re.search(rf"\b{re.escape(an_id)}\b", text))


def id_problems(text: str, where: str, banned_ids: Iterable[str] = ()) -> list[str]:
    """The internal-id check alone, for public texts with no word rule of their own (issue
    titles and details, screen evidence, the critic's opinion): ledger, issue, question and
    agent ids belong in the id lists and the agent log, never in text a reader sees."""
    ids = sorted(set(_INTERNAL_IDS.findall(text or "")))
    ids += sorted(a for a in set(banned_ids) if names_id(text, a))
    problems = word_problems(text, where)
    if not ids:
        return problems
    return [
        f"{WORDING}{where} names {ids} in the text; cite issues and numbers in `issue_ids` and "
        "`number_ids` (or name the figure or finding itself), and speak of findings, not of agents"
    ] + problems


def word_problems(text: str, where: str) -> list[str]:
    """The team's internal words, and words about its procedure, in a text a reader sees."""
    problems = []
    if m := _INTERNAL_WORDS.search(text or ""):
        problems.append(f"{WORDING}{where} says {m.group(0)!r}, the team's own word; say 'the documents' or 'the data'")
    if m := _PROCEDURE_WORDS.search(text or ""):
        problems.append(
            f"{WORDING}{where} says {m.group(0)!r}, which is about how the team works; state what the "
            "documents show or lack, for a reader who never saw the checks or the instructions"
        )
    return problems


def _quantities(text: str) -> list[str]:
    return [q for q, _ in _quantity_units(text)]


def _quantity_units(text: str) -> list[tuple[str, str]]:
    """Each quantity in `text` with its unit as `_unit_key` spells it ('' when it has none)."""
    masked = _CODES.sub(" ", text)
    out = []
    for m in _QUANTITY.finditer(masked):
        currency, q, joined = m.groups()
        value = float(q.replace(",", ""))
        after = joined or ((u.group(1) if (u := _UNIT_AFTER.match(masked, m.end())) else ""))
        has_unit = bool(currency) or bool(_UNIT.match(after))
        if value.is_integer() and not has_unit and (value <= FREE_COUNT or 1900 <= value <= 2099):
            continue  # a small count or a year
        unit = _unit_key(currency.strip()) if currency else (_unit_key(after) if _UNIT.match(after) else "")
        out.append((q, unit))
    return out


_UNIT_NAMES = {"$": "usd", "dollar": "usd", "dollars": "usd", "€": "eur", "euro": "eur", "euros": "eur",
               "tonne": "t", "tonnes": "t", "ton": "t", "tons": "t", "percent": "%"}


def _unit_key(unit: str) -> str:
    """A unit's first word in one spelling: 'USD/5 kg bag' -> 'usd', 'tonnes' -> 't', '$' -> 'usd'."""
    m = re.match(r"\s*([$€£₽%]|[a-zA-Zµ°]+)", unit or "")
    word = m.group(1).casefold() if m else ""
    return _UNIT_NAMES.get(word, word)


def _matches(q: str, values: list[float]) -> bool:
    t = float(q.replace(",", ""))
    places = len(q.split(".", 1)[1]) if "." in q else 0
    return any(abs(v - t) <= 1e-9 * max(1.0, abs(v)) or round(v, places) == t for v in values)
