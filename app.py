"""BullBearBrief: explore and compare financial data from SEC filings."""

import json
import re
from functools import lru_cache
from pathlib import Path

import streamlit as st

DATA_DIR = Path(__file__).resolve().parent / "data"
SECTION_NAMES = {"mda": "Item 7, MD&A", "risk_factors": "Item 1A, Risk Factors"}
USD_BILLION = 1e9
PERCENT_POINT = 0.01
COMPARISON_METRICS = {
    "Revenue": ("revenue", "current", USD_BILLION, "USD billions"),
    "Revenue growth": ("revenue", "yoy_growth", PERCENT_POINT, "%"),
    "Operating income": ("operating_income", "current", USD_BILLION, "USD billions"),
    "Operating margin": (None, "operating_margin", PERCENT_POINT, "%"),
    "Net income": ("net_income", "current", USD_BILLION, "USD billions"),
    "Net income growth": ("net_income", "yoy_growth", PERCENT_POINT, "%"),
}


@lru_cache(maxsize=32)
def read_json(path, modified_ns, size):
    """Cache parsed data, with a new cache entry whenever the file changes."""
    return json.loads(path.read_text(encoding="utf-8"))


def load(name):
    path = DATA_DIR / name
    stat = path.stat()
    return read_json(path, stat.st_mtime_ns, stat.st_size)


def load_analysis(ticker, filing):
    try:
        analysis = load(f"{ticker}_analysis.json")
    except FileNotFoundError:
        return None
    if filing["accession_number"] != analysis["accession_number"]:
        st.warning(f"{ticker}'s written brief is for a different filing and is temporarily unavailable.")
        return None
    return analysis


def available_tickers():
    return sorted(
        path.stem for path in DATA_DIR.glob("*.json")
        if re.fullmatch(r"[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*", path.stem)
    )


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
    if None in (oi["current"], oi["prior"]) or not revenue["current"] or not revenue["prior"]:
        return None
    change = oi["current"] / revenue["current"] - oi["prior"] / revenue["prior"]
    return f"{change * 100:+.1f} pts YoY"


def show_evidence(evidence, filing):
    """Show a quote and recheck that it is in the section it cites."""
    section = " ".join(filing["sections"][evidence["section"]].split())
    with st.expander(f"Evidence: {SECTION_NAMES[evidence['section']]}"):
        st.markdown(f"> {safe(evidence['quote'])}")
        quote = " ".join(evidence["quote"].split())
        if quote and quote in section:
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
    filing = load(f"{ticker}.json")
    show_header(filing)

    metrics = filing["metrics"]
    cols = st.columns(4)
    cols[0].metric("Revenue", billions(metrics["revenue"]["current"]), yoy(metrics["revenue"]["yoy_growth"]))
    cols[1].metric("Operating income", billions(metrics["operating_income"]["current"]),
                   yoy(metrics["operating_income"]["yoy_growth"]))
    cols[2].metric("Operating margin", percent(filing["operating_margin"]), margin_change(metrics))
    cols[3].metric("Net income", billions(metrics["net_income"]["current"]),
                   yoy(metrics["net_income"]["yoy_growth"]))
    analysis = load_analysis(ticker, filing)
    if analysis is None:
        st.caption("Financials are available for this company. A written brief is pending.")
        return
    if "headline_note" in analysis:
        show_point(analysis["headline_note"], filing)

    section = st.radio("Explore the filing", ["Bull vs. Bear", "Ask the Filing", "1-pager"],
                       horizontal=True, key=f"section_{ticker}")
    if section == "Bull vs. Bear":
        bull, bear = st.columns(2)
        for column, side, heading in ((bull, "bull", "Bull case"), (bear, "bear", "Bear case")):
            with column:
                st.header(heading)
                for item in analysis[side]:
                    show_point(item, filing)

    elif section == "Ask the Filing":
        questions = {entry["question"]: entry for entry in analysis["qa"]}
        entry = questions[st.selectbox("Choose a question", list(questions))]
        st.write(safe(entry["answer"]))
        for evidence in entry["evidence"]:
            show_evidence(evidence, filing)
        st.caption("These answers were prepared in advance from Items 1A and 7.")

    else:
        for key, heading in (("drivers", "Key drivers"), ("risks", "Strategic risks"),
                             ("questions", "Questions for management")):
            st.subheader(heading)
            for column, item in zip(st.columns(3), analysis["brief"][key]):
                with column:
                    show_point(item, filing)


def comparison_value(filing, metric):
    concept, field, scale, unit = COMPARISON_METRICS[metric]
    raw = filing["metrics"][concept][field] if concept else filing[field]
    return raw, scale, unit


def show_comparison(tickers):
    defaults = [ticker for ticker in ("AAPL", "MSFT") if ticker in tickers]
    if len(defaults) < 2:
        defaults = tickers[:2]
    selected = st.multiselect("Companies to compare", tickers, default=defaults, max_selections=4)
    if len(selected) < 2:
        st.info("Choose at least two companies.")
        return

    filings = {ticker: load(f"{ticker}.json") for ticker in selected}
    metric = st.selectbox("Metric to chart", list(COMPARISON_METRICS))
    chart_rows = {"Company": [], "Value": []}
    for ticker, filing in filings.items():
        value, scale, unit = comparison_value(filing, metric)
        if value is not None:
            chart_rows["Company"].append(ticker)
            chart_rows["Value"].append(round(value / scale, 2))
    if chart_rows["Value"]:
        st.bar_chart(chart_rows, x="Company", y="Value", horizontal=True,
                     x_label="", y_label=f"{metric} ({unit})")
    else:
        st.info("This metric is unavailable for the selected companies.")

    table = {"Metric": ["Fiscal year end", *COMPARISON_METRICS]}
    for ticker, filing in filings.items():
        values = [filing["period_of_report"]]
        for name in COMPARISON_METRICS:
            raw, _, unit = comparison_value(filing, name)
            values.append(percent(raw) if unit == "%" else billions(raw))
        table[ticker] = values
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption("Compare the fiscal year-end dates above. Companies may report over different periods.")

    analyses = {ticker: load_analysis(ticker, filing) for ticker, filing in filings.items()}
    for ticker, analysis in analyses.items():
        if analysis and "headline_note" in analysis:
            st.markdown(f"**{ticker}**")
            show_point(analysis["headline_note"], filings[ticker])

    if st.checkbox("Show bull and bear cases"):
        for column, ticker in zip(st.columns(len(filings)), filings):
            with column:
                filing, analysis = filings[ticker], analyses[ticker]
                show_header(filing)
                if analysis is None:
                    st.caption("A written brief is pending.")
                else:
                    for side, heading in (("bull", "Bull case"), ("bear", "Bear case")):
                        st.markdown(f"### {heading}")
                        for item in analysis[side]:
                            show_point(item, filing)


st.set_page_config(page_title="BullBearBrief", layout="wide")
st.title("BullBearBrief")
st.caption("Explore and compare company financials from SEC 10-K filings.")

tickers = available_tickers()
if not tickers:
    st.info("No filings yet. Add a file such as AAPL.json to the data folder.")
    st.stop()

view = "One company"
if len(tickers) > 1:
    view = st.radio("View", ["One company", "Compare two"], horizontal=True)

if view == "One company":
    show_company(st.selectbox("Company", tickers, index=tickers.index("AAPL") if "AAPL" in tickers else 0))
else:
    show_comparison(tickers)

st.caption(
    "Figures come from SEC XBRL data. The written analysis is by Claude, from Items 1A and 7. "
    "A quote match does not prove the quote supports the point. Not investment advice."
)
