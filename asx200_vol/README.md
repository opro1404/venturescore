# ASX 200 — 252-day volatility screen

Daily long-only screen over the S&P/ASX 200. It pulls a year-plus of daily
OHLCV for every constituent, computes the 252-day z-score of the close, and
flags anything sitting at or below **-1.5 standard deviations**.

Because the strategy is long only, the upside tail is ignored entirely — a
stock at +1.5σ is never flagged.

## Signal

```
mean252 = rolling 252-trading-day mean of Close
std252  = rolling 252-trading-day sample std of Close
z       = (Close - mean252) / std252

flag when z <= -1.5
```

A flagged ticker is **suppressed for 30 calendar days** from its flag date. If
it is still (or again) below -1.5σ inside that window it shows up as
`in cooldown until YYYY-MM-DD` rather than as a new flag. State lives in
`state/flag_history.json`, which is committed so the cooldown survives a fresh
container.

## Running it

```bash
pip install -r requirements.txt

python run_daily.py                  # daily run: charts for flagged names only
python run_daily.py --charts all     # render a chart for all 200
python run_daily.py --dry-run        # compute without touching cooldown state
python run_daily.py --synthetic      # offline self-test, no network needed
python tickers.py                    # refresh constituents from Wikipedia
```

## Outputs

| Path | What |
|---|---|
| `output/asx200_volatility.xlsx` | The workbook (see sheets below) |
| `output/notion_payload.json` | Structured result the Notion step reads |
| `charts/<CODE>.png` | Price + 252d mean + -1.5σ band, with z-score subplot |
| `state/flag_history.json` | Every flag ever fired, per ticker — drives the cooldown |

### Workbook sheets

- **Summary** — all constituents, most oversold first: OHLC, volume, 252d mean
  and std, z, the -1.5σ price level, distance from it, and status.
- **Flags Today** — just the new flags.
- **Flag History** — every flag with its cooldown expiry.
- **ZScore History** — 252 sessions × every ticker, cells ≤ -1.5 shaded red.
- **Close History** — the matching close prices.
- **Charts** — embedded PNGs for the flagged names.
- **Run Info** — run date, signal definition, counts, data source.

## Data source

Yahoo Finance daily OHLCV via [`yfinance`](https://pypi.org/project/yfinance/)
(free, no API key). Symbols are the ASX code plus `.AX`, e.g. `BHP.AX`.

**The environment must allow outbound HTTPS to `query1.finance.yahoo.com` and
`query2.finance.yahoo.com`.** Without it `run_daily.py` exits with code 2 and a
message saying no price data was retrieved.

## Constituents

`data/asx200_tickers.csv` is the universe. It ships with a seed list; run
`python tickers.py` to refresh it from the Wikipedia S&P/ASX 200 table (also
requires outbound network). Index membership changes quarterly, so refresh it
periodically.

## Notion

New flags are written to the **ASX 200 — 1.5σ Long Signals** database:

- Page: https://app.notion.com/p/8bf0d9409c3d494aa9424c635b52da24
- Data source ID: `ef14244a-972e-4ee0-9322-d98f52edb19f`

One row per flag event, with ticker, company, sector, flag date, z-score,
close, 252d mean/std, the -1.5σ price and the cooldown expiry. See
`DAILY_JOB.md` for the exact steps the scheduled job runs.
