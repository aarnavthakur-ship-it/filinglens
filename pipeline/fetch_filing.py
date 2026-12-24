"""Milestone 1: pull Apple's latest 10-K from SEC EDGAR and cache it as JSON."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from edgar import Company, set_identity


TICKER = "MSFT"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# XBRL tags we accept for each metric, in order of preference
CONCEPTS = {
    "revenue": ["us-gaap_RevenueFromContractWithCustomerExcludingAssessedTax", "us-gaap_Revenues"],
    "gross_profit": ["us-gaap_GrossProfit"],
    "operating_expenses": ["us-gaap_OperatingExpenses"],
    "operating_income": ["us-gaap_OperatingIncomeLoss"],
    "net_income": ["us-gaap_NetIncomeLoss"],
}


def period_columns(df):
    """Date columns of the statement, newest first."""
    columns = [c for c in df.columns if re.match(r"\d{4}-\d{2}-\d{2}", str(c))]
    return sorted(columns, reverse=True)


def get_value(df, metric, column):
    """Return one company-wide value, or None. Never guess."""
    rows = df
    if "dimension" in rows.columns:  # drop product/segment breakdown rows
        rows = rows[~rows["dimension"].fillna(False).astype(bool)]

    tags = rows["concept"].astype(str).str.replace(":", "_", regex=False)
    for concept in CONCEPTS[metric]:
        values = rows.loc[tags == concept, column].dropna().unique()
        if len(values) == 1:
            return float(values[0])
        if len(values) > 1:
            print(f"WARNING: conflicting values for {metric}; leaving it empty")
            return None
    return None


def ratio(top, bottom):
    return None if top is None or not bottom else top / bottom


def growth(current, prior):
    if current is None or prior is None or prior <= 0:
        return None
    return current / prior - 1


def main():
    filing = Company(TICKER).get_filings(form="10-K", amendments=False).latest()
    tenk = filing.obj()
    df = filing.xbrl().statements.income_statement().to_dataframe()

    periods = period_columns(df)
    if len(periods) < 2:
        raise SystemExit(f"Expected 2+ periods. Columns found: {list(df.columns)}")
    current, prior = periods[0], periods[1]

    report_date = str(filing.period_of_report)
    if not str(current).startswith(report_date):
        raise SystemExit(f"Newest column {current} does not match report date {report_date}")

    metrics = {}
    for name in CONCEPTS:
        now, before = get_value(df, name, current), get_value(df, name, prior)
        metrics[name] = {"current": now, "prior": before, "yoy_growth": growth(now, before)}

    for name in ("revenue", "operating_income", "net_income"):
        if metrics[name]["current"] is None:
            raise SystemExit(f"Missing {name}. Nothing was saved.")

    # Accounting identity: gross profit - operating expenses = operating income
    gp, opex, oi = (metrics[k]["current"] for k in ("gross_profit", "operating_expenses", "operating_income"))
    if None not in (gp, opex, oi) and abs(gp - opex - oi) > 1_000_000:
        raise SystemExit("Operating income failed the reconciliation check. Nothing was saved.")

    sections = {
        "risk_factors": str(tenk.risk_factors or ""),
        "mda": str(tenk.management_discussion or ""),
    }
    for name, text in sections.items():
        if len(text) < 5000:
            raise SystemExit(f"{name} is only {len(text)} characters; extraction likely failed.")

    record = {
        "ticker": TICKER,
        "company": filing.company,
        "accession_number": filing.accession_no,
        "filing_date": str(filing.filing_date),
        "period_of_report": report_date,
        "source_url": filing.homepage_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "currency": "USD",
        "periods": {"current": str(current), "prior": str(prior)},
        "metrics": metrics,
        "operating_margin": ratio(metrics["operating_income"]["current"], metrics["revenue"]["current"]),
        "sections": sections,
    }

    DATA_DIR.mkdir(exist_ok=True)
    out_path = DATA_DIR / f"{TICKER}.json"
    out_path.write_text(json.dumps(record, indent=2), encoding="utf-8")

    print(f"\nSaved {out_path}")
    print(f"Filed {record['filing_date']}, period ending {report_date}")
    print("\n--- VERIFY THESE AGAINST SEC.GOV ---")
    print(f"Total net sales: ${metrics['revenue']['current'] / 1e6:,.0f} million")
    print(f"Net income:      ${metrics['net_income']['current'] / 1e6:,.0f} million")
    print(f"Filing page:     {record['source_url']}")
    print(f"\nOperating margin: {record['operating_margin']:.1%}")
    for name, text in sections.items():
        print(f"\n{name}: {len(text):,} characters. Starts with:\n{text[:200]}")


if __name__ == "__main__":
    main()
