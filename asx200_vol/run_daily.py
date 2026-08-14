#!/usr/bin/env python3
"""Daily ASX 200 252-day volatility screen.

Downloads daily OHLCV for every ASX 200 constituent, computes the 252-day
z-score of the close, flags anything at or below -1.5 sigma (long only, so the
upside tail is ignored), suppresses re-flags within 30 days, and writes an
Excel workbook plus a JSON payload for the Notion step.

    python run_daily.py                 # normal daily run
    python run_daily.py --charts all    # render a chart for every constituent
    python run_daily.py --dry-run       # compute but do not persist flag state
    python run_daily.py --synthetic     # offline self-test with generated prices
"""
from __future__ import annotations

import sys
import json
import argparse
import datetime as dt
from dataclasses import asdict
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config
from tickers import load_tickers
import pipeline
import excel_report


def sydney_today() -> dt.date:
    return dt.datetime.now(ZoneInfo(config.MARKET_TZ)).date()


def synthetic_frames(symbols: list[str], seed: int = 7) -> dict[str, pd.DataFrame]:
    """Deterministic fake OHLCV so the pipeline can be exercised without network."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=pd.Timestamp(sydney_today()), periods=520)
    frames = {}
    for i, sym in enumerate(symbols):
        drift = rng.normal(0.0002, 0.0004)
        rets = rng.normal(drift, 0.018, len(idx))
        if i % 9 == 0:  # push roughly every ninth name into the lower tail
            rets[-30:] -= 0.012
        close = 10 * np.exp(np.cumsum(rets))
        high = close * (1 + np.abs(rng.normal(0, 0.006, len(idx))))
        low = close * (1 - np.abs(rng.normal(0, 0.006, len(idx))))
        open_ = np.concatenate([[close[0]], close[:-1]])
        frames[sym] = pd.DataFrame({
            "Open": open_, "High": high, "Low": low, "Close": close,
            "Volume": rng.integers(1e5, 5e6, len(idx)).astype(float),
        }, index=idx)
    return frames


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--charts", choices=["flagged", "all", "none"], default="flagged",
                    help="which constituents get a rendered PNG chart (default: flagged)")
    ap.add_argument("--dry-run", action="store_true",
                    help="do not write flag state (cooldown tracking) to disk")
    ap.add_argument("--synthetic", action="store_true",
                    help="use generated prices instead of Yahoo (offline self-test)")
    ap.add_argument("--limit", type=int, default=0,
                    help="only process the first N constituents (debugging)")
    args = ap.parse_args()

    as_of = sydney_today()
    constituents = load_tickers()
    if args.limit:
        constituents = constituents[:args.limit]
    meta = {c["code"]: c for c in constituents}
    symbols = [c["yahoo"] for c in constituents]

    print(f"ASX 200 volatility screen — {as_of.isoformat()} ({len(symbols)} constituents)")

    if args.synthetic:
        print("Using synthetic prices (--synthetic)")
        frames = synthetic_frames(symbols)
    else:
        print("Downloading daily OHLCV from Yahoo Finance...")
        frames = pipeline.download_prices(symbols)

    if not frames:
        print("ERROR: no price data retrieved. Check outbound network access to "
              "query1.finance.yahoo.com / query2.finance.yahoo.com.", file=sys.stderr)
        return 2

    missing = sorted(set(symbols) - set(frames))
    if missing:
        print(f"WARNING: no data for {len(missing)} symbols: {', '.join(missing[:15])}"
              + (" ..." if len(missing) > 15 else ""))

    history = pipeline.load_history()
    before = json.dumps(history, sort_keys=True)
    rows, enriched = pipeline.evaluate(frames, meta, history, as_of)

    flagged = [r for r in rows if r.flagged]
    cooling = [r for r in rows if r.at_or_below and not r.flagged]
    print(f"At/below -1.5σ: {len(flagged) + len(cooling)}  "
          f"| new flags: {len(flagged)}  | suppressed by cooldown: {len(cooling)}")

    # Charts
    if args.charts == "all":
        targets = list(enriched)
    elif args.charts == "flagged":
        targets = [r.code for r in flagged]
    else:
        targets = []

    chart_paths: dict[str, str] = {}
    for code in targets:
        out = config.CHART_DIR / f"{code}.png"
        if pipeline.render_chart(code, meta.get(code, {}).get("name", ""), enriched[code], out):
            chart_paths[code] = str(out)
    print(f"Rendered {len(chart_paths)} charts -> {config.CHART_DIR}")

    xlsx = excel_report.build_workbook(rows, enriched, history, as_of, chart_paths)
    print(f"Excel written -> {xlsx}")

    payload = {
        "as_of": as_of.isoformat(),
        "generated_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "threshold": config.Z_THRESHOLD,
        "window": config.WINDOW,
        "cooldown_days": config.COOLDOWN_DAYS,
        "universe_size": len(symbols),
        "priced": len(frames),
        "missing": missing,
        "new_flags": [asdict(r) for r in flagged],
        "suppressed_by_cooldown": [
            {"code": r.code, "name": r.name, "z": r.z, "close": r.close,
             "suppressed_until": r.suppressed_until} for r in cooling
        ],
        "approaching": [
            {"code": r.code, "name": r.name, "z": r.z, "close": r.close}
            for r in rows if r.status == "approaching"
        ][:15],
        "chart_files": chart_paths,
        "excel_file": xlsx,
    }
    config.NOTION_PAYLOAD_FILE.write_text(json.dumps(payload, indent=2))
    print(f"Notion payload -> {config.NOTION_PAYLOAD_FILE}")

    if args.dry_run:
        print("--dry-run: flag state NOT persisted")
    elif json.dumps(history, sort_keys=True) != before:
        pipeline.save_history(history)
        print(f"Flag state updated -> {config.FLAG_HISTORY_FILE}")

    for r in flagged:
        print(f"  FLAG {r.code:6s} z={r.z:+.2f} close={r.close} ({r.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
