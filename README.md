# FinExtract — Structured Financial Metric Extractor

A Streamlit application that automatically extracts structured financial metrics from SEC EDGAR filings using the Gemini API, with a ground-truth evaluation suite for measuring accuracy against a prompt-only baseline.

## What it does

Given a stock ticker and quarter (e.g., `AAPL Q1 2024`), FinExtract:

1. **Fetches authoritative GAAP data** from the SEC EDGAR XBRL API — no PDF upload, no manual copy-paste
2. **Extracts structured metrics** (revenue, gross profit, operating income, net income, EPS, YoY growth, gross margin, forward guidance) as typed JSON validated by a Pydantic schema
3. **Verifies derived metrics** using an exact arithmetic tool call (`calculate_growth_rate`) rather than letting the LLM compute them
4. **Compares against a baseline** — the same model, same data, but no schema and no tools — showing what a user gets by pasting text into a chatbot
5. **Evaluates accuracy** against a pre-annotated ground truth test set with exact match, ±1% tolerance, and hallucination detection
6. **Answers natural-language questions** about company financials via an agentic query interface (e.g., "How did gross margin change from Q1 2023 to Q1 2024?")

## Course concepts demonstrated

| Concept | Where |
|---|---|
| **System prompts** | `extractor.py` — `SYSTEM_PROMPT` and `QUERY_SYSTEM_PROMPT` |
| **Structured outputs** | Pydantic `EarningsReport` schema, `response_mime_type="application/json"`, `temperature=0` |
| **Tool use** | `fetch_earnings_report` and `calculate_growth_rate` registered as Gemini tools |
| **Evaluation** | `evaluator.py` — exact match, ±1% tolerance, hallucination count, baseline delta |
| **Agentic query** | `answer_query()` with automatic function calling across multiple periods |

## Why not just upload the PDF to ChatGPT?

| | ChatGPT / chat interface | FinExtract |
|---|---|---|
| Data source | Manual PDF upload per report | Auto-fetches from **SEC EDGAR XBRL API** by ticker + quarter |
| Output format | Free-form text | Typed JSON validated by **Pydantic schema** |
| Derived metrics | LLM computes (error-prone) | **Tool call** to exact arithmetic function |
| Evaluation | None | **Ground truth test set**, field-level accuracy scores |
| Reproducibility | Varies per session | Fixed prompt, `temperature=0`, schema-enforced |
| Downstream use | Copy-paste required | **CSV export**, ready for spreadsheet or model |

## Setup

### Prerequisites
- Python 3.10+
- A [Google AI Studio](https://aistudio.google.com/) API key (free tier works)

### Installation

```bash
# Clone or download the repository
cd finextract

# Create a virtual environment (recommended)
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux

# Install dependencies
python -m pip install -r requirements.txt

# Add your API key
cp .env.example .env
# Edit .env and set: GEMINI_API_KEY=your_key_here
```

### Running the app

```bash
streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501) in your browser.

### Quick demo

1. **Extract tab** — enter `AAPL`, select `Q1`, select `2024`, click **Run Extraction**
2. **Evaluation tab** — enter `AAPL`, select `Q1`, select `2024`, click **Run Evaluation**
   - Ground truth is available for: AAPL, MSFT, AMZN, JNJ, WMT — Q1 or Q2 2024
3. **Ask a Question** (bottom of Extract tab) — try: _"How did gross margin change from Q1 2023 to Q1 2024?"_

## Where a human should stay involved

FinExtract automates data retrieval and structured extraction, but human judgment remains essential in several places:

**1. Forward guidance** — The XBRL API only contains reported GAAP figures; guidance is embedded in press release prose. The LLM extracts it as free text, which can be incomplete or misquoted. A human analyst should verify guidance quotes against the original filing before use in investment decisions.

**2. Non-GAAP adjustments** — Many companies report adjusted (non-GAAP) figures prominently. FinExtract preferentially extracts GAAP values; a human should confirm which figure is appropriate for the use case (e.g., comparing to analyst consensus, which often uses non-GAAP EPS).

**3. Restatements and special items** — SEC filings can contain restatements, one-time charges, or discontinued operations that distort period comparisons. The extraction pipeline has no awareness of these context flags; a human should flag anomalies before drawing conclusions.

**4. Low-confidence extractions** — Any field marked `low` or `not_found` confidence in the results table requires human verification. The system highlights these in yellow/gray precisely to draw attention to them.

**5. Ground truth scope** — The evaluation set covers 5 companies × 2 quarters. Accuracy on other tickers or periods is untested; a human should treat the accuracy metrics as indicative, not comprehensive.

## Known limitations

- **Forward guidance** is not in XBRL structured data; it is always marked `not_found` or extracted from prose (low reliability)
- **Annual reports** fetch from 10-K filings; some companies use fiscal years that do not align with calendar years
- The XBRL API returns the most recently filed value; amended filings may alter numbers after the initial fetch
- Rate limits: SEC EDGAR requests should not exceed 10/second; the app makes no more than a few requests per run

## File structure

```
finextract/
├── app.py              # Streamlit UI (3 tabs: Extract, Evaluation, About)
├── extractor.py        # Gemini API calls — structured extraction + baseline + agentic query
├── tools.py            # SEC EDGAR XBRL API fetch + calculate_growth_rate tool
├── schema.py           # Pydantic output schema (EarningsReport, FinancialMetric)
├── evaluator.py        # Evaluation scoring logic
├── ground_truth.json   # Pre-annotated ground truth for AAPL, MSFT, AMZN, JNJ, WMT
├── requirements.txt
├── .env.example        # API key template — copy to .env and fill in
└── README.md
```
