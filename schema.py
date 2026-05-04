from pydantic import BaseModel
from typing import Optional


class FinancialMetric(BaseModel):
    value: Optional[float] = None
    unit: str = ""
    gaap: bool = True
    confidence: str = "not_found"  # "high" | "low" | "not_found"
    source_sentence: str = ""


class EarningsReport(BaseModel):
    ticker: str
    quarter: str
    revenue: FinancialMetric
    gross_profit: FinancialMetric
    operating_income: FinancialMetric
    net_income: FinancialMetric
    eps_diluted: FinancialMetric
    yoy_revenue_growth: FinancialMetric
    gross_margin_pct: FinancialMetric
    forward_guidance: FinancialMetric
