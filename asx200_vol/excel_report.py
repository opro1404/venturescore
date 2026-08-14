"""Excel workbook builder for the daily ASX 200 volatility screen."""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict

import pandas as pd

import config

SUMMARY_COLS = [
    ("code", "Code", 9), ("name", "Company", 30), ("sector", "Sector", 22),
    ("date", "Date", 11), ("open", "Open", 9), ("high", "High", 9),
    ("low", "Low", 9), ("close", "Close", 9), ("volume", "Volume", 13),
    ("mean252", "252d Mean", 11), ("std252", "252d Std", 10),
    ("z", "Z (252d)", 10), ("band_minus_1_5", "-1.5σ Price", 12),
    ("pct_from_band", "% vs Band", 10), ("prev_z", "Prev Z", 9),
    ("at_or_below", "At/Below -1.5", 13), ("flagged", "Flagged Today", 13),
    ("suppressed_until", "Cooldown Until", 14), ("status", "Status", 24),
]


def build_workbook(rows, enriched, history, as_of: dt.date, chart_paths: dict[str, str]) -> str:
    """Write the workbook and return its path."""
    summary = pd.DataFrame([asdict(r) for r in rows])
    path = str(config.EXCEL_FILE)

    with pd.ExcelWriter(path, engine="xlsxwriter", datetime_format="yyyy-mm-dd") as xl:
        book = xl.book
        fmt_hdr = book.add_format({"bold": True, "bg_color": "#1f3d7a", "font_color": "white",
                                   "border": 1, "align": "center", "valign": "vcenter",
                                   "text_wrap": True})
        fmt_num = book.add_format({"num_format": "0.000"})
        fmt_price = book.add_format({"num_format": "0.0000"})
        fmt_int = book.add_format({"num_format": "#,##0"})
        fmt_flag = book.add_format({"bg_color": "#ffd6d6", "font_color": "#9b1c1c", "bold": True})

        # --- Summary (all constituents, most oversold first) -----------------
        _write_summary(xl, book, summary, fmt_hdr, fmt_num, fmt_price, fmt_int, fmt_flag)

        # --- Flags today ------------------------------------------------------
        flagged = summary[summary["flagged"] == True]  # noqa: E712
        _write_summary(xl, book, flagged, fmt_hdr, fmt_num, fmt_price, fmt_int, fmt_flag,
                       sheet="Flags Today")

        # --- Flag history -----------------------------------------------------
        hist_rows = []
        for code, entry in sorted(history.items()):
            for ev in entry.get("events", []):
                expiry = dt.date.fromisoformat(ev["date"]) + dt.timedelta(days=config.COOLDOWN_DAYS)
                hist_rows.append({
                    "Code": code, "Flag Date": ev["date"], "Z at Flag": ev.get("z"),
                    "Close at Flag": ev.get("close"), "Cooldown Until": expiry.isoformat(),
                    "Still In Cooldown": as_of < expiry,
                })
        hist_df = pd.DataFrame(hist_rows or [{"Code": "", "Flag Date": "", "Z at Flag": None,
                                              "Close at Flag": None, "Cooldown Until": "",
                                              "Still In Cooldown": False}])
        hist_df.sort_values(["Flag Date", "Code"], ascending=[False, True], inplace=True)
        hist_df.to_excel(xl, sheet_name="Flag History", index=False)
        sh = xl.sheets["Flag History"]
        for i, col in enumerate(hist_df.columns):
            sh.write(0, i, col, fmt_hdr)
            sh.set_column(i, i, 16)
        sh.freeze_panes(1, 0)

        # --- Z-score history (last 252 sessions, one column per ticker) -------
        z_wide = pd.DataFrame({c: e["Z"] for c, e in sorted(enriched.items())})
        z_wide = z_wide.tail(config.WINDOW).round(4)
        z_wide.index.name = "Date"
        z_wide.to_excel(xl, sheet_name="ZScore History")
        shz = xl.sheets["ZScore History"]
        shz.freeze_panes(1, 1)
        shz.set_column(0, 0, 12)
        shz.conditional_format(1, 1, len(z_wide), max(len(z_wide.columns), 1), {
            "type": "cell", "criteria": "<=", "value": config.Z_THRESHOLD, "format": fmt_flag,
        })

        # --- Close price history ---------------------------------------------
        px_wide = pd.DataFrame({c: e["Close"] for c, e in sorted(enriched.items())})
        px_wide = px_wide.tail(config.WINDOW).round(4)
        px_wide.index.name = "Date"
        px_wide.to_excel(xl, sheet_name="Close History")
        xl.sheets["Close History"].freeze_panes(1, 1)
        xl.sheets["Close History"].set_column(0, 0, 12)

        # --- Charts -----------------------------------------------------------
        chart_sheet = book.add_worksheet("Charts")
        chart_sheet.write(0, 0, f"252-day volatility charts — {as_of.isoformat()}", fmt_hdr)
        chart_sheet.set_column(0, 0, 4)
        row = 2
        for code, img in sorted(chart_paths.items()):
            chart_sheet.write(row, 0, code)
            chart_sheet.insert_image(row + 1, 0, img, {"x_scale": 0.62, "y_scale": 0.62})
            row += 26

        # --- Run info ---------------------------------------------------------
        info = book.add_worksheet("Run Info")
        for i, (k, v) in enumerate([
            ("Run date (Sydney)", as_of.isoformat()),
            ("Generated (UTC)", dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()),
            ("Signal", "z = (Close - 252d mean) / 252d std"),
            ("Threshold", f"z <= {config.Z_THRESHOLD} (long only — downside tail only)"),
            ("Window", f"{config.WINDOW} trading days"),
            ("Cooldown", f"{config.COOLDOWN_DAYS} calendar days per ticker"),
            ("Constituents priced", len(summary)),
            ("Flagged today", int(summary["flagged"].sum())),
            ("Data source", "Yahoo Finance daily OHLCV via yfinance"),
        ]):
            info.write(i, 0, k, fmt_hdr)
            info.write(i, 1, str(v))
        info.set_column(0, 0, 22)
        info.set_column(1, 1, 60)

    return path


def _write_summary(xl, book, df, fmt_hdr, fmt_num, fmt_price, fmt_int, fmt_flag,
                   sheet="Summary"):
    ordered = df.reindex(columns=[c for c, _, _ in SUMMARY_COLS])
    ordered.to_excel(xl, sheet_name=sheet, index=False, header=False, startrow=1)
    sh = xl.sheets[sheet]
    for i, (key, label, width) in enumerate(SUMMARY_COLS):
        sh.write(0, i, label, fmt_hdr)
        if key in ("z", "prev_z", "pct_from_band"):
            sh.set_column(i, i, width, fmt_num)
        elif key in ("open", "high", "low", "close", "mean252", "std252", "band_minus_1_5"):
            sh.set_column(i, i, width, fmt_price)
        elif key == "volume":
            sh.set_column(i, i, width, fmt_int)
        else:
            sh.set_column(i, i, width)
    sh.freeze_panes(1, 1)
    n = max(len(ordered), 1)
    sh.autofilter(0, 0, n, len(SUMMARY_COLS) - 1)
    z_col = [c for c, _, _ in SUMMARY_COLS].index("z")
    sh.conditional_format(1, z_col, n, z_col, {
        "type": "cell", "criteria": "<=", "value": config.Z_THRESHOLD, "format": fmt_flag,
    })
