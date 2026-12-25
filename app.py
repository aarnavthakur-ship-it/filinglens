"""BullBearBrief: explore and compare financial data from SEC filings."""

import json
import os
import re
from collections import deque
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError

import streamlit as st

from company_search import load_index, search_companies
from sec_financials import fetch_financials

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
SEARCH, COMPARE, OVERVIEW = "Find a Company", "Compare Companies", "Company Overview"
HOME_ICON, SEARCH_ICON, COMPARE_ICON = ":material/home:", ":material/search:", ":material/bar_chart:"
KNOWN_NAMES = {
    "AAPL": "Apple",
    "COST": "Costco",
    "GOOGL": "Alphabet",
    "MSFT": "Microsoft",
    "NVDA": "NVIDIA",
}
HEADER = """
<style>
[data-testid="stMainBlockContainer"] { padding-top: 4.25rem; }
.bbb-header {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: .25rem 1.15rem;
    padding: .75rem clamp(.9rem, 2.5vw, 1.35rem);
    border-radius: .75rem;
    background: linear-gradient(115deg, #0b1b2c, #10433f);
    color: #f1fcfa;
}
.bbb-header h1 {
    color: inherit;
    margin: 0;
    padding: 0;
    font-size: clamp(1.4rem, 3vw, 1.85rem);
    letter-spacing: -.04em;
    line-height: 1.2;
}
.bbb-header p {
    color: #d9efec;
    margin: 0;
    font-size: .9rem;
    line-height: 1.4;
}
</style>
<header class="bbb-header">
  <h1>BullBearBrief</h1>
  <p>Find and compare SEC annual financials.</p>
</header>
"""
HOME_MASTHEAD = """
<style>
[data-testid="stMainBlockContainer"] { padding-top: 4.25rem; }
.bbb-masthead {
    position: relative;
    isolation: isolate;
    overflow: hidden;
    display: grid;
    align-items: center;
    min-height: clamp(11rem, 25vw, 18rem);
    padding: clamp(1.3rem, 5vw, 4rem);
    border: 1px solid #318980;
    border-radius: 1.15rem;
    background: linear-gradient(120deg, #0a2e34 5%, #0c6159 73%, #137b6e);
    color: #f3fffc;
}
.bbb-masthead h1 {
    position: relative;
    z-index: 1;
    margin: 0;
    padding: 0;
    color: inherit;
    font-size: clamp(1.9rem, 7vw, 5.7rem);
    font-weight: 760;
    line-height: 1;
    letter-spacing: -.065em;
    text-shadow: 0 2px 18px #082d31b3;
}
.bbb-masthead h1 span { color: #a2efdc; }
.bbb-grid {
    position: absolute;
    z-index: -1;
    inset: 0 0 0 25%;
    background-image: linear-gradient(#99edce26 1px, transparent 1px),
                      linear-gradient(90deg, #99edce26 1px, transparent 1px);
    background-size: 2rem 2rem;
    mask-image: linear-gradient(90deg, transparent, #000 65%);
}
.bbb-bars {
    position: absolute;
    z-index: -1;
    inset: 10% 6% 12% 56%;
    display: flex;
    align-items: end;
    gap: clamp(.45rem, 1.5vw, 1.1rem);
}
.bbb-bars span {
    flex: 1;
    height: var(--bar-height);
    border: 1px solid #bdfceb66;
    border-radius: .55rem .55rem .16rem .16rem;
    background: linear-gradient(#acf5db77, #62d9b826);
    transform-origin: bottom;
    transition: transform .48s cubic-bezier(.2, .75, .24, 1), background .48s;
}
.bbb-bars span:nth-child(1) { --bar-height: 24%; --hover-scale: 1.35; }
.bbb-bars span:nth-child(2) { --bar-height: 44%; --hover-scale: .84; }
.bbb-bars span:nth-child(3) { --bar-height: 31%; --hover-scale: 1.6; }
.bbb-bars span:nth-child(4) { --bar-height: 59%; --hover-scale: 1.17; }
.bbb-bars span:nth-child(5) { --bar-height: 49%; --hover-scale: 1.47; }
.bbb-bars span:nth-child(6) { --bar-height: 73%; --hover-scale: 1.16; }
.bbb-masthead::after {
    content: "";
    position: absolute;
    z-index: -1;
    inset: 0;
    background: radial-gradient(ellipse at 78% 20%, #6ff3c754, transparent 65%);
    opacity: .18;
    transition: opacity .48s;
}
@media (hover: hover) and (prefers-reduced-motion: no-preference) {
    .bbb-masthead:hover::after { opacity: .95; }
    .bbb-masthead:hover .bbb-bars span { transform: scaleY(var(--hover-scale)); }
}
@media (max-width: 640px) {
    .bbb-bars { inset-inline-start: 36%; opacity: .55; }
}
.st-key-home_actions button {
    min-height: 4.25rem;
    border-radius: .8rem;
    font-weight: 650;
}
.st-key-home_actions button p { font-size: 1.12rem; font-weight: inherit; }
</style>
<header class="bbb-masthead">
  <div class="bbb-grid" aria-hidden="true"></div>
  <div class="bbb-bars" aria-hidden="true">
    <span></span><span></span><span></span><span></span><span></span><span></span>
  </div>
  <h1>BullBear<span>Brief</span></h1>
</header>
"""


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


def company_label(ticker):
    return f"{KNOWN_NAMES[ticker]} · {ticker}" if ticker in KNOWN_NAMES else ticker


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
    st.caption(f"Fiscal year ended {filing['period_of_report']} · Filed {filing['filing_date']}")
    st.link_button("Open annual report on SEC.gov", filing["source_url"])


def show_financials(filing):
    show_header(filing)

    metrics = filing["metrics"]
    cols = st.columns(4)
    cols[0].metric("Revenue", billions(metrics["revenue"]["current"]),
                   yoy(metrics["revenue"]["yoy_growth"]), border=True,
                   help="Total reported sales during the fiscal year.")
    cols[1].metric("Operating income", billions(metrics["operating_income"]["current"]),
                   yoy(metrics["operating_income"]["yoy_growth"]), border=True,
                   help="Profit from operations before interest and taxes.")
    cols[2].metric("Operating margin", percent(filing["operating_margin"]), margin_change(metrics),
                   border=True, help="Operating income as a percentage of revenue.")
    cols[3].metric("Net income", billions(metrics["net_income"]["current"]),
                   yoy(metrics["net_income"]["yoy_growth"]), border=True,
                   help="Profit after expenses, interest, and taxes.")


def show_company(ticker):
    filing = load(f"{ticker}.json")
    show_financials(filing)
    analysis = load_analysis(ticker, filing)
    if analysis is None:
        st.caption("Written briefs are available for Apple and Microsoft.")
        return
    if "headline_note" in analysis:
        show_point(analysis["headline_note"], filing)

    sections = ["Bull and bear cases", "Filing Q&A", "One-page brief"]
    section = st.segmented_control("Research brief", sections, default=sections[0],
                                   required=True, key=f"section_{ticker}")
    if section == "Bull and bear cases":
        bull, bear = st.columns(2)
        for column, side, heading in ((bull, "bull", "Upside"), (bear, "bear", "Risks")):
            with column:
                st.subheader(heading)
                for item in analysis[side]:
                    show_point(item, filing)

    elif section == "Filing Q&A":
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


class SECSearchBusy(Exception):
    """The shared SEC request budget is temporarily unavailable."""


class SECSearchBudget:
    def __init__(self):
        self.lock = Lock()
        self.starts = deque()
        self.resume_at = 0
        self.blocked_until = 0

    def fetch(self, cik, allow_wait=False):
        if not self.lock.acquire(blocking=False):
            raise SECSearchBusy("Another SEC lookup is running. Try again in a moment.")
        try:
            now = monotonic()
            while self.starts and now - self.starts[0] >= 60:
                self.starts.popleft()
            if now < self.blocked_until or len(self.starts) >= 12:
                raise SECSearchBusy("SEC lookup is temporarily paused. Try again shortly.")
            delay = self.resume_at - now
            if delay > 0:
                if not allow_wait:
                    raise SECSearchBusy("SEC lookup is temporarily paused. Try again shortly.")
                sleep(delay)
                now = monotonic()
            self.starts.append(now)
            self.resume_at = now + 2
            try:
                return fetch_financials(cik, os.environ.get("EDGAR_IDENTITY"))
            except HTTPError as exc:
                if exc.code in (403, 429, 503):
                    self.blocked_until = monotonic() + 60
                raise
        finally:
            self.lock.release()


@st.cache_resource
def sec_search_budget():
    return SECSearchBudget()


@st.cache_data(ttl=24 * 60 * 60, max_entries=256, show_spinner=False)
def cached_sec_financials(cik, _allow_wait=False):
    return sec_search_budget().fetch(cik, allow_wait=_allow_wait)


def featured_ticker(ticker, cik, directory, tickers):
    if ticker in tickers:
        return ticker
    return next((symbol for symbol, _, filer in directory if cik and filer == cik and symbol in tickers), None)


def show_search():
    tickers = available_tickers()
    try:
        directory = load_index()
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        st.warning("The SEC company directory is temporarily unavailable.")
        return

    query = st.text_input(
        "Company name or ticker",
        value=st.session_state.get("last_search_query", ""),
        placeholder="e.g. Apple or AMD",
        max_chars=100,
        key="search_query_input",
    )
    previous_query = st.session_state.get("last_search_query")
    st.session_state["last_search_query"] = query
    if query != previous_query:
        st.session_state.pop("last_search_match", None)
    if not query.strip():
        st.caption("Enter a company name or stock ticker and press Enter to find its annual financials.")
        return
    matches = search_companies(query, directory)
    if not matches:
        st.info("No matches in the SEC company directory.")
        return

    if len(matches) == 1:
        match = matches[0]
    else:
        previous_match = st.session_state.get("last_search_match")
        index = matches.index(previous_match) if previous_match in matches else 0
        match = st.selectbox(
            "Matching companies", matches, index=index,
            format_func=lambda result: f"{result[0]} · {result[1]}",
        )
    st.session_state["last_search_match"] = match
    ticker, company, cik = match
    featured = featured_ticker(ticker, cik, directory, tickers)
    if featured:
        show_company(featured)
        return

    if len(matches) == 1 and st.session_state.get("sec_search_result", {}).get("cik") != cik:
        st.caption(f"{company} · {ticker}")
    if st.button("Get financials", type="primary"):
        st.session_state.pop("sec_search_result", None)
        if not os.environ.get("EDGAR_IDENTITY", "").strip():
            st.warning("Live SEC lookup is temporarily unavailable.")
            return
        try:
            with st.spinner("Loading annual financials…"):
                filing = cached_sec_financials(cik)
        except (SECSearchBusy, ValueError) as exc:
            st.info(str(exc))
        except (URLError, TimeoutError, OSError, KeyError, TypeError):
            st.warning("The SEC lookup could not finish. Try again shortly.")
        else:
            st.session_state["sec_search_result"] = filing

    filing = st.session_state.get("sec_search_result")
    if filing and filing["cik"] == cik:
        show_financials(filing)


def comparison_picker(slot, directory, default):
    query = st.text_input(
        f"Company {slot}", value=st.session_state.get(f"compare_query_{slot}", default),
        placeholder="Company name or ticker", max_chars=100, key=f"compare_input_{slot}",
        help="Enter a company name or ticker and press Enter.",
    )
    st.session_state[f"compare_query_{slot}"] = query
    if not query.strip():
        return None
    matches = search_companies(query, directory)
    if not matches:
        st.caption("No matching company.")
        return None
    exact = query.strip().upper().replace(".", "-")
    match = next((result for result in matches if result[0] == exact), None)
    if match is None:
        if len(matches) > 1:
            match = st.selectbox(
                f"Matches for company {slot}", matches,
                format_func=lambda row: f"{row[0]} · {KNOWN_NAMES.get(row[0], row[1])}",
                key=f"compare_match_{slot}",
            )
        else:
            match = matches[0]
    ticker, name, _ = match
    st.caption(f"{KNOWN_NAMES.get(ticker, name)} · {ticker}")
    return match


MOTION_CHART_HTML = """
<section class="comparison" aria-label="Interactive financial comparison">
  <div class="metric-list" role="group" aria-label="Chart metric"></div>
  <div class="chart-heading">
    <h3></h3>
    <span class="unit"></span>
  </div>
  <div class="company-rows" role="group" aria-label="Select a company to highlight"></div>
  <div class="chart-axis" aria-hidden="true"></div>
  <p class="chart-summary" aria-live="polite"></p>
</section>
"""

MOTION_CHART_CSS = """
.comparison {
    --muted: #b6c9d4;
    --border: #355262;
    box-sizing: border-box;
    padding: clamp(1rem, 3vw, 1.75rem);
    border: 1px solid var(--border);
    border-radius: 1.1rem;
    background: linear-gradient(135deg, #102332, #102d37);
    color: #f1fafb;
}
.metric-list, .chart-heading, .company-heading {
    display: flex;
    align-items: center;
    gap: .5rem;
}
.metric-list { flex-wrap: wrap; }
.comparison button {
    font: inherit;
    color: inherit;
    cursor: pointer;
}
.comparison button:focus-visible { outline: 2px solid #86ebd7; outline-offset: 3px; }
.metric-list button {
    background: #172f3d;
    border: 1px solid var(--border);
    border-radius: .65rem;
    padding: .48rem .74rem;
    font-size: .88rem;
    transition: background-color .18s, border-color .18s;
}
.metric-list button:hover { background: #214657; }
.metric-list button[aria-pressed="true"] {
    background: #a4ebdc;
    border-color: #a4ebdc;
    color: #102d37;
    font-weight: 650;
}
.chart-heading { flex-wrap: wrap; margin: 1.35rem 0 .62rem; }
.chart-heading h3 { color: inherit; font-size: 1.35rem; margin: 0; padding: 0; }
.unit, .company-date, .chart-axis, .chart-summary { color: var(--muted); }
.unit { margin-inline-start: auto; font-size: .83rem; }
.company-rows { display: grid; gap: .48rem; }
.company-row {
    display: grid;
    gap: .55rem;
    width: 100%;
    padding: .68rem .78rem;
    text-align: left;
    border: 1px solid transparent;
    border-radius: .65rem;
    background: #142e3b;
    transition: background-color .18s, border-color .18s;
}
.company-row:hover { background: #1b3a48; }
.company-row[aria-pressed="true"] { border-color: var(--bar-color); background: #1b3a48; }
.company-heading { justify-content: space-between; align-items: start; }
.company-name { display: block; font-size: .92rem; overflow-wrap: anywhere; }
.company-date { display: block; font-size: .78rem; margin-block-start: .12rem; }
.company-value { font-size: 1.04rem; font-weight: 700; white-space: nowrap; }
.bar-track { display: block; position: relative; height: .62rem; border-radius: .3rem; background: #264653; }
.bar, .zero-line { position: absolute; display: block; transition: left .34s ease, width .34s ease, opacity .18s; }
.bar { height: 100%; left: 0; width: 0; border-radius: .3rem; background: var(--bar-color); }
.zero-line { width: 1px; height: 100%; background: #91aaba; }
.comparison[data-focused="true"] .company-row[aria-pressed="false"] .bar { opacity: .46; }
.chart-axis { position: relative; margin: .38rem .78rem 0; height: 1.05rem; font-size: .75rem; }
.chart-axis span { position: absolute; white-space: nowrap; }
.axis-start { left: 0; }
.axis-zero { transform: translateX(-50%); }
.axis-end { right: 0; }
.chart-summary { margin: .75rem 0 0; font-size: .85rem; line-height: 1.45; }
@media (prefers-reduced-motion: reduce) {
    .comparison *, .comparison *::before, .comparison *::after { transition: none !important; }
}
"""

MOTION_CHART_JS = r"""
export default function ({ data, parentElement }) {
    const panel = parentElement.querySelector(".comparison");
    if (!panel || !data) return;

    const metricList = panel.querySelector(".metric-list");
    const rowGroup = panel.querySelector(".company-rows");
    const axis = panel.querySelector(".chart-axis");
    const summary = panel.querySelector(".chart-summary");
    const metricTitle = panel.querySelector("h3");
    const unit = panel.querySelector(".unit");
    const names = Object.keys(data.metrics);
    const signature = data.companies.map(company => company.ticker).join("|");
    const sameCompanies = signature === panel.dataset.companies;
    let active = sameCompanies && names.includes(panel.dataset.metric) ? panel.dataset.metric : names[0];
    let focused = sameCompanies ? panel.dataset.ticker || "" : "";
    panel.dataset.companies = signature;

    const colors = ["#70ded0", "#92b7ff", "#f3be79", "#dda9f2"];
    const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
    const dollars = new Intl.NumberFormat("en-US", {
        style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2
    });
    const format = (value, kind, difference = false) => {
        if (!Number.isFinite(value)) return "Unavailable";
        if (kind === "currency") return dollars.format(value);
        return number.format(value * 100) + (difference ? " percentage points" : "%");
    };
    const add = (parent, tag, className, text = "") => {
        const element = document.createElement(tag);
        element.className = className;
        element.textContent = text;
        parent.appendChild(element);
        return element;
    };
    const axisLimit = magnitude => {
        if (magnitude === 0) return 0;
        const factor = 10 ** Math.floor(Math.log10(magnitude));
        const normal = magnitude / factor;
        return ([1, 2, 2.5, 5, 10].find(step => step >= normal) || 10) * factor;
    };

    metricList.replaceChildren();
    rowGroup.replaceChildren();
    const controls = names.map(name => {
        const button = add(metricList, "button", "metric", name);
        button.type = "button";
        button.addEventListener("click", () => {
            active = name;
            render();
        });
        return button;
    });
    const rows = data.companies.map((company, index) => {
        const button = add(rowGroup, "button", "company-row");
        button.type = "button";
        button.style.setProperty("--bar-color", colors[index]);
        const header = add(button, "span", "company-heading");
        const details = add(header, "span", "company-details");
        add(details, "strong", "company-name", company.label);
        add(details, "span", "company-date", "FY ended " + company.period);
        const value = add(header, "span", "company-value");
        const track = add(button, "span", "bar-track");
        track.setAttribute("aria-hidden", "true");
        const bar = add(track, "span", "bar");
        const zero = add(track, "span", "zero-line");
        button.addEventListener("click", () => {
            focused = focused === company.ticker ? "" : company.ticker;
            render();
        });
        return { company, button, bar, zero, value };
    });

    function render() {
        panel.dataset.metric = active;
        panel.dataset.ticker = focused;
        panel.dataset.focused = Boolean(focused);
        const kind = data.metrics[active];
        metricTitle.textContent = active;
        unit.textContent = kind === "currency" ? "USD" : "Percent";
        controls.forEach((button, index) => button.setAttribute("aria-pressed", names[index] === active));
        const available = rows.map(row => row.company.values[active]).filter(Number.isFinite);
        const lowest = -axisLimit(Math.abs(Math.min(0, ...available)));
        const highest = axisLimit(Math.max(0, ...available)) || (lowest === 0 ? 1 : 0);
        const position = value => 100 * (value - lowest) / (highest - lowest);
        const zeroPosition = position(0);

        for (const { company, button, bar, zero, value } of rows) {
            const amount = company.values[active];
            value.textContent = format(amount, kind);
            button.setAttribute("aria-pressed", focused === company.ticker);
            const end = Number.isFinite(amount) ? position(amount) : zeroPosition;
            bar.style.left = Math.min(zeroPosition, end) + "%";
            bar.style.width = Math.abs(end - zeroPosition) + "%";
            zero.style.left = zeroPosition + "%";
        }

        axis.replaceChildren();
        if (available.length && available.some(value => value !== 0)) {
            add(axis, "span", "axis-start", format(lowest, kind));
            add(axis, "span", "axis-end", format(highest, kind));
            if (zeroPosition > 14 && zeroPosition < 86) {
                add(axis, "span", "axis-zero", format(0, kind)).style.left = zeroPosition + "%";
            }
        }

        const selected = rows.find(row => row.company.ticker === focused);
        if (selected) {
            summary.textContent = selected.company.label + " · " + active + " " +
                                  format(selected.company.values[active], kind);
        } else if (!available.length) {
            summary.textContent = "This metric is unavailable for the selected companies.";
        } else if (rows.length === 2 && available.length === 2) {
            const [a, b] = available;
            const leader = rows[a >= b ? 0 : 1].company.ticker;
            summary.textContent = a === b ? "Both companies report the same value." :
                leader + " is higher by " + format(Math.abs(a - b), kind, true) + ".";
        } else {
            summary.textContent = "Select a company row to highlight it.";
        }
    }

    render();
}
"""


@st.cache_resource
def animated_chart_component():
    return st.components.v2.component(
        "bullbearbrief_financial_chart",
        html=MOTION_CHART_HTML, css=MOTION_CHART_CSS, js=MOTION_CHART_JS,
    )


def comparison_chart(filings):
    metrics = {
        metric: "percent" if unit == "%" else "currency"
        for metric, (_, _, _, unit) in COMPARISON_METRICS.items()
    }
    companies = [
        {
            "ticker": ticker,
            "label": company_label(ticker) if ticker in KNOWN_NAMES else f"{filing['company']} · {ticker}",
            "period": filing["period_of_report"],
            "values": {name: comparison_value(filing, name)[0] for name in metrics},
        }
        for ticker, filing in filings.items()
    ]
    animated_chart_component()(data={"metrics": metrics, "companies": companies}, key="comparison_chart")


def show_comparison():
    tickers = available_tickers()
    try:
        directory = load_index()
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        directory = tuple((ticker, KNOWN_NAMES.get(ticker, ticker), "") for ticker in tickers)
        st.warning("The SEC directory is temporarily unavailable. Featured companies are still available.")

    defaults = [ticker for ticker in ("AAPL", "MSFT") if ticker in tickers]
    if len(defaults) < 2:
        defaults = (tickers + ["", ""])[:2]
    with st.container(border=True):
        left, right = st.columns(2)
        with left:
            first = comparison_picker(1, directory, defaults[0])
        with right:
            second = comparison_picker(2, directory, defaults[1])
        matches = [first, second]
        more = st.toggle("Add up to two more companies", value=st.session_state.get("last_compare_more", False))
        st.session_state["last_compare_more"] = more
        if more:
            left, right = st.columns(2)
            with left:
                matches.append(comparison_picker(3, directory, ""))
            with right:
                matches.append(comparison_picker(4, directory, ""))

    if first is None or second is None:
        return
    selected = [item for item in matches if item is not None]
    identifiers = {cik or ticker for ticker, _, cik in selected}
    if len(identifiers) != len(selected):
        st.info("Choose different companies. Two tickers for the same SEC filer share one set of financials.")
        return

    featured = {
        ticker: featured_ticker(ticker, cik, directory, tickers)
        for ticker, _, cik in selected
    }
    external = {ticker: cik for ticker, _, cik in selected if featured[ticker] is None}
    saved = st.session_state.get("live_comparison_filings", {})
    live = {cik: saved[cik] for cik in external.values() if cik in saved}
    if external and st.button("Load financials for comparison", type="primary"):
        if not os.environ.get("EDGAR_IDENTITY", "").strip():
            st.warning("Live SEC lookup is temporarily unavailable.")
        else:
            with st.spinner("Loading annual financials…"):
                for ticker, cik in external.items():
                    try:
                        live[cik] = cached_sec_financials(cik, _allow_wait=True)
                    except SECSearchBusy as exc:
                        st.info(f"{ticker}: {exc}")
                        break
                    except ValueError as exc:
                        st.info(f"{ticker}: {exc}")
                    except (URLError, OSError, KeyError, TypeError):
                        st.warning(f"{ticker}: The SEC lookup could not finish. Try again shortly.")
            st.session_state["live_comparison_filings"] = live

    filings = {}
    for ticker, _, cik in selected:
        if featured[ticker]:
            filings[ticker] = load(f"{featured[ticker]}.json")
        elif cik in live:
            filings[ticker] = live[cik]
    pending = [ticker for ticker in external if ticker not in filings]
    if pending:
        st.caption("Awaiting financials for " + ", ".join(pending) + ".")
    if len(filings) < 2:
        return

    comparison_chart(filings)

    table = {"Metric": ["Fiscal year end", *COMPARISON_METRICS]}
    for ticker, filing in filings.items():
        values = [filing["period_of_report"]]
        for name in COMPARISON_METRICS:
            raw, _, unit = comparison_value(filing, name)
            values.append(percent(raw) if unit == "%" else billions(raw))
        table[ticker] = values
    st.subheader("Financials at a glance")
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption("Companies may report over different fiscal years. Check the dates and filings before comparing.")
    with st.expander("Source filings"):
        for ticker, filing in filings.items():
            st.link_button(f"{ticker} annual report", filing["source_url"])

    analyses = {ticker: load_analysis(featured[ticker], filing) for ticker, filing in filings.items()
                if featured[ticker]}
    for ticker, analysis in analyses.items():
        if analysis and "headline_note" in analysis:
            st.markdown(f"**{ticker}**")
            show_point(analysis["headline_note"], filings[ticker])

    brief_tickers = [ticker for ticker, analysis in analyses.items() if analysis]
    if brief_tickers and st.toggle("Show bull and bear cases"):
        ticker = st.selectbox("Company brief", brief_tickers, format_func=company_label)
        with st.container(border=True):
            for column, side, heading in zip(st.columns(2), ("bull", "bear"), ("Upside", "Risks")):
                with column:
                    st.subheader(heading)
                    for item in analyses[ticker][side]:
                        show_point(item, filings[ticker])


def show_home():
    st.html(HOME_MASTHEAD)
    with st.container(key="home_actions"):
        find, compare = st.columns(2, gap="small")
        if find.button(SEARCH, icon=SEARCH_ICON, width="stretch", type="primary", key="home_find"):
            st.switch_page(search_page)
        if compare.button(COMPARE, icon=COMPARE_ICON, width="stretch", key="home_compare"):
            st.switch_page(compare_page)


def show_overview():
    tickers = available_tickers()
    st.header(OVERVIEW)
    if not tickers:
        st.info("No featured companies are available.")
        return
    st.caption("Choose a featured company to see its financials. Apple and Microsoft also have a research brief.")
    default_company = st.session_state.get("last_overview_company", "AAPL")
    ticker = st.selectbox("Featured company", tickers, format_func=company_label,
                          index=tickers.index(default_company) if default_company in tickers else 0)
    st.session_state["last_overview_company"] = ticker
    show_company(ticker)


st.set_page_config(page_title="BullBearBrief", layout="wide")
home_page = st.Page(show_home, title="Home", default=True, icon=HOME_ICON)
search_page = st.Page(show_search, title=SEARCH, url_path="find", icon=SEARCH_ICON)
compare_page = st.Page(show_comparison, title=COMPARE, url_path="compare", icon=COMPARE_ICON)
overview_page = st.Page(show_overview, title=OVERVIEW, url_path="overview", visibility="hidden")
page = st.navigation([home_page, search_page, compare_page, overview_page], position="top")

if page.url_path:
    st.html(HEADER)
page.run()

if page.url_path:
    st.divider()
    if page.url_path != overview_page.url_path and available_tickers():
        st.page_link(overview_page, label=OVERVIEW, help="Browse featured companies and research briefs.")
    st.caption(
        "Financials use SEC filing data. Claude prepared the Apple and Microsoft briefs from Items 1A and 7. "
        "Review each quote in context before relying on a claim. Not investment advice."
    )
