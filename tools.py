import requests
import json
import re
from datetime import date
from typing import Optional

HEADERS = {"User-Agent": "FinExtract research@finextract.edu"}

QUARTER_END_MONTH = {"Q1": 3, "Q2": 6, "Q3": 9, "Q4": 12, "ANNUAL": None}

# GAAP concept name candidates per metric (in priority order)
METRIC_CONCEPTS = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
}

EPS_CONCEPTS = {
    "eps_diluted": ["EarningsPerShareDiluted"],
}

_ticker_to_cik: Optional[dict] = None


def _load_ticker_map() -> dict:
    global _ticker_to_cik
    if _ticker_to_cik is None:
        resp = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers=HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        _ticker_to_cik = {v["ticker"].upper(): str(v["cik_str"]) for v in data.values()}
    return _ticker_to_cik


def _get_cik(ticker: str) -> str:
    cik = _load_ticker_map().get(ticker.upper())
    if not cik:
        raise ValueError(f"Ticker '{ticker}' not found in SEC EDGAR.")
    return cik.zfill(10)


def _period_days(start_str: str, end_str: str) -> int:
    try:
        return (date.fromisoformat(end_str) - date.fromisoformat(start_str)).days
    except Exception:
        return 0


def _is_quarterly(start_str: str, end_str: str) -> bool:
    return 60 <= _period_days(start_str, end_str) <= 105


def _is_annual(start_str: str, end_str: str) -> bool:
    return 330 <= _period_days(start_str, end_str) <= 400


def _find_usd_value(entries: list, year: int, quarter: str) -> Optional[float]:
    is_annual = quarter.upper() == "ANNUAL"
    target_month = QUARTER_END_MONTH.get(quarter.upper())
    best = None
    for e in entries:
        if is_annual:
            if e.get("form") != "10-K":
                continue
        else:
            if e.get("form") not in ("10-Q", "8-K", "10-K"):
                continue
        end = e.get("end", "")
        start = e.get("start", "")
        if not end:
            continue
        try:
            end_y, end_m = int(end[:4]), int(end[5:7])
        except (ValueError, IndexError):
            continue
        if end_y != year:
            continue
        if is_annual:
            if start and _is_annual(start, end):
                best = e.get("val")
        else:
            if target_month and abs(end_m - target_month) <= 2:
                if start and _is_quarterly(start, end):
                    best = e.get("val")
    return best


def fetch_earnings_report(ticker: str, year: int, quarter: str) -> str:  # noqa: E302
    year = int(year)  # guard against float from LLM tool call
    """
    Fetch quarterly financial metrics from SEC EDGAR XBRL company facts API.
    Returns a structured text summary for LLM processing.
    """
    try:
        cik = _get_cik(ticker)
    except ValueError as e:
        return str(e)

    try:
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        facts = resp.json()
    except Exception as e:
        return f"Error fetching XBRL data: {e}"

    gaap = facts.get("facts", {}).get("us-gaap", {})
    company_name = facts.get("entityName", ticker)

    # Extract USD metrics
    results = {}
    for metric, concepts in METRIC_CONCEPTS.items():
        for concept in concepts:
            entries = gaap.get(concept, {}).get("units", {}).get("USD", [])
            val = _find_usd_value(entries, year, quarter)
            if val is not None:
                results[metric] = {"value": val / 1_000_000, "unit": "USD_millions", "concept": concept}
                break

    # Extract EPS (USD/shares unit)
    for metric, concepts in EPS_CONCEPTS.items():
        target_month = QUARTER_END_MONTH.get(quarter.upper(), 3)
        for concept in concepts:
            entries = gaap.get(concept, {}).get("units", {}).get("USD/shares", [])
            val = _find_usd_value(entries, year, quarter)
            if val is not None:
                results[metric] = {"value": val, "unit": "USD_per_share", "concept": concept}
                break

    # Look for prior-year same quarter for YoY growth
    prior_revenue = None
    for concept in METRIC_CONCEPTS["revenue"]:
        entries = gaap.get(concept, {}).get("units", {}).get("USD", [])
        val = _find_usd_value(entries, year - 1, quarter)
        if val is not None:
            prior_revenue = val / 1_000_000
            break

    if not results:
        return f"No XBRL quarterly data found for {ticker} {quarter} {year} on SEC EDGAR."

    # Format as readable text for LLM
    lines = [
        f"SEC EDGAR XBRL Financial Report: {company_name} ({ticker})",
        f"Period: {quarter} {year} (quarterly)",
        f"Source: SEC EDGAR XBRL Company Facts API (authoritative GAAP data)",
        "",
    ]
    label_map = {
        "revenue": "Total Revenue",
        "gross_profit": "Gross Profit",
        "operating_income": "Operating Income",
        "net_income": "Net Income",
        "eps_diluted": "EPS (Diluted)",
    }
    for key, label in label_map.items():
        if key in results:
            v = results[key]
            if v["unit"] == "USD_millions":
                lines.append(f"{label}: ${v['value']:,.0f}M (GAAP, {v['concept']})")
            else:
                lines.append(f"{label}: ${v['value']:.2f} per share (GAAP, {v['concept']})")
        else:
            lines.append(f"{label}: not reported")

    if prior_revenue is not None and "revenue" in results:
        curr = results["revenue"]["value"]
        growth = calculate_growth_rate(curr, prior_revenue)
        lines.append(f"Prior Year Same Quarter Revenue: ${prior_revenue:,.0f}M")
        lines.append(f"YoY Revenue Growth: {growth:+.1f}% (calculated)")

    if "revenue" in results and "gross_profit" in results:
        margin = results["gross_profit"]["value"] / results["revenue"]["value"] * 100
        lines.append(f"Gross Margin: {margin:.1f}% (calculated)")

    lines += [
        "",
        "Note: Forward guidance is not included in XBRL structured data.",
        "All figures are GAAP unless otherwise stated.",
    ]

    return "\n".join(lines)


def fetch_multi_period(ticker: str, periods: str) -> str:
    """
    Fetch financial data for multiple periods at once, for comparison queries.
    Use this when the user asks about trends, quarter-over-quarter or
    year-over-year changes across more than one period.

    ticker: stock ticker symbol, e.g. 'AAPL'
    periods: comma-separated list of periods, each formatted as 'Q1 2024',
             'Q2 2023', or 'Annual 2023'. Example: 'Q1 2024, Q1 2023'
    """
    sections = []
    for period_str in periods.split(","):
        period_str = period_str.strip()
        parts = period_str.split()
        if len(parts) != 2:
            sections.append(f"=== {period_str} ===\nCould not parse period.")
            continue
        quarter, year_str = parts[0], parts[1]
        try:
            year = int(year_str)
        except ValueError:
            sections.append(f"=== {period_str} ===\nInvalid year: {year_str}")
            continue
        result = fetch_earnings_report(ticker, year, quarter)
        sections.append(f"=== {period_str} ===\n{result}")
    return "\n\n".join(sections)


def calculate_growth_rate(current_value: float, prior_year_value: float) -> float:
    """Calculate year-over-year growth rate as a percentage."""
    if prior_year_value == 0:
        return 0.0
    return round((current_value - prior_year_value) / abs(prior_year_value) * 100, 2)
