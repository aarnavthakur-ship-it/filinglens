"""FilingLens: show cached 10-K metrics and analysis, for one company or two."""

import json
from pathlib import Path

import streamlit as st

DATA_DIR = Path(__file__).resolve().parent / "data"
SECTION_NAMES = {"mda": "Item 7, MD&A", "risk_factors": "Item 1A, Risk Factors"}


def load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def load_company(ticker):
    filing, analysis = load(f"{ticker}.json"), load(f"{ticker}_analysis.json")
    if filing["accession_number"] != analysis["accession_number"]:
        st.error(f"The {ticker} analysis was written for a different filing. Update it first.")
        st.stop()
    return filing, analysis


def safe(text):
    """Stop Streamlit from reading dollar signs as math."""
    return text.replace("$", "\\$")


def billions(value):
    return "N/A" if value is None else f"${value / 1e9:,.1f}B"


def percent(value):
    return "N/A" if value is None else f"{value:.1%}"


def yoy(value):
    return None if value is None else f"{value:+.1%} YoY"


def margin_change(metrics):
    """Operating margin change in percentage points."""
    oi, revenue = metrics["operating_income"], metrics["revenue"]
    if None in (oi["current"], oi["prior"], revenue["current"], revenue["prior"]):
        return None
    change = oi["current"] / revenue["current"] - oi["prior"] / revenue["prior"]
    return f"{change * 100:+.1f} pts YoY"


def show_evidence(evidence, filing):
    """Show a quote and recheck that it is in the section it cites."""
    section = " ".join(filing["sections"][evidence["section"]].split())
    with st.expander(f"Evidence: {SECTION_NAMES[evidence['section']]}"):
        st.markdown(f"> {safe(evidence['quote'])}")
        if " ".join(evidence["quote"].split()) in section:
            st.caption("Quote found in this section of the filing.")
        else:
            st.error("Quote not found in this section. Do not rely on this point.")


def show_point(item, filing):
    with st.container(border=True):
        st.markdown(f"**{safe(item['title'])}**")
        st.write(safe(item["point"]))
        # Scorecard items hold one quote; other items hold a list
        for evidence in item.get("evidence", [item]):
            show_evidence(evidence, filing)


def show_header(filing):
    st.subheader(filing["company"])
    st.markdown(
        f"10-K for the period ending {filing['period_of_report']}, "
        f"filed {filing['filing_date']}. [Read it on SEC.gov]({filing['source_url']})"
    )


def show_company(ticker):
    filing, analysis = load_company(ticker)
    show_header(filing)

    metrics = filing["metrics"]
    cols = st.columns(4)
    cols[0].metric("Revenue", billions(metrics["revenue"]["current"]), yoy(metrics["revenue"]["yoy_growth"]))
    cols[1].metric("Operating income", billions(metrics["operating_income"]["current"]),
                   yoy(metrics["operating_income"]["yoy_growth"]))
    cols[2].metric("Operating margin", percent(filing["operating_margin"]), margin_change(metrics))
    cols[3].metric("Net income", billions(metrics["net_income"]["current"]),
                   yoy(metrics["net_income"]["yoy_growth"]))
    if "headline_note" in analysis:
        show_point(analysis["headline_note"], filing)

    scorecard, ask, brief = st.tabs(["Bull vs. Bear", "Ask the Filing", "1-pager"])

    with scorecard:
        bull, bear = st.columns(2)
        for column, side, heading in ((bull, "bull", "Bull case"), (bear, "bear", "Bear case")):
            with column:
                st.header(heading)
                for item in analysis[side]:
                    show_point(item, filing)

    with ask:
        questions = {entry["question"]: entry for entry in analysis["qa"]}
        entry = questions[st.selectbox("Choose a question", list(questions))]
        st.write(safe(entry["answer"]))
        for evidence in entry["evidence"]:
            show_evidence(evidence, filing)
        st.caption("These answers were prepared in advance from Items 1A and 7.")

    with brief:
        for key, heading in (("drivers", "Key drivers"), ("risks", "Strategic risks"),
                             ("questions", "Questions for management")):
            st.subheader(heading)
            for column, item in zip(st.columns(3), analysis["brief"][key]):
                with column:
                    show_point(item, filing)


def comparison_column(filing):
    metrics = filing["metrics"]
    return [
        filing["period_of_report"],
        billions(metrics["revenue"]["current"]),
        percent(metrics["revenue"]["yoy_growth"]),
        billions(metrics["operating_income"]["current"]),
        percent(filing["operating_margin"]),
        billions(metrics["net_income"]["current"]),
        percent(metrics["net_income"]["yoy_growth"]),
    ]


def show_comparison(tickers):
    left, right = st.columns(2)
    first = left.selectbox("First company", tickers, index=0)
    second = right.selectbox("Second company", tickers, index=1)
    if first == second:
        st.info("Choose two different companies.")
        return

    companies = {ticker: load_company(ticker) for ticker in (first, second)}
    table = {"Metric": ["Fiscal year end", "Revenue", "Revenue growth", "Operating income",
                        "Operating margin", "Net income", "Net income growth"]}
    for ticker, (filing, _) in companies.items():
        table[ticker] = comparison_column(filing)
    st.dataframe(table, hide_index=True)
    st.caption("Fiscal years end on different dates, so these are not identical 12-month periods.")

    for column, (filing, analysis) in zip(st.columns(2), companies.values()):
        with column:
            show_header(filing)
            if "headline_note" in analysis:
                show_point(analysis["headline_note"], filing)
            for side, heading in (("bull", "Bull case"), ("bear", "Bear case")):
                st.markdown(f"### {heading}")
                for item in analysis[side]:
                    show_point(item, filing)


st.set_page_config(page_title="FilingLens", layout="wide")
st.title("FilingLens")

tickers = sorted(p.name.replace("_analysis.json", "") for p in DATA_DIR.glob("*_analysis.json"))
if not tickers:
    st.info("No analyses yet. Add a file such as AAPL_analysis.json to the data folder.")
    st.stop()

view = "One company"
if len(tickers) > 1:
    view = st.radio("View", ["One company", "Compare two"], horizontal=True)

if view == "One company":
    show_company(st.selectbox("Company", tickers))
else:
    show_comparison(tickers)

st.caption(
    "Figures come from SEC XBRL data. The written analysis is by Claude, from Items 1A and 7. "
    "A quote match does not prove the quote supports the point. Not investment advice."
)