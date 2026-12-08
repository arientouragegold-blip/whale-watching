"""Corporate treasury changes from CoinGecko's public company holdings list."""
import logging

from ..alerts import Alert, btc

log = logging.getLogger(__name__)
URL = "https://api.coingecko.com/api/v3/companies/public_treasury/bitcoin"


def _watched(name, wanted):
    n = name.lower()
    return any(w.lower() in n for w in wanted) or "all" in [w.lower() for w in wanted]


def check(cfg, http, state):
    params = {"x_cg_demo_api_key": cfg.coingecko_key} if cfg.coingecko_key else None
    d = http.get(URL, params=params)
    rows = d.get("companies") or d.get("data") or []
    now = {r["name"]: float(r.get("total_holdings") or 0) for r in rows if r.get("name")}
    if not now:
        raise RuntimeError("CoinGecko returned no company holdings")
    prev = state.get("treasury")
    state.set("treasury", now)
    if prev is None:
        log.info("First treasury check: saved %d companies, alerts start next run", len(now))
        return []
    alerts = []
    for name, h in now.items():
        if not _watched(name, cfg.treasury_companies) or name not in prev:
            continue
        dh = h - prev[name]
        if abs(dh) < cfg.min_treasury_change_btc:
            continue
        verb = "added" if dh > 0 else "reduced holdings by"
        title = f"{name} {verb} {btc(abs(dh))} BTC (now {btc(h)} BTC)"
        slug = name.lower().replace(" ", "-").replace(".", "")
        alerts.append(Alert(f"tre:{name}:{h:.4f}", "corp", title, [
            ["Reported change in CoinGecko's treasury tracker. Check the company's filing to confirm", ""],
            ["CoinGecko treasury page", f"https://www.coingecko.com/en/treasuries/companies/{slug}"],
        ]))
    return alerts
