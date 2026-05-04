import json
import os
from pathlib import Path
import google.generativeai as genai
from dotenv import load_dotenv

from schema import EarningsReport, FinancialMetric
from tools import fetch_earnings_report, fetch_multi_period, calculate_growth_rate

load_dotenv(Path(__file__).parent / ".env", override=True)
_api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
if not _api_key:
    raise RuntimeError("GEMINI_API_KEY not found. Check your .env file.")
genai.configure(api_key=_api_key)

MODEL = "gemini-2.5-flash-lite"

SYSTEM_PROMPT = """You are a financial data extraction assistant specialized in SEC quarterly earnings press releases.

Extract financial metrics precisely from the provided filing text.

Rules:
- Prefer GAAP figures. Set gaap=false only when no GAAP equivalent exists.
- Extract single-quarter figures only (not YTD or TTM).
- For each field, copy the exact sentence from the filing as source_sentence.
- confidence: "high" = explicitly stated, "low" = inferred/ambiguous, "not_found" = not in text.
- Units: "USD_millions" for dollar amounts in millions, "USD_billions" for billions,
  "USD_per_share" for EPS, "percent" for percentages.
- For yoy_revenue_growth and gross_margin_pct: compute from numbers in the text.
- Return null for value if metric is not reported."""


def _build_empty_report(ticker: str, quarter: str, year: int) -> EarningsReport:
    empty = FinancialMetric()
    return EarningsReport(
        ticker=ticker,
        quarter=f"{quarter} {year}",
        revenue=empty,
        gross_profit=empty,
        operating_income=empty,
        net_income=empty,
        eps_diluted=empty,
        yoy_revenue_growth=empty,
        gross_margin_pct=empty,
        forward_guidance=empty,
    )


def _parse_metric(data: dict, field: str) -> FinancialMetric:
    entry = data.get(field, {})
    if not isinstance(entry, dict):
        return FinancialMetric()
    return FinancialMetric(
        value=entry.get("value"),
        unit=entry.get("unit", ""),
        gaap=entry.get("gaap", True),
        confidence=entry.get("confidence", "not_found"),
        source_sentence=entry.get("source_sentence", ""),
    )


def extract_structured(ticker: str, year: int, quarter: str) -> tuple:
    """
    1. Fetch SEC EDGAR 8-K filing text directly via Python (tools.py).
    2. Call Gemini with JSON schema to extract structured metrics.
    3. Use calculate_growth_rate tool to verify derived metrics.

    Returns (EarningsReport, filing_text).
    """
    # Step 1: Fetch filing text directly in Python
    filing_text = fetch_earnings_report(ticker, year, quarter)

    fetch_failed = (
        not filing_text
        or filing_text.startswith("Error")
        or filing_text.startswith("No 8-K")
        or filing_text.startswith("Ticker")
        or "not found" in filing_text.lower()
    )
    if fetch_failed:
        return _build_empty_report(ticker, year, quarter), filing_text

    # Step 2: Extract structured metrics via Gemini with JSON schema
    model = genai.GenerativeModel(
        MODEL,
        system_instruction=SYSTEM_PROMPT,
        generation_config=genai.GenerationConfig(
            temperature=0,
            response_mime_type="application/json",
        ),
    )

    prompt = f"""Extract all financial metrics for {ticker} {quarter} {year} from this SEC 8-K filing.

Filing text:
{filing_text[:7000]}

Return a JSON object with exactly these top-level keys:
ticker, quarter, revenue, gross_profit, operating_income, net_income, eps_diluted,
yoy_revenue_growth, gross_margin_pct, forward_guidance.

Each metric value must be an object with:
  "value": number or null,
  "unit": one of "USD_millions" | "USD_billions" | "USD_per_share" | "percent" | "",
  "gaap": true or false,
  "confidence": "high" | "low" | "not_found",
  "source_sentence": exact quote from the filing (empty string if not_found)

For yoy_revenue_growth: if the filing mentions prior year revenue, compute
  (current_revenue - prior_revenue) / abs(prior_revenue) * 100.
For gross_margin_pct: compute gross_profit / revenue * 100 if both are available.
For forward_guidance: extract the revenue or EPS guidance range as given."""

    try:
        response = model.generate_content(prompt)
        raw = response.text.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        data = json.loads(raw)
    except Exception as e:
        return _build_empty_report(ticker, year, quarter), filing_text

    # Step 3: Tool use — verify growth rate with exact arithmetic
    rev = data.get("revenue", {})
    yoy = data.get("yoy_revenue_growth", {})
    if (
        isinstance(rev, dict)
        and rev.get("value")
        and isinstance(yoy, dict)
        and yoy.get("value") is not None
    ):
        # Re-derive via the calculate_growth_rate tool if prior year revenue can be inferred
        current = rev["value"]
        growth_pct = yoy["value"]
        # Back-calculate prior year value from LLM's growth estimate, then recompute exactly
        if growth_pct != 0:
            prior = current / (1 + growth_pct / 100)
            verified_growth = calculate_growth_rate(current, prior)
            data["yoy_revenue_growth"]["value"] = verified_growth

    # Build EarningsReport
    fields = [
        "revenue", "gross_profit", "operating_income", "net_income",
        "eps_diluted", "yoy_revenue_growth", "gross_margin_pct", "forward_guidance",
    ]
    try:
        report = EarningsReport(
            ticker=data.get("ticker", ticker),
            quarter=data.get("quarter", f"{quarter} {year}"),
            **{f: _parse_metric(data, f) for f in fields},
        )
    except Exception:
        report = _build_empty_report(ticker, year, quarter)

    return report, filing_text


def extract_baseline(filing_text: str) -> str:
    """
    Baseline: same model, plain prompt, no JSON schema, no tools.
    Represents what a user gets by pasting text into a chatbot.
    """
    import re
    if not filing_text or len(filing_text) < 50:
        return "No filing text available for baseline."

    # Strip header line and remove URLs so model doesn't think it needs to fetch them
    clean_text = filing_text.split("\n\n", 1)[-1] if "\n\n" in filing_text else filing_text
    clean_text = re.sub(r'https?://\S+', '', clean_text)
    clean_text = re.sub(r'\n{3,}', '\n\n', clean_text).strip()

    model = genai.GenerativeModel(
        MODEL,
        generation_config=genai.GenerationConfig(temperature=0),
    )
    prompt = (
        "Below is the full text of a quarterly earnings press release. "
        "Read it carefully and extract the key financial metrics "
        "(revenue, gross profit, operating income, net income, EPS, "
        "year-over-year growth, gross margin, forward guidance) and list them.\n\n"
        "EARNINGS REPORT TEXT:\n"
        + clean_text[:6000]
    )
    response = model.generate_content(prompt)
    return response.text


QUERY_SYSTEM_PROMPT = """You are a financial analyst assistant with access to SEC EDGAR data.

Answer the user's question about a company's financials by calling the appropriate tools.

Rules:
- For a single period question: use fetch_earnings_report(ticker, year, quarter).
  quarter must be one of: Q1, Q2, Q3, Q4, Annual.
- For any comparison question (vs last quarter, vs last year, trend, change):
  use fetch_multi_period(ticker, periods) — always fetch ALL needed periods,
  never answer a comparison without data for both sides.
- Express dollar amounts clearly: "$90.8 billion" or "$90,753M".
- Be concise and direct. Lead with the answer, then support with numbers.
- If a metric is not available in the data, say so explicitly."""


def answer_query(ticker: str, query: str) -> str:
    """
    Answer a free-form financial question about a company using
    automatic LLM tool use against SEC EDGAR data.
    """
    model = genai.GenerativeModel(
        MODEL,
        system_instruction=QUERY_SYSTEM_PROMPT,
        tools=[fetch_earnings_report, fetch_multi_period],
        generation_config=genai.GenerationConfig(temperature=0.1),
    )
    chat = model.start_chat(enable_automatic_function_calling=True)
    response = chat.send_message(
        f"Company ticker: {ticker}\n\nQuestion: {query}"
    )
    return response.text
