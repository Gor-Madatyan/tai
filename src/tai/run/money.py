"""The plan's money chain, worked out by code (bench 1512i).

The planners give the inputs as labelled numbers: `price_per_unit` and `cost_per_unit` in one
money unit (`USD/5 kg bag`), `sales_volume` (units sold per year or month, the demand the plan
assumes, not the line's capacity) and `capex` in the price's currency. Code checks that their units
fit together and works out the payback from them, so the payback can no longer rest on the whole
capacity sold, on a cost in another unit than the price, or on arithmetic nobody checked.

Units are compared after normalising: case, `per` for `/`, plural words (`bags` = `bag`). A volume
in a mass unit converts to a price per another mass unit (`t/year` against `RUB/kg`); a volume in
`bags/year` fits a price per `5 kg bag` (the same last word)."""

import re
from dataclasses import dataclass
from typing import Any

# Mass units in tonnes: a volume in t/year fits a price per kg.
_MASS = {"g": 1e-6, "gram": 1e-6, "kg": 1e-3, "kilogram": 1e-3, "t": 1.0, "tonne": 1.0, "ton": 1.0, "mt": 1.0}
# Periods a volume may be given per, as the number of such periods in a year.
_PERIODS = {"year": 1, "yr": 1, "y": 1, "a": 1, "annum": 1, "month": 12, "mo": 12, "week": 52, "wk": 52}
_PER = re.compile(r"\s+per\s+", re.IGNORECASE)


def _norm(text: str) -> str:
    return " ".join(_PER.sub("/", text.strip()).casefold().split())


def _singular(words: str) -> str:
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words.split())


@dataclass(frozen=True)
class MoneyUnit:
    currency: str  # "usd"
    per: str  # "5 kg bag", normalised and singular


def money_unit(unit: str) -> MoneyUnit | None:
    """`USD/5 kg bag` -> (usd, 5 kg bag); None when the unit is not money per something."""
    u = _norm(unit)
    if "/" not in u:
        return None
    currency, per = (x.strip() for x in u.split("/", 1))
    if not currency or not per or "/" in per:
        return None
    return MoneyUnit(currency, _singular(per))


# Currencies a price unit may start with, as `money_unit` gives them (`thousand USD` -> its last word).
_CURRENCIES = {
    "usd", "eur", "rub", "amd", "gel", "kzt", "gbp", "cny", "uah", "byn", "try", "inr", "aed", "chf", "jpy",
    "azn", "uzs", "kgs", "$", "€", "£", "₽", "֏", "¥", "dollar", "euro", "rouble", "ruble", "dram",
}


def is_price(unit: str) -> bool:
    """`RUB/pack`, `USD/100 g` -> True; `applications/pack`, `kWh/t`, `ratio` -> False."""
    mu = money_unit(unit)
    return mu is not None and _singular(mu.currency.split()[-1]) in _CURRENCIES


def currency(unit: str) -> str:
    """The currency of a money amount (`USD`, `thousand USD` stays as it is)."""
    return _norm(unit)


@dataclass(frozen=True)
class VolumeUnit:
    per: str  # what is counted, normalised and singular ("bag", "t")
    per_year: int  # periods per year


def volume_unit(unit: str) -> VolumeUnit | None:
    """`bags/year` -> (bag, 1); `t per month` -> (t, 12); None when it is no amount per year,
    month or week (a day needs the working days, which the volume must state itself)."""
    u = _norm(unit)
    if "/" not in u:
        return None
    what, period = (x.strip() for x in u.rsplit("/", 1))
    if not what or period not in _PERIODS:
        return None
    return VolumeUnit(_singular(what), _PERIODS[period])


def same_thing(a: str, b: str) -> bool:
    """Two counted units are the same: equal, or with the same last word (`5 kg bag`, `bag`)."""
    return a == b or a.split()[-1] == b.split()[-1]


def units_per_price_unit(volume_per: str, price_per: str) -> float | None:
    """How many price units one volume unit is: 1 for the same thing, 1000 for t against kg,
    None when they do not convert."""
    if same_thing(volume_per, price_per):
        return 1.0
    if volume_per in _MASS and price_per in _MASS:
        return _MASS[volume_per] / _MASS[price_per]
    return None


# Plan fields of the money chain, in the order a reader checks them.
MONEY_CHAIN = ("price_per_unit", "cost_per_unit", "sales_volume", "capex")


def unit_problems(numbers: dict[str, dict[str, Any] | None]) -> dict[str, str]:
    """Field -> what is wrong with its unit, for the money-chain fields given (plan field -> its
    number, a dict with `unit` and `kind`; None or a `missing` number is not checked). Each problem
    is reported on the later field of a pair, against the earlier one (the price first)."""
    have = {f: n for f, n in numbers.items() if n is not None and n.get("kind") != "missing"}
    out: dict[str, str] = {}
    price = have.get("price_per_unit")
    pu = money_unit(price["unit"]) if price else None
    if price and pu is None:
        out["price_per_unit"] = (
            f"the price is in {price['unit']!r}; give it as money per unit sold, e.g. 'USD/5 kg bag' or 'RUB/kg'"
        )
    cost = have.get("cost_per_unit")
    if cost:
        cu = money_unit(cost["unit"])
        if cu is None:
            out["cost_per_unit"] = f"the cost is in {cost['unit']!r}; give it as money per unit sold, in the price's unit"
        elif pu and (cu.currency != pu.currency or not same_thing(cu.per, pu.per)):
            out["cost_per_unit"] = (
                f"the cost is in {cost['unit']!r} but the price is in {price['unit']!r}; give both per the same "  # type: ignore[index]
                "unit and in the same currency, so that the margin is their difference"
            )
    volume = have.get("sales_volume")
    if volume:
        vu = volume_unit(volume["unit"])
        if vu is None:
            out["sales_volume"] = (
                f"the sales volume is in {volume['unit']!r}; give the units sold per year (or month), "
                "counted in the price's unit, e.g. 'bags/year' or 't/year'"
            )
        elif pu and units_per_price_unit(vu.per, pu.per) is None:
            out["sales_volume"] = (
                f"the sales volume counts {vu.per!r} but the price is per {pu.per!r}; count the volume in the "
                f"unit the price is per (e.g. '{pu.per}/year')"
            )
    capex = have.get("capex")
    if capex and pu and currency(capex["unit"]) != pu.currency:
        out["capex"] = (
            f"CAPEX is in {capex['unit']!r} but the price is in {pu.currency.upper()}; give CAPEX in the price's "
            "currency (state any exchange rate in the explanation)"
        )
    return out


def payback(numbers: dict[str, dict[str, Any] | None]) -> dict[str, Any]:
    """The payback in months from the money chain: CAPEX / ((price - cost) x volume per year) x 12.
    A number object: an `inference` naming its inputs, or `missing` saying which input is lacking
    or that the margin is not positive. `numbers`: plan field -> its number (with `id`)."""
    label = "Payback of the investment"
    lacking = [f for f in MONEY_CHAIN if (n := numbers.get(f)) is None or n.get("value") is None]
    if lacking:
        names = ", ".join(f.replace("_", " ") for f in lacking)
        return _missing(label, f"the plan lacks a figure for: {names}; code works the payback out once each is given")
    if problems := unit_problems(numbers):
        return _missing(label, "the plan's money figures do not fit together: " + "; ".join(problems.values()))
    price, cost, volume, capex = (numbers[f] for f in MONEY_CHAIN)  # type: ignore[misc]
    pu, vu = money_unit(price["unit"]), volume_unit(volume["unit"])
    assert pu is not None and vu is not None
    factor = units_per_price_unit(vu.per, pu.per)
    assert factor is not None
    sold = volume["value"] * vu.per_year * factor  # price units sold per year
    margin = price["value"] - cost["value"]
    yearly = margin * sold
    if yearly <= 0:
        return _missing(
            label,
            f"the price ({_fmt(price)}) is not above the full cost ({_fmt(cost)}), so the line does not pay back at "
            "these figures; a higher price or a lower cost would",
        )
    months = round(capex["value"] / yearly * 12, 1)
    cur = pu.currency.upper()
    how = (
        f"CAPEX {_g(capex['value'])} {cur} / ((price {_g(price['value'])} - full cost {_g(cost['value'])}) {cur} per "
        f"{pu.per} x {_g(sold)} sold a year) x 12 = {_g(months)} months, before tax and financing. "
        f"Worked out by code from the plan's price, cost, sales volume and CAPEX."
    )
    source = ", ".join(numbers[f]["id"] for f in MONEY_CHAIN)  # type: ignore[index]
    return {"label": label, "value": months, "unit": "months", "kind": "inference", "source": source, "how": how}


def _missing(label: str, why: str) -> dict[str, Any]:
    return {"label": label, "value": None, "unit": "months", "kind": "missing", "source": "none", "what_would_resolve_it": why}


def _g(x: float) -> str:
    return f"{x:,.2f}".rstrip("0").rstrip(".") if x != int(x) else f"{int(x):,}"


def _fmt(n: dict[str, Any]) -> str:
    return f"{_g(n['value'])} {n['unit']}"
