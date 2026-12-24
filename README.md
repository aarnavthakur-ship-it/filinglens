# FilingLens

**[Open the live app](https://filinglens-zrbdaej3raxcrk5j89n4f3.streamlit.app/)**

A dashboard that turns a company's latest SEC 10-K into an equity research brief. Currently covers Apple and Microsoft.

## Features
- Key financials pulled from SEC XBRL data
- Bull vs. Bear scorecard
- Prepared strategy questions with section references
- One-page consulting brief

## How it works
Python fetches the filing and calculates the metrics. Claude wrote the analysis in advance from Item 1A and Item 7. A script checks that every supporting quote appears in the section it cites. A match does not prove the quote supports the claim.

The code and analysis were developed with help from Claude.

Built by Aarnav Thakur, MIS, UT Austin McCombs. Not investment advice.
