"""Confirm every quote in each analysis appears in the section it cites."""

import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def normalize(text):
    """Ignore differences in spacing and line breaks only."""
    return " ".join(text.split())


def collect(analysis):
    """Return (label, evidence) pairs for every quote in one analysis."""
    checks = []
    for side in ("bull", "bear"):
        checks += [(item["title"], item) for item in analysis[side]]
    groups = [analysis["qa"], *analysis["brief"].values()]
    if "headline_note" in analysis:
        groups.append([analysis["headline_note"]])
    for group in groups:
        for item in group:
            label = item.get("title") or item.get("question")
            checks += [(label, ev) for ev in item["evidence"]]
    return checks


def main():
    total_failures = 0
    for path in sorted(DATA_DIR.glob("*_analysis.json")):
        ticker = path.name.replace("_analysis.json", "")
        filing, analysis = load(f"{ticker}.json"), load(path.name)
        if filing["accession_number"] != analysis["accession_number"]:
            raise SystemExit(f"{ticker}: the analysis was written for a different filing.")

        checks = collect(analysis)
        failures = 0
        for label, evidence in checks:
            quote = normalize(evidence["quote"])
            section = normalize(filing["sections"][evidence["section"]])
            if not quote or quote not in section:
                failures += 1
                print(f"FAIL  {ticker}: {label}")
        print(f"{ticker}: {len(checks) - failures} of {len(checks)} quotes found in the cited section.")
        total_failures += failures

    if total_failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()