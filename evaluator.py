import json
from pathlib import Path
from typing import Optional
from schema import EarningsReport

_gt_path = Path(__file__).parent / "ground_truth.json"
_ground_truth: dict = json.loads(_gt_path.read_text(encoding="utf-8"))

EVALUATED_FIELDS = [
    "revenue", "gross_profit", "operating_income", "net_income",
    "eps_diluted", "yoy_revenue_growth", "gross_margin_pct",
]


def get_ground_truth_key(ticker: str, quarter: str, year: int) -> Optional[str]:
    key = f"{ticker.upper()}_{quarter.upper()}_{year}"
    return key if key in _ground_truth else None


def score_report(report: EarningsReport, ticker: str, quarter: str, year: int) -> dict:
    """
    Compare extracted EarningsReport against ground truth.

    Returns a dict with per-field results and summary statistics.
    """
    gt_key = get_ground_truth_key(ticker, quarter, year)
    if not gt_key:
        return {"available": False}

    gt = _ground_truth[gt_key]["fields"]
    rows = []
    exact_matches = 0
    tolerance_matches = 0
    hallucinations = 0
    evaluated = 0

    for field in EVALUATED_FIELDS:
        gt_entry = gt.get(field)
        extracted_metric = getattr(report, field, None)

        gt_value = gt_entry["value"] if gt_entry else None
        ext_value = extracted_metric.value if extracted_metric else None
        confidence = extracted_metric.confidence if extracted_metric else "not_found"
        source = extracted_metric.source_sentence if extracted_metric else ""

        exact = False
        tolerance = False
        hallucination = False

        if gt_value is not None:
            evaluated += 1
            if ext_value is not None:
                # Exact match (within floating point precision)
                if abs(ext_value - gt_value) < 0.005:
                    exact = True
                    exact_matches += 1
                # Tolerance match: within 1% of ground truth
                elif abs(ext_value - gt_value) / max(abs(gt_value), 1e-9) <= 0.01:
                    tolerance = True
                    tolerance_matches += 1
                else:
                    # Value returned but doesn't match → potential hallucination
                    hallucination = True
                    hallucinations += 1
            # If ext_value is None and gt_value exists → missed (not hallucination)

        rows.append({
            "field": field,
            "extracted": ext_value,
            "ground_truth": gt_value,
            "exact_match": exact,
            "tolerance_match": tolerance,
            "hallucination": hallucination,
            "confidence": confidence,
            "source": source[:120] if source else "",
        })

    correct = exact_matches + tolerance_matches
    accuracy_pct = round(correct / evaluated * 100, 1) if evaluated else 0.0

    return {
        "available": True,
        "gt_key": gt_key,
        "rows": rows,
        "summary": {
            "evaluated_fields": evaluated,
            "exact_matches": exact_matches,
            "tolerance_matches": tolerance_matches,
            "total_correct": correct,
            "hallucinations": hallucinations,
            "accuracy_pct": accuracy_pct,
        },
    }


def score_baseline(baseline_text: str, ticker: str, quarter: str, year: int) -> dict:
    """
    Heuristic evaluation of baseline output: count how many ground-truth
    values appear as substrings in the raw text (very approximate).
    """
    gt_key = get_ground_truth_key(ticker, quarter, year)
    if not gt_key:
        return {"available": False}

    gt = _ground_truth[gt_key]["fields"]
    found = 0
    total = 0
    for field in EVALUATED_FIELDS:
        gt_entry = gt.get(field)
        if not gt_entry:
            continue
        total += 1
        val = gt_entry["value"]
        # Check if the numeric value appears anywhere in the baseline text
        val_str = str(val)
        if val_str in baseline_text.replace(",", "").replace(" ", ""):
            found += 1

    return {
        "available": True,
        "approx_accuracy_pct": round(found / total * 100, 1) if total else 0.0,
        "note": "Baseline accuracy is approximate (substring match only).",
    }
