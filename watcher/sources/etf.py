"""Daily US spot Bitcoin ETF flows, read from Farside Investors' public table (US$ millions)."""
import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from ..alerts import Alert, btc, usd
from ..net import BROWSER_UA

log = logging.getLogger(__name__)
SKIP_ROWS = ("total", "average", "maximum", "minimum")


def _num(cell):
    t = cell.replace(",", "").replace("\xa0", " ").strip()
    if t in ("", "-", "–"):
        return None
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _date(text):
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def parse(html_text):
    """Return (headers, [(date, {ticker: musd})]) from Farside's page."""
    soup = BeautifulSoup(html_text, "html.parser")
    for table in soup.find_all("table"):
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
        header = next((r for r in rows if "IBIT" in [x.upper() for x in r]), None)
        if not header:
            continue
        cols = [x.upper() for x in header]
        data = []
        for r in rows:
            if len(r) != len(cols) or not r[0] or r[0].lower().startswith(SKIP_ROWS):
                continue
            d = _date(r[0])
            if not d:
                continue
            data.append((d, {cols[i]: _num(r[i]) for i in range(1, len(cols))}))
        if data:
            return cols, data
    raise RuntimeError("ETF flow table not found on the Farside page (layout may have changed)")


def check(cfg, http, state, price_usd=None):
    page = http.get(cfg.farside_url, as_json=False, headers={"User-Agent": BROWSER_UA, "Accept": "text/html"})
    if "cf-chl" in page or "Just a moment" in page[:2000]:
        raise RuntimeError("Farside blocked the request with a bot check (Cloudflare)")
    cols, data = parse(page)
    complete = [(d, v) for d, v in data if v.get("TOTAL") is not None]
    if not complete:
        return []
    complete.sort(key=lambda x: x[0])
    latest_date, vals = complete[-1]
    missing = [t for t in cfg.etf_tickers if vals.get(t) is None]
    if missing and (datetime.utcnow().date() - latest_date).days < 2:
        log.info("Waiting for %s to report for %s", ", ".join(missing), latest_date)
        complete = complete[:-1]
        if not complete:
            return []
        latest_date, vals = complete[-1]
    first_run = state.get("etf_bootstrapped") is None
    for d, _ in complete[:-1]:
        state.mark_seen(f"etf:{d.isoformat()}", "etf")  # never alert on old days
    state.set("etf_bootstrapped", True)
    key = f"etf:{latest_date.isoformat()}"
    if state.is_seen(key):
        return []
    total = vals["TOTAL"] * 1e6
    conv = (lambda m: f" (~{btc(abs(m) * 1e6 / price_usd)} BTC)") if price_usd else (lambda m: "")
    direction = "inflow" if total >= 0 else "outflow"
    title = f"{latest_date.strftime('%a %d %b')}: net {direction} of {usd(abs(total))}{conv(abs(vals['TOTAL']))} across all US spot ETFs"
    lines = []
    for t in cfg.etf_tickers:
        v = vals.get(t)
        if v is None:
            lines.append([f"{t}: not reported yet", ""])
        elif abs(v) < 0.05:
            lines.append([f"{t}: no change", ""])
        else:
            lines.append([f"{t}: {'+' if v > 0 else ''}{usd(v * 1e6)}{conv(v)}", ""])
    others = sum(v for k, v in vals.items() if k not in cfg.etf_tickers and k != "TOTAL" and v)
    if others:
        lines.append([f"All other funds: {'+' if others > 0 else ''}{usd(others * 1e6)}", ""])
    lines.append(["Source: Farside Investors", cfg.farside_url])
    if price_usd:
        lines.append([f"BTC amounts use today's price of US${price_usd:,.0f}, so they are approximate", ""])
    if first_run:
        log.info("First ETF check: sending the latest day (%s) only", latest_date)
    return [Alert(key, "etf", title, lines)]
