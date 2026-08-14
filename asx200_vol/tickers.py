"""ASX 200 constituent list: load from CSV, optionally refresh from Wikipedia."""
from __future__ import annotations

import io
import csv

import config


def load_tickers() -> list[dict]:
    """Return [{'code','name','sector','yahoo'}] from the local constituent CSV."""
    with open(config.TICKER_FILE, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        code = (r.get("code") or "").strip().upper()
        if not code:
            continue
        out.append({
            "code": code,
            "name": (r.get("name") or "").strip(),
            "sector": (r.get("sector") or "").strip(),
            "yahoo": f"{code}.AX",
        })
    return out


def refresh_from_wikipedia() -> int:
    """Rewrite the constituent CSV from the Wikipedia S&P/ASX 200 table.

    Requires outbound access to en.wikipedia.org. Returns the number of
    constituents written. Leaves the existing file untouched on failure.
    """
    import requests
    import pandas as pd

    url = "https://en.wikipedia.org/wiki/S%26P/ASX_200"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    resp.raise_for_status()

    frame = None
    for table in pd.read_html(io.StringIO(resp.text)):
        cols = {str(c).strip().lower() for c in table.columns}
        if {"code", "company"} & cols and len(table) > 100:
            frame = table
            break
    if frame is None:
        raise RuntimeError("Could not locate the constituents table on the page")

    frame.columns = [str(c).strip().lower() for c in frame.columns]
    code_col = next(c for c in frame.columns if "code" in c or "ticker" in c)
    name_col = next((c for c in frame.columns if "company" in c or "name" in c), None)
    sector_col = next((c for c in frame.columns if "sector" in c or "industry" in c), None)

    records = []
    for _, row in frame.iterrows():
        code = str(row[code_col]).strip().upper()
        if not code or code == "NAN":
            continue
        records.append({
            "code": code,
            "name": str(row[name_col]).strip() if name_col else "",
            "sector": str(row[sector_col]).strip() if sector_col else "",
        })

    with open(config.TICKER_FILE, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["code", "name", "sector"])
        writer.writeheader()
        writer.writerows(records)
    return len(records)


if __name__ == "__main__":
    print(f"Wrote {refresh_from_wikipedia()} constituents to {config.TICKER_FILE}")
