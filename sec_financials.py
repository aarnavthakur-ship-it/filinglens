"""Fetch a company's latest annual financials from SEC EDGAR."""

import argparse
import json
import os
import re
from datetime import date
from urllib.error import URLError
from urllib.request import Request, urlopen

from company_search import load_index

SEC_API = "https://data.sec.gov"
METRIC_TAGS = {
    "revenue": (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ),
    "operating_income": ("OperatingIncomeLoss",),
    "net_income": ("NetIncomeLoss",),
}


def sec_json(path, identity):
    request = Request(SEC_API + path, headers={"User-Agent": identity, "Accept": "application/json"})
    with urlopen(request, timeout=12) as response:
        return json.load(response)


def latest_annual(submissions):
    recent = submissions["filings"]["recent"]
    forms = zip(recent["form"], recent["reportDate"], recent["filingDate"],
                recent["accessionNumber"], strict=True)
    annual = sorted(
        ((date.fromisoformat(period), filed, accession)
         for form, period, filed, accession in forms if form == "10-K" and period),
        reverse=True,
    )
    if not annual:
        raise ValueError("No recent SEC Form 10-K is available for this company.")
    current, filing_date, accession = annual[0]
    prior = next((period for period, _, _ in annual if 335 <= (current - period).days <= 395), None)
    return current, prior, filing_date, accession


def annual_values(concepts, tag, accession, period):
    if period is None:
        return set()
    end = period.isoformat()
    facts = concepts.get(tag, {}).get("units", {}).get("USD", [])
    return {
        record["val"] for record in facts
        if record.get("accn") == accession and record.get("end") == end
        and record.get("start") and type(record.get("val")) in (int, float)
        and 335 <= (period - date.fromisoformat(record["start"])).days + 1 <= 395
    }


def metric_values(concepts, tags, accession, current, prior):
    for tag in tags:
        values = annual_values(concepts, tag, accession, current)
        if len(values) > 1:
            break
        if len(values) == 1:
            previous = annual_values(concepts, tag, accession, prior)
            return next(iter(values)), next(iter(previous)) if len(previous) == 1 else None
    return None, None


def growth(current, prior):
    return current / prior - 1 if current is not None and prior is not None and prior > 0 else None


def extract_financials(cik, submissions, company_facts, filing):
    current, prior, filing_date, accession = filing
    concepts = company_facts["facts"].get("us-gaap", {})
    metrics = {}
    for metric, tags in METRIC_TAGS.items():
        value, previous = metric_values(concepts, tags, accession, current, prior)
        metrics[metric] = {"current": value, "prior": previous, "yoy_growth": growth(value, previous)}
    if all(metric["current"] is None for metric in metrics.values()):
        raise ValueError("No supported USD financial metrics were found in the latest 10-K.")
    revenue = metrics["revenue"]["current"]
    operating_income = metrics["operating_income"]["current"]
    margin = operating_income / revenue if revenue and operating_income is not None else None
    archive = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
    return {
        "company": submissions["name"],
        "cik": cik,
        "accession_number": accession,
        "filing_date": filing_date,
        "period_of_report": current.isoformat(),
        "source_url": f"{archive}/{accession}-index.htm",
        "metrics": metrics,
        "operating_margin": margin,
    }


def fetch_financials(cik, identity):
    if not re.fullmatch(r"[0-9]{10}", cik) or not int(cik):
        raise ValueError("Expected a valid 10-digit SEC company ID.")
    if not identity or not identity.strip():
        raise ValueError("EDGAR_IDENTITY is missing in this PowerShell session.")
    submissions = sec_json(f"/submissions/CIK{cik}.json", identity)
    filing = latest_annual(submissions)
    company_facts = sec_json(f"/api/xbrl/companyfacts/CIK{cik}.json", identity)
    return extract_financials(cik, submissions, company_facts, filing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ticker", help="Exact company ticker")
    args = parser.parse_args()
    try:
        symbol = args.ticker.strip().upper().replace(".", "-")
        cik = next(cik for ticker, _, cik in load_index() if ticker == symbol)
        result = fetch_financials(cik, os.environ.get("EDGAR_IDENTITY"))
    except StopIteration:
        parser.exit(1, "Ticker not found. Check the result from your company lookup.\n")
    except (URLError, OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        parser.exit(1, f"SEC financials error: {exc}\n")

    print(f"{result['company']} | Fiscal year ended {result['period_of_report']}")
    for key, name in (("revenue", "Revenue"), ("operating_income", "Operating income"),
                      ("net_income", "Net income")):
        value = result["metrics"][key]["current"]
        print(f"{name}: " + (f"${value / 1e6:,.0f} million" if value is not None else "Unavailable"))
    margin = result["operating_margin"]
    print("Operating margin: " + (f"{margin:.1%}" if margin is not None else "Unavailable"))
    print(f"SEC filing: {result['source_url']}")


if __name__ == "__main__":
    main()
