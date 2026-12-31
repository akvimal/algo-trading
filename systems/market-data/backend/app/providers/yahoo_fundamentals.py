"""The figures app/domain/fundamentals.py scores, read from Yahoo Finance (free, already used for price history). Yahoo has no
promoter-holding history and no pledge figure, so those stay None. Ratios only, so a company reporting in USD reads the same."""

from typing import Optional

import yfinance as yf


def _series(frame, *names) -> list[Optional[float]]:
    """One statement line, newest year first; NaN becomes None."""
    for name in names:
        if frame is not None and name in frame.index:
            return [None if v != v else float(v) for v in frame.loc[name].tolist()]
    return []


def _at(values: list, i: int) -> Optional[float]:
    return values[i] if i < len(values) else None


def _ratio(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else a / b


def _growth(values: list, years: int) -> Optional[float]:
    """Yearly growth in % over `years` (compounded). None when either end is missing or the starting figure is not positive."""
    new, old = _at(values, 0), _at(values, years)
    if new is None or old is None or old <= 0:
        return None
    if new <= 0:
        return -100.0
    return ((new / old) ** (1 / years) - 1) * 100


def from_statements(income, balance, cashflow, info: dict) -> dict:
    sales = _series(income, "Total Revenue", "Operating Revenue")
    profit = _series(income, "Net Income")
    operating = _series(income, "Operating Income", "EBIT")
    ebit = _series(income, "EBIT", "Operating Income")
    assets, current = _series(balance, "Total Assets"), _series(balance, "Current Liabilities")
    debt, equity = _series(balance, "Total Debt"), _series(balance, "Stockholders Equity")
    cfo = _series(cashflow, "Operating Cash Flow")

    employed = None if _at(assets, 0) is None or _at(current, 0) is None else assets[0] - current[0]
    roce = _ratio(_at(ebit, 0), employed)
    margin_now, margin_before = _ratio(_at(operating, 0), _at(sales, 0)), _ratio(_at(operating, 1), _at(sales, 1))
    latest_profit = _at(profit, 0)
    pe = info.get("trailingPE")
    years = [str(c)[:10] for c in income.columns] if income is not None else []
    lines = {"sales": sales, "operating_income": operating, "ebit": ebit, "net_profit": profit, "total_assets": assets,
             "current_liabilities": current, "debt": debt, "equity": equity, "operating_cash_flow": cfo}
    return {
        "currency": info.get("financialCurrency"),
        "industry": info.get("industry"),
        # The yearly figures the ratios come from, newest first, in `currency` units.
        "statements": {"years": years, **{k: v[: len(years)] for k, v in lines.items()}},
        "sector": info.get("sector"),
        "sales_growth_1y": _growth(sales, 1),
        "sales_growth_3y": _growth(sales, 3),
        "profit_growth_1y": _growth(profit, 1),
        "profit_growth_3y": _growth(profit, 3),
        "roce": None if roce is None else roce * 100,
        "margin_change": None if margin_now is None or margin_before is None else (margin_now - margin_before) * 100,
        "debt_to_equity": _ratio(_at(debt, 0), _at(equity, 0)),
        "cfo_to_profit": _ratio(_at(cfo, 0), latest_profit) if latest_profit and latest_profit > 0 else None,
        "pe": float(pe) if isinstance(pe, (int, float)) and pe > 0 else None,
        "loss": bool(pe is None and latest_profit is not None and latest_profit < 0),
        "promoter_change_3y": None,
        "pledge": None,
        "fiscal_year_end": str(income.columns[0])[:10] if income is not None and len(income.columns) else None,
    }


def fetch(symbol: str) -> dict:
    """Raises on a Yahoo failure or an empty answer, so the caller saves nothing and tries again another day."""
    ticker = yf.Ticker(f"{symbol}.NS")
    figures = from_statements(ticker.income_stmt, ticker.balance_sheet, ticker.cashflow, ticker.info or {})
    if figures["fiscal_year_end"] is None:
        raise RuntimeError(f"Yahoo has no statements for {symbol}")
    return figures
