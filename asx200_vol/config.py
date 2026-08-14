"""Configuration for the ASX 200 volatility automation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
STATE_DIR = ROOT / "state"
CHART_DIR = ROOT / "charts"

TICKER_FILE = DATA_DIR / "asx200_tickers.csv"
EXCEL_FILE = OUTPUT_DIR / "asx200_volatility.xlsx"
FLAG_HISTORY_FILE = STATE_DIR / "flag_history.json"
NOTION_PAYLOAD_FILE = OUTPUT_DIR / "notion_payload.json"
PRICE_CACHE_FILE = DATA_DIR / "price_cache.parquet"

# --- Signal definition -------------------------------------------------------
# z = (close - rolling_mean_252(close)) / rolling_std_252(close)
# Long-only: we only care about the downside tail.
WINDOW = 252
Z_THRESHOLD = -1.5

# Do not re-flag the same ticker within this many calendar days of its last flag.
COOLDOWN_DAYS = 30

# History downloaded per ticker. Needs > WINDOW trading days of lead-in so the
# rolling window is fully populated across the whole displayed year.
HISTORY_PERIOD = "2y"

# Yahoo download batching.
BATCH_SIZE = 40
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 5

MARKET_TZ = "Australia/Sydney"

for _d in (DATA_DIR, OUTPUT_DIR, STATE_DIR, CHART_DIR):
    _d.mkdir(parents=True, exist_ok=True)
