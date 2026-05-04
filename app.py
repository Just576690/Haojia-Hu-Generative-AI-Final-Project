import streamlit as st
import pandas as pd
from schema import EarningsReport, FinancialMetric
from extractor import extract_structured, extract_baseline, answer_query
from evaluator import score_report, score_baseline, get_ground_truth_key

st.set_page_config(page_title="FinExtract", page_icon="📊", layout="wide")

QUARTERS = ["Q1", "Q2", "Q3", "Q4", "Annual"]
YEARS = list(range(2022, 2026))

FIELD_LABELS = {
    "revenue": "Revenue",
    "gross_profit": "Gross Profit",
    "operating_income": "Operating Income",
    "net_income": "Net Income",
    "eps_diluted": "EPS (Diluted)",
    "yoy_revenue_growth": "YoY Revenue Growth",
    "gross_margin_pct": "Gross Margin %",
    "forward_guidance": "Forward Guidance",
}

EXTRACT_FIELDS = [
    "revenue", "gross_profit", "operating_income", "net_income",
    "eps_diluted", "yoy_revenue_growth", "gross_margin_pct", "forward_guidance",
]


def _metric_to_row(field: str, metric: FinancialMetric) -> dict:
    value_str = "—"
    if metric.value is not None:
        if metric.unit == "percent":
            value_str = f"{metric.value:+.1f}%"
        elif metric.unit == "USD_per_share":
            value_str = f"${metric.value:.2f}"
        elif metric.unit in ("USD_millions", "USD_billions"):
            value_str = f"${metric.value:,.0f}M"
        else:
            value_str = str(metric.value)

    gaap_label = "GAAP" if metric.gaap else "Non-GAAP"
    conf_color = {"high": "🟢", "low": "🟡", "not_found": "⚪"}.get(metric.confidence, "")
    return {
        "Metric": FIELD_LABELS.get(field, field),
        "Value": value_str,
        "Unit": metric.unit,
        "Type": gaap_label,
        "Confidence": f"{conf_color} {metric.confidence}",
        "Source Quote": metric.source_sentence[:100] + "…" if len(metric.source_sentence) > 100 else metric.source_sentence,
    }


def highlight_confidence(val):
    if "not_found" in str(val):
        return "background-color: #e8e8e8; color: #888"
    if "low" in str(val):
        return "background-color: #fff3cd"
    return ""


def render_sidebar_extract():
    st.title("FinExtract")
    st.caption("Structured financial data from SEC EDGAR filings")
    ticker = st.text_input("Stock Ticker", value="AAPL").upper().strip()
    quarter = st.selectbox("Quarter", QUARTERS, index=0)
    year = st.selectbox("Year", YEARS, index=2)
    run = st.button("Run Extraction", type="primary", use_container_width=True)
    st.divider()
    gt_key = get_ground_truth_key(ticker, quarter, year)
    if gt_key:
        st.success(f"Ground truth available for {ticker} {quarter} {year}")
    else:
        st.info("No ground truth for this ticker/quarter.")
    return ticker, quarter, year, run


def render_extract_tab():
    st.header("Financial Metric Extraction")

    with st.sidebar:
        ticker, quarter, year, run = render_sidebar_extract()

    if run:
        with st.spinner(f"Fetching SEC EDGAR data for {ticker} {quarter} {year}…"):
            report, filing_text = extract_structured(ticker, year, quarter)
        with st.spinner("Running baseline…"):
            baseline_text = extract_baseline(filing_text) if filing_text else "No filing text available."
        # Cache results in session state
        st.session_state["extract_report"] = report
        st.session_state["extract_filing_text"] = filing_text
        st.session_state["extract_baseline"] = baseline_text
        st.session_state["extract_label"] = f"{ticker} {quarter} {year}"

    report = st.session_state.get("extract_report")
    baseline_text = st.session_state.get("extract_baseline", "")
    label = st.session_state.get("extract_label", "")

    if report is None:
        st.info("Enter a ticker and quarter in the sidebar, then click **Run Extraction**.")
        return

    if label:
        st.caption(f"Showing results for: **{label}**")

    left, right = st.columns(2)

    with left:
        st.subheader("Structured Extraction (FinExtract)")
        rows = [_metric_to_row(f, getattr(report, f)) for f in EXTRACT_FIELDS]
        df = pd.DataFrame(rows)
        st.dataframe(
            df.style.map(highlight_confidence, subset=["Confidence"]),
            use_container_width=True,
            hide_index=True,
        )
        csv = df.to_csv(index=False).encode("utf-8")
        st.download_button("Download CSV", csv,
                           file_name=f"{label.replace(' ', '_')}_metrics.csv",
                           mime="text/csv")

    with right:
        st.subheader("Baseline Output (prompt-only, no schema)")
        st.caption("What a user gets by pasting the data into a chatbot.")
        st.text_area("baseline", baseline_text, height=450, label_visibility="collapsed")

    # --- Natural language query section ---
    st.divider()
    st.subheader("Ask a Question")
    st.caption(
        "Ask anything about this company's financials. "
        "The agent will automatically fetch the data it needs "
        "(including multiple periods for comparison questions)."
    )
    col_q, col_btn = st.columns([5, 1])
    with col_q:
        query_input = st.text_input(
            "query",
            placeholder="e.g. How did gross margin change from Q1 2023 to Q1 2024? What was annual revenue in 2023?",
            label_visibility="collapsed",
        )
    with col_btn:
        ask_btn = st.button("Ask", type="secondary", use_container_width=True)

    if ask_btn and query_input:
        with st.spinner("Agent is fetching data and reasoning…"):
            answer = answer_query(ticker, query_input)
        st.session_state["last_question"] = query_input
        st.session_state["last_answer"] = answer
        st.session_state["last_query_ticker"] = ticker

    if st.session_state.get("last_answer"):
        q_ticker = st.session_state.get("last_query_ticker", "")
        st.markdown(f"**Q ({q_ticker}): {st.session_state['last_question']}**")
        st.markdown(st.session_state["last_answer"])


def render_evaluation_tab():
    st.header("Evaluation Against Ground Truth")
    st.caption("Compare structured extraction vs baseline against annotated ground truth.")

    with st.sidebar:
        ticker = st.text_input("Ticker (eval)", value="AAPL").upper().strip()
        quarter = st.selectbox("Quarter (eval)", QUARTERS, key="eval_q")
        year = st.selectbox("Year (eval)", YEARS, index=2, key="eval_y")
        run_eval = st.button("Run Evaluation", type="primary", use_container_width=True)

    gt_key = get_ground_truth_key(ticker, quarter, year)
    if not gt_key:
        st.warning(
            f"No ground truth for **{ticker} {quarter} {year}**. "
            f"Available: AAPL, MSFT, AMZN, JNJ, WMT — Q1 or Q2 2024."
        )
        return

    if run_eval:
        with st.spinner("Extracting…"):
            report, filing_text = extract_structured(ticker, year, quarter)
        with st.spinner("Running baseline…"):
            baseline_text = extract_baseline(filing_text) if filing_text else ""
        st.session_state["eval_report"] = report
        st.session_state["eval_filing_text"] = filing_text
        st.session_state["eval_baseline"] = baseline_text
        st.session_state["eval_label"] = f"{ticker} {quarter} {year}"
        st.session_state["eval_ticker"] = ticker
        st.session_state["eval_quarter"] = quarter
        st.session_state["eval_year"] = year

    report = st.session_state.get("eval_report")
    if report is None:
        st.info("Click **Run Evaluation** in the sidebar to start.")
        return

    # Use cached eval parameters
    e_ticker = st.session_state.get("eval_ticker", ticker)
    e_quarter = st.session_state.get("eval_quarter", quarter)
    e_year = st.session_state.get("eval_year", year)
    baseline_text = st.session_state.get("eval_baseline", "")
    label = st.session_state.get("eval_label", "")

    if label:
        st.caption(f"Showing results for: **{label}**")

    structured_scores = score_report(report, e_ticker, e_quarter, e_year)
    baseline_scores = score_baseline(baseline_text, e_ticker, e_quarter, e_year)

    if not structured_scores.get("available"):
        st.error("Could not score.")
        return

    summary = structured_scores["summary"]
    b_acc = baseline_scores.get("approx_accuracy_pct", 0)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Structured Accuracy", f"{summary['accuracy_pct']}%")
    col2.metric("Baseline Accuracy (approx)", f"{b_acc}%")
    col3.metric("Improvement", f"+{summary['accuracy_pct'] - b_acc:.1f}pp")
    col4.metric("Hallucinations", summary["hallucinations"])

    st.divider()
    st.subheader("Field-Level Results")
    eval_rows = []
    for row in structured_scores["rows"]:
        status = ("✅ Exact" if row["exact_match"] else
                  "✅ ±1%" if row["tolerance_match"] else
                  "⚠️ Hallucination" if row["hallucination"] else "❌ Missed")
        eval_rows.append({
            "Field": FIELD_LABELS.get(row["field"], row["field"]),
            "Extracted": row["extracted"],
            "Ground Truth": row["ground_truth"],
            "Result": status,
            "Confidence": row["confidence"],
            "Source": row["source"][:80] + "…" if len(row["source"]) > 80 else row["source"],
        })
    st.dataframe(pd.DataFrame(eval_rows), use_container_width=True, hide_index=True)
    st.divider()
    st.caption(f"Baseline note: {baseline_scores.get('note', '')}")


def render_about_tab():
    st.header("About FinExtract")
    st.markdown("""
**FinExtract** is a structured financial metric extractor for quarterly earnings reports.

### Why not just upload the PDF to ChatGPT?

| | ChatGPT / chat interface | FinExtract |
|---|---|---|
| Data source | Manual PDF upload per report | Auto-fetches from **SEC EDGAR XBRL API** by ticker + quarter |
| Output format | Free-form text | Typed JSON validated by **Pydantic schema** |
| Processing | One report at a time, manually | Programmatic — can be run in batch |
| Derived metrics | LLM computes (error-prone) | **Tool call** to exact arithmetic function |
| Evaluation | None — no way to know if correct | **Ground truth test set**, field-level accuracy scores |
| Reproducibility | Varies per session | Fixed prompt, temperature=0, schema-enforced |
| Downstream use | Copy-paste required | **CSV export**, ready for spreadsheet / model |

### System architecture

```
User: ticker + quarter
       ↓
Python calls fetch_earnings_report(ticker, year, quarter)
       ↓ SEC EDGAR XBRL API → authoritative GAAP data
Gemini extracts structured JSON (temperature=0, schema-enforced)
       ↓
calculate_growth_rate(current, prior) → exact arithmetic tool
       ↓
Pydantic validation → Streamlit table + CSV download
```

### Course concepts demonstrated
- **System prompts & structured outputs** — JSON schema, Pydantic validation, temperature=0
- **Tool use** — SEC EDGAR XBRL API, deterministic growth rate calculation
- **Evaluation** — ground truth test set, exact + tolerance match, hallucination detection, baseline delta
""")


def main():
    tab1, tab2, tab3 = st.tabs(["📊 Extract", "🎯 Evaluation", "ℹ️ About"])
    with tab1:
        render_extract_tab()
    with tab2:
        render_evaluation_tab()
    with tab3:
        render_about_tab()


if __name__ == "__main__":
    main()
