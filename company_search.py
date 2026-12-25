"""Download the SEC ticker directory once and search it locally."""

import argparse
import json
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

INDEX_URL = "https://www.sec.gov/files/company_tickers.json"
INDEX_PATH = Path(__file__).resolve().with_name("company_index.json")


def normalize(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def parse_index(payload):
    return tuple(
        (row["ticker"], row["title"], str(int(row["cik_str"])).zfill(10))
        for row in payload.values()
    )


def download_index(path=INDEX_PATH):
    identity = os.environ.get("EDGAR_IDENTITY", "").strip()
    if not identity:
        raise ValueError("EDGAR_IDENTITY is missing in this PowerShell session.")
    request = Request(INDEX_URL, headers={"User-Agent": identity, "Accept": "application/json"})
    with urlopen(request, timeout=15) as response:
        payload = json.load(response)
    if not parse_index(payload):
        raise ValueError("The SEC ticker directory was empty.")

    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(payload, handle, separators=(",", ":"))
        except (OSError, ValueError):
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    load_index.cache_clear()


@lru_cache(maxsize=1)
def load_index(path=INDEX_PATH):
    with path.open(encoding="utf-8") as handle:
        return parse_index(json.load(handle))


def search_companies(query, companies, limit=10):
    query = normalize(query)
    if not query:
        return []
    matches = []
    for ticker, name, cik in companies:
        symbol = normalize(ticker)
        title = normalize(name)
        if symbol == query:
            rank = 0
        elif title == query or title.startswith(query + " "):
            rank = 1
        elif symbol.startswith(query) or title.startswith(query):
            rank = 2
        elif len(query) >= 2 and query in title:
            rank = 3
        else:
            continue
        matches.append((rank, title, ticker, name, cik))
    matches.sort()
    return [(ticker, name, cik) for _, _, ticker, name, cik in matches[:limit]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="Company name or ticker")
    parser.add_argument("--refresh", action="store_true", help="Download a fresh SEC directory")
    args = parser.parse_args()
    try:
        if args.refresh or not INDEX_PATH.exists():
            download_index()
        matches = search_companies(args.query, load_index())
    except (URLError, OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        parser.exit(1, f"Company directory error: {exc}\n")
    if not matches:
        print("No matching companies.")
    for ticker, name, cik in matches:
        print(f"{ticker} | {name} | CIK {cik}")


if __name__ == "__main__":
    main()
