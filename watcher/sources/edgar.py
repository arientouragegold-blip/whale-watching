"""New SEC 8-K filings that mention bitcoin, for US-listed treasury companies (e.g. MSTR, ASST, XXI)."""
import logging
import re
import time

from bs4 import BeautifulSoup

from ..alerts import Alert

log = logging.getLogger(__name__)
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{:010d}.json"
DOC = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
PATTERNS = [
    ("acquired", re.compile(r"acquired\s+(?:an\s+aggregate\s+of\s+)?(?:approximately\s+)?([\d,]+(?:\.\d+)?)\s+(?:bitcoins?|BTC)", re.I)),
    ("sold", re.compile(r"sold\s+(?:an\s+aggregate\s+of\s+)?(?:approximately\s+)?([\d,]+(?:\.\d+)?)\s+(?:bitcoins?|BTC)", re.I)),
    ("holds", re.compile(r"(?:held|holds|holding)\s+(?:an\s+aggregate\s+of\s+)?(?:approximately\s+)?([\d,]+(?:\.\d+)?)\s+(?:bitcoins?|BTC)", re.I)),
]


def _ciks(cfg, http, state):
    cache = state.get("sec_tickers")
    if not cache or time.time() - cache.get("at", 0) > 7 * 86400:
        raw = http.get(TICKERS_URL, headers={"User-Agent": cfg.sec_user_agent})
        cache = {"at": time.time(), "map": {v["ticker"].upper(): [int(v["cik_str"]), v["title"]] for v in raw.values()}}
        state.set("sec_tickers", cache)
    return cache["map"]


def check(cfg, http, state):
    if not cfg.edgar_tickers:
        return []
    if not cfg.sec_user_agent or "@" not in cfg.sec_user_agent:
        raise RuntimeError("SEC_USER_AGENT must contain your name and email (SEC requires it)")
    hdr = {"User-Agent": cfg.sec_user_agent}
    cmap = _ciks(cfg, http, state)
    alerts = []
    for t in cfg.edgar_tickers:
        if t not in cmap:
            log.warning("Ticker %s not found in SEC's list, skipping", t)
            continue
        cik, name = cmap[t]
        sub = http.get(SUBMISSIONS.format(cik), headers=hdr)
        r = sub.get("filings", {}).get("recent", {})
        rows = list(zip(r.get("form", []), r.get("accessionNumber", []), r.get("filingDate", []),
                        r.get("primaryDocument", []), r.get("items", [""] * len(r.get("form", [])))))[:15]
        boot = f"sec_boot:{t}"
        first = state.get(boot) is None
        for form, acc, date, doc, items in rows:
            if form not in ("8-K", "8-K/A"):
                continue
            key = f"sec:{acc}"
            if state.is_seen(key):
                continue
            if first:
                state.mark_seen(key, "sec-boot")
                continue
            url = DOC.format(cik=cik, acc=acc.replace("-", ""), doc=doc)
            try:
                text = BeautifulSoup(http.get(url, as_json=False, headers=hdr), "html.parser").get_text(" ")
            except Exception as e:  # noqa: BLE001
                log.warning("Could not read %s: %s", url, e)
                text = ""
            if "bitcoin" not in text.lower() and text:
                state.mark_seen(key, "sec-nobtc")
                continue
            found = []
            for label, rx in PATTERNS:
                m = rx.search(text)
                if m:
                    found.append(f"{label} {m.group(1)} BTC")
            title = f"{name} ({t}) filed an 8-K on {date}" + (f": {', '.join(found)}" if found else " mentioning bitcoin")
            lines = [[f"Items {items}" if items else "8-K filing", ""], ["Read the filing", url]]
            if not text:
                lines.insert(0, ["Could not read the document text, so this may not be about bitcoin", ""])
            alerts.append(Alert(key, "corp", title, lines))
        state.set(boot, True)
    return alerts
