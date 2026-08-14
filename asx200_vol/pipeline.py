"""ASX 200 252-day volatility screen.

Signal: z = (close - rolling_mean_252(close)) / rolling_std_252(close).
Long-only, so only the downside tail matters: a ticker is flagged when
z <= -1.5 and it has not already been flagged in the last COOLDOWN_DAYS.
"""
from __future__ import annotations

import json
import time
import datetime as dt
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

import config
from tickers import load_tickers

OHLC_COLS = ["Open", "High", "Low", "Close", "Volume"]


# --- data --------------------------------------------------------------------

def download_prices(symbols: list[str], period: str = config.HISTORY_PERIOD) -> dict[str, pd.DataFrame]:
    """Download daily OHLCV per symbol from Yahoo, batched with retries.

    Returns {symbol: DataFrame indexed by date with OHLC_COLS}. Symbols that
    return nothing are simply absent from the result.
    """
    import yfinance as yf

    frames: dict[str, pd.DataFrame] = {}
    for start in range(0, len(symbols), config.BATCH_SIZE):
        batch = symbols[start:start + config.BATCH_SIZE]
        raw = None
        for attempt in range(1, config.MAX_RETRIES + 1):
            try:
                raw = yf.download(
                    batch, period=period, interval="1d",
                    group_by="ticker", auto_adjust=False,
                    progress=False, threads=True,
                )
                break
            except Exception as exc:  # network flake / rate limit
                if attempt == config.MAX_RETRIES:
                    print(f"  batch {start // config.BATCH_SIZE}: giving up ({exc})")
                    raw = None
                else:
                    time.sleep(config.RETRY_BACKOFF_SECONDS * attempt)
        if raw is None or raw.empty:
            continue

        for sym in batch:
            try:
                sub = raw[sym] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            sub = sub.reindex(columns=OHLC_COLS).dropna(subset=["Close"])
            if not sub.empty:
                sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
                frames[sym] = sub
        print(f"  fetched {len(frames)}/{len(symbols)}")
    return frames


# --- signal ------------------------------------------------------------------

def add_zscore(df: pd.DataFrame, window: int = config.WINDOW) -> pd.DataFrame:
    """Attach the rolling mean, std, z-score and -1.5 sigma band to a price frame."""
    out = df.copy()
    close = out["Close"].astype(float)
    out["Mean252"] = close.rolling(window, min_periods=window).mean()
    out["Std252"] = close.rolling(window, min_periods=window).std(ddof=1)
    out["Z"] = (close - out["Mean252"]) / out["Std252"]
    out["Band_-1.5"] = out["Mean252"] + config.Z_THRESHOLD * out["Std252"]
    return out


@dataclass
class Row:
    code: str
    name: str
    sector: str
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    mean252: float
    std252: float
    z: float
    band_minus_1_5: float
    pct_from_band: float
    prev_z: float
    crossed_today: bool
    at_or_below: bool
    flagged: bool
    suppressed_until: str
    status: str


def _round(x, n=4):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def evaluate(frames: dict[str, pd.DataFrame], meta: dict[str, dict],
             history: dict, as_of: dt.date) -> tuple[list[Row], dict[str, pd.DataFrame]]:
    """Compute today's screen for every ticker and apply the 30-day cooldown.

    `history` maps code -> {"last_flagged": "YYYY-MM-DD", "events": [...]} and is
    mutated in place with any new flags.
    """
    rows: list[Row] = []
    enriched: dict[str, pd.DataFrame] = {}

    for sym, df in frames.items():
        code = sym.replace(".AX", "")
        info = meta.get(code, {"name": "", "sector": ""})
        enr = add_zscore(df)
        enriched[code] = enr

        valid = enr.dropna(subset=["Z"])
        if valid.empty:
            rows.append(Row(code, info["name"], info["sector"],
                            df.index[-1].date().isoformat(),
                            *[_round(df.iloc[-1].get(c)) for c in OHLC_COLS],
                            None, None, None, None, None, None,
                            False, False, False, "", "insufficient history"))
            continue

        last = valid.iloc[-1]
        prev_z = float(valid["Z"].iloc[-2]) if len(valid) > 1 else float("nan")
        z = float(last["Z"])
        at_or_below = z <= config.Z_THRESHOLD
        crossed_today = at_or_below and not (prev_z <= config.Z_THRESHOLD)

        entry = history.get(code, {})
        last_flagged = entry.get("last_flagged")
        suppressed_until = ""
        in_cooldown = False
        if last_flagged:
            expiry = dt.date.fromisoformat(last_flagged) + dt.timedelta(days=config.COOLDOWN_DAYS)
            if as_of < expiry:
                in_cooldown = True
                suppressed_until = expiry.isoformat()

        flagged = at_or_below and not in_cooldown
        if at_or_below and in_cooldown:
            status = f"in cooldown until {suppressed_until}"
        elif flagged:
            status = "NEW FLAG"
        elif z <= config.Z_THRESHOLD + 0.25:
            status = "approaching"
        else:
            status = "normal"

        if flagged:
            entry = history.setdefault(code, {"events": []})
            entry["last_flagged"] = as_of.isoformat()
            entry.setdefault("events", []).append({
                "date": as_of.isoformat(), "z": _round(z), "close": _round(last["Close"]),
            })
            suppressed_until = (as_of + dt.timedelta(days=config.COOLDOWN_DAYS)).isoformat()

        rows.append(Row(
            code=code, name=info["name"], sector=info["sector"],
            date=valid.index[-1].date().isoformat(),
            open=_round(last["Open"]), high=_round(last["High"]),
            low=_round(last["Low"]), close=_round(last["Close"]),
            volume=_round(last["Volume"], 0),
            mean252=_round(last["Mean252"]), std252=_round(last["Std252"]),
            z=_round(z), band_minus_1_5=_round(last["Band_-1.5"]),
            pct_from_band=_round((last["Close"] / last["Band_-1.5"] - 1) * 100, 2)
            if last["Band_-1.5"] else None,
            prev_z=_round(prev_z), crossed_today=bool(crossed_today),
            at_or_below=bool(at_or_below), flagged=bool(flagged),
            suppressed_until=suppressed_until, status=status,
        ))

    rows.sort(key=lambda r: (r.z if r.z is not None else 99))
    return rows, enriched


# --- state -------------------------------------------------------------------

def load_history() -> dict:
    if config.FLAG_HISTORY_FILE.exists():
        return json.loads(config.FLAG_HISTORY_FILE.read_text())
    return {}


def save_history(history: dict) -> None:
    config.FLAG_HISTORY_FILE.write_text(json.dumps(history, indent=2, sort_keys=True))


# --- charts ------------------------------------------------------------------

def render_chart(code: str, name: str, enr: pd.DataFrame, out_path) -> bool:
    """Price + 252d mean + -1.5 sigma band on top, z-score below. Last ~1y shown."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    view = enr.dropna(subset=["Z"]).tail(config.WINDOW)
    if view.empty:
        return False

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10, 6), sharex=True,
        gridspec_kw={"height_ratios": [2.2, 1], "hspace": 0.12},
    )
    ax1.plot(view.index, view["Close"], lw=1.3, color="#1f3d7a", label="Close")
    ax1.plot(view.index, view["Mean252"], lw=1.0, color="#888888", label="252d mean")
    ax1.plot(view.index, view["Band_-1.5"], lw=1.0, ls="--", color="#c1121f", label="-1.5σ band")
    ax1.fill_between(view.index, view["Band_-1.5"], view["Close"],
                     where=view["Close"] <= view["Band_-1.5"],
                     color="#c1121f", alpha=0.18, interpolate=True)
    ax1.set_title(f"{code} — {name}", fontsize=11, loc="left")
    ax1.set_ylabel("Price (AUD)")
    ax1.legend(fontsize=8, loc="best", frameon=False)
    ax1.grid(alpha=0.25)

    ax2.plot(view.index, view["Z"], lw=1.2, color="#1f3d7a")
    ax2.axhline(0, lw=0.8, color="#888888")
    ax2.axhline(config.Z_THRESHOLD, lw=1.0, ls="--", color="#c1121f")
    ax2.fill_between(view.index, view["Z"], config.Z_THRESHOLD,
                     where=view["Z"] <= config.Z_THRESHOLD,
                     color="#c1121f", alpha=0.25, interpolate=True)
    ax2.set_ylabel("z (252d)")
    ax2.grid(alpha=0.25)
    fig.autofmt_xdate()
    fig.savefig(out_path, dpi=110, bbox_inches="tight")
    plt.close(fig)
    return True
