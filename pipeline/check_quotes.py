"""Confirm every quote in the scorecard appears in the section it cites."""

import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def normalize(text):
    """Ignore differences in spacing and line breaks only."""
    return " ".join(text.split())


def main():
    filing = load("AAPL.json")
    analysis = load("AAPL_analysis.json")

    if filing["accession_number"] != analysis["accession_number"]:
        raise SystemExit("The scorecard was written for a different filing.")

    # Collect every (label, evidence) pair in the analysis
    checks = []
    for side in ("bull", "bear"):
        checks += [(item["title"], item) for item in analysis[side]]
    for item in analysis["qa"]:
        checks += [(item["question"], ev) for ev in item["evidence"]]
    for group in analysis["brief"].values():
        for item in group:
            checks += [(item["title"], ev) for ev in item["evidence"]]

    failures = 0
    for label, evidence in checks:
        quote = normalize(evidence["quote"])
        section = normalize(filing["sections"][evidence["section"]])
        found = bool(quote) and quote in section
        failures += not found
        print(f"{'PASS' if found else 'FAIL'}  {label}")

    print(f"\n{len(checks) - failures} of {len(checks)} quotes found in the cited section.")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()