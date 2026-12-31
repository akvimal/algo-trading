"""A stock's fundamental score, 0-100, by fixed rules. Pure: app/providers/yahoo_fundamentals.py fetches the figures.

It says how the business measures up, NOT how likely a trade is to work. Change a weight or a threshold and SCALE_VERSION must
change too: scores saved under different scales are not comparable.

A figure that could not be read is left out and the rest rescaled; under MIN_COVERAGE of the 100 points there is no score.
"""

from typing import Optional

SCALE_VERSION = "v1"
MIN_COVERAGE = 70
# Yahoo's sector for banks and lenders (and insurers and brokers): these ratios do not describe them.
UNSCORED_SECTOR = "Financial Services"


def _growth(pct: Optional[float]) -> Optional[float]:
    if pct is None:
        return None
    return 5 if pct >= 10 else 2.5 if pct >= 0 else 0


def _band(value: Optional[float], bands: list[tuple[bool, float]]) -> Optional[float]:
    if value is None:
        return None
    return next((points for hit, points in bands if hit), 0)


def score(f: dict) -> dict:
    """`f` keys, any of which may be None: sales_growth_1y, sales_growth_3y, profit_growth_1y, profit_growth_3y (%), roce (%),
    margin_change (points), debt_to_equity, cfo_to_profit, pe, loss (bool), promoter_change_3y (points), pledge (%), sector.
    Returns {total, coverage, parts: {name: {points, weight, available, items: [{key, value, points, weight, rule}]}}, reason}."""
    roce, margin, de, cfo, pe = (f.get(k) for k in ("roce", "margin_change", "debt_to_equity", "cfo_to_profit", "pe"))
    if f.get("sector") == UNSCORED_SECTOR:
        return {"total": None, "coverage": 0, "parts": {}, "reason": "banks and lenders are not scored by these rules"}

    promoter, pledge = f.get("promoter_change_3y"), f.get("pledge")
    growth_rule = "10% or more = 5, 0 to 10% = 2.5, negative = 0"
    # (part, figure, weight, points or None, rule)
    items: list[tuple[str, str, float, Optional[float], str]] = [
        *[("growth", k, 5, _growth(f.get(k)), growth_rule) for k in ("sales_growth_1y", "sales_growth_3y", "profit_growth_1y", "profit_growth_3y")],
        ("profitability", "roce", 15, None if roce is None else _band(roce, [(roce >= 20, 15), (roce >= 15, 10), (roce >= 10, 5)]), "20%+ = 15, 15-20 = 10, 10-15 = 5, below = 0"),
        ("profitability", "margin_change", 5, None if margin is None else 5 if margin > 0.5 else 3 if margin >= -0.5 else 0, "up over 0.5 points = 5, flat = 3, down = 0"),
        ("balance_sheet", "debt_to_equity", 20, None if de is None else _band(de, [(de < 0, 0), (de <= 0.1, 20), (de <= 0.5, 17), (de <= 1, 10), (de <= 2, 4)]), "up to 0.1 = 20, 0.5 = 17, 1 = 10, 2 = 4, above = 0"),
        ("cash_quality", "cfo_to_profit", 15, None if cfo is None else _band(cfo, [(cfo >= 1, 15), (cfo >= 0.7, 10), (cfo >= 0.4, 5)]), "1 or more = 15, 0.7-1 = 10, 0.4-0.7 = 5, below = 0"),
        ("valuation", "pe", 15, 0 if f.get("loss") else None if pe is None else _band(pe, [(pe <= 15, 15), (pe <= 25, 10), (pe <= 40, 6), (True, 2)]), "up to 15 = 15, 25 = 10, 40 = 6, above = 2, loss = 0"),
        ("ownership", "promoter_change_3y", 5, None if promoter is None else 0 if promoter < -2 else 5, "fell over 2 points in 3 years = 0, else 5"),
        ("ownership", "pledge", 5, None if pledge is None else 0 if pledge > 10 else 5, "over 10% pledged = 0, else 5"),
    ]
    parts: dict[str, dict] = {}
    for name, key, weight, points, rule in items:
        part = parts.setdefault(name, {"points": 0.0, "weight": 0, "available": 0, "items": []})
        part["weight"] += weight
        part["items"].append({"key": key, "value": f.get(key), "points": points, "weight": weight, "rule": rule})
        if points is not None:
            part["available"] += weight
            part["points"] += points
    coverage = sum(p["available"] for p in parts.values())
    if coverage < MIN_COVERAGE:
        return {"total": None, "coverage": coverage, "parts": parts, "reason": f"only {coverage}% of the figures could be read"}
    total = round(sum(p["points"] for p in parts.values()) / coverage * 100, 1)
    return {"total": total, "coverage": coverage, "parts": parts, "reason": None}
