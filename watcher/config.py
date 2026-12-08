"""Settings, read from environment variables (or a .env file in the project root)."""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:  # python-dotenv is optional when variables come from the environment
    pass


def _s(key, default=""):
    v = os.getenv(key)
    return v.strip() if v and v.strip() else default


def _f(key, default):
    v = _s(key)
    try:
        return float(v.replace(",", "")) if v else default
    except ValueError:
        raise SystemExit(f"Setting {key} must be a number, got {v!r}")


def _b(key, default):
    v = _s(key).lower()
    return default if not v else v in ("1", "true", "yes", "on")


def _l(key, default):
    return [x.strip() for x in _s(key, default).split(",") if x.strip()]


@dataclass
class Config:
    # Delivery (fill in at least one)
    telegram_token: str
    telegram_chat_id: str
    discord_webhook: str
    slack_webhook: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    email_from: str
    email_to: str
    # On-chain thresholds
    min_tx_btc: float
    min_exchange_flow_btc: float
    dormant_years: float
    dormant_min_btc: float
    show_internal_moves: bool
    max_blocks_per_run: int
    # ETF
    etf_tickers: list
    farside_url: str
    # Corporate treasuries
    treasury_companies: list
    min_treasury_change_btc: float
    edgar_tickers: list
    sec_user_agent: str
    # Plumbing
    coingecko_key: str
    esplora_bases: list
    request_delay: float
    timezone: str
    db_path: Path
    labels_path: Path
    dry_run: bool


def load() -> Config:
    return Config(
        telegram_token=_s("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_s("TELEGRAM_CHAT_ID"),
        discord_webhook=_s("DISCORD_WEBHOOK_URL"),
        slack_webhook=_s("SLACK_WEBHOOK_URL"),
        smtp_host=_s("SMTP_HOST"),
        smtp_port=int(_f("SMTP_PORT", 587)),
        smtp_user=_s("SMTP_USER"),
        smtp_password=_s("SMTP_PASSWORD"),
        email_from=_s("EMAIL_FROM"),
        email_to=_s("EMAIL_TO"),
        min_tx_btc=_f("MIN_TX_BTC", 1000),
        min_exchange_flow_btc=_f("MIN_EXCHANGE_FLOW_BTC", 500),
        dormant_years=_f("DORMANT_YEARS", 5),
        dormant_min_btc=_f("DORMANT_MIN_BTC", 200),
        show_internal_moves=_b("SHOW_INTERNAL_MOVES", False),
        max_blocks_per_run=int(_f("MAX_BLOCKS_PER_RUN", 6)),
        etf_tickers=[t.upper() for t in _l("ETF_TICKERS", "IBIT,FBTC,GBTC,BTC,ARKB")],
        farside_url=_s("FARSIDE_URL", "https://farside.co.uk/btc/"),
        treasury_companies=_l("TREASURY_COMPANIES", "Strategy,Strive,Twenty One Capital,Metaplanet"),
        min_treasury_change_btc=_f("MIN_TREASURY_CHANGE_BTC", 100),
        edgar_tickers=[t.upper() for t in _l("EDGAR_TICKERS", "MSTR,ASST,XXI")],
        sec_user_agent=_s("SEC_USER_AGENT", ""),
        coingecko_key=_s("COINGECKO_DEMO_KEY"),
        esplora_bases=_l("ESPLORA_BASES", "https://mempool.space/api,https://blockstream.info/api"),
        request_delay=_f("REQUEST_DELAY_SECONDS", 0.4),
        timezone=_s("TIMEZONE", "Australia/Sydney"),
        db_path=ROOT / _s("DB_PATH", "data/state.db"),
        labels_path=ROOT / _s("LABELS_FILE", "data/labels.json"),
        dry_run=_b("DRY_RUN", False),
    )
