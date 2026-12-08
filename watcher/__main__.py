"""Command line.

    python -m watcher run          check every source once, send new alerts, exit
    python -m watcher loop 600     keep running, checking every 600 seconds
    python -m watcher test         send a sample alert to every configured channel
"""
import argparse
import logging
import sys
import time
from datetime import date

from . import config
from .alerts import Alert
from .db import State
from .net import Esplora, Http
from .notify import channels, deliver
from .sources import edgar, etf, onchain, treasury

log = logging.getLogger("watcher")


def btc_price(cfg, http):
    try:
        p = {"ids": "bitcoin", "vs_currencies": "usd"}
        if cfg.coingecko_key:
            p["x_cg_demo_api_key"] = cfg.coingecko_key
        return float(http.get("https://api.coingecko.com/api/v3/simple/price", params=p)["bitcoin"]["usd"])
    except Exception:  # noqa: BLE001
        try:
            return float(http.get("https://mempool.space/api/v1/prices")["USD"])
        except Exception:  # noqa: BLE001
            return None


def health(state, source, err):
    """At most one problem alert per source per day, so a broken source can't spam you."""
    key = f"health:{source}:{date.today().isoformat()}"
    return Alert(key, "health", f"{source} check failed", [[str(err)[:300], ""]])


def run_once(cfg):
    http = Http(delay=cfg.request_delay)
    state = State(cfg.db_path)
    price = btc_price(cfg, http)
    queued = 0

    def add(alerts):
        nonlocal queued
        for a in alerts:
            queued += state.queue(a)

    # 1. ETF flows
    try:
        add(etf.check(cfg, http, state, price))
    except Exception as e:  # noqa: BLE001
        log.error("ETF flows: %s", e)
        add([health(state, "ETF flows (Farside)", e)])
    # 2. Corporate treasuries
    try:
        add(treasury.check(cfg, http, state))
    except Exception as e:  # noqa: BLE001
        log.error("Treasuries: %s", e)
        add([health(state, "Corporate treasuries (CoinGecko)", e)])
    try:
        add(edgar.check(cfg, http, state))
    except Exception as e:  # noqa: BLE001
        log.error("SEC filings: %s", e)
        add([health(state, "SEC 8-K filings", e)])
    # 3. On-chain whales
    try:
        es = Esplora(http, cfg.esplora_bases)
        labels = onchain.load_labels(cfg.labels_path)
        found, errs = onchain.scan(cfg, es, state, labels, price)
        add(found)
        if errs:
            log.warning("%d transaction lookups failed: %s", len(errs), errs[0])
    except Exception as e:  # noqa: BLE001
        log.error("On-chain: %s", e)
        add([health(state, "On-chain blocks (mempool.space / blockstream)", e)])

    # Deliver everything waiting (including anything a failed earlier send left behind)
    pending = state.pending()
    if pending:
        alerts = [Alert.from_dict(p) for _, p in pending]
        if deliver(cfg, http, alerts):
            state.sent([k for k, _ in pending])
        else:
            log.error("Delivery failed on every channel; %d alert(s) kept for the next run", len(pending))
    state.prune()
    log.info("Done: %d new alert(s), %d sent", queued, len(pending))
    return 0


def send_test(cfg):
    if not channels(cfg) and not cfg.dry_run:
        print("No channel configured. Fill in Telegram, Discord, Slack or email settings in .env first.")
        return 1
    sample = [
        Alert("test:etf", "etf", "TEST · Thu 04 Dec: net outflow of US$535.7M across all US spot ETFs",
              [["IBIT: -US$528.4M", ""], ["Source: Farside Investors", cfg.farside_url]]),
        Alert("test:whale", "whale", "TEST · 2,000 BTC into Binance (exchange inflow, possible selling)",
              [["View transaction", "https://mempool.space/"]]),
        Alert("test:corp", "corp", "TEST · Strategy added 1,195 BTC (now 852,500 BTC)",
              [["CoinGecko treasury page", "https://www.coingecko.com/en/treasuries/bitcoin"]]),
    ]
    ok = deliver(cfg, Http(), sample)
    print("Test sent." if ok else "Test failed on every channel. Check the log above.")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="watcher", description="Bitcoin whale and institutional flow alerts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="check once and exit")
    lp = sub.add_parser("loop", help="check repeatedly")
    lp.add_argument("seconds", type=int, nargs="?", default=600)
    sub.add_parser("test", help="send a sample alert")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    if args.cmd == "test":
        return send_test(cfg)
    if args.cmd == "run":
        return run_once(cfg)
    while True:
        try:
            run_once(cfg)
        except Exception:  # noqa: BLE001
            log.exception("Run failed, trying again next cycle")
        time.sleep(max(60, args.seconds))


if __name__ == "__main__":
    sys.exit(main())
