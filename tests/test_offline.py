"""Offline tests: every source runs against fake API responses. Run: python -m pytest -q  (or python tests/test_offline.py)"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update({"DRY_RUN": "true", "SEC_USER_AGENT": "Test test@example.com"})

from watcher import config  # noqa: E402
from watcher.alerts import Alert, chunk, render  # noqa: E402
from watcher.db import State  # noqa: E402
from watcher.sources import edgar, etf, onchain, treasury  # noqa: E402

S = 100_000_000
BINANCE = "3M219KR5vEneNb47ewrPfWyb5jQ2DjxRP6"
LABELS = {BINANCE: {"name": "Binance", "kind": "exchange"}}

FARSIDE = """<table><tr><th></th><th>IBIT</th><th>FBTC</th><th>BITB</th><th>ARKB</th><th>GBTC</th><th>BTC</th><th>Total</th></tr>
<tr><td>03 Dec 2026</td><td>(600.0)</td><td>(50.0)</td><td>0.0</td><td>(20.6)</td><td>(30.0)</td><td>(15.0)</td><td>(715.6)</td></tr>
<tr><td>04 Dec 2026</td><td>(528.4)</td><td>0.0</td><td>(10.5)</td><td>3.2</td><td>-</td><td>0.0</td><td>(535.7)</td></tr>
<tr><td>Total</td><td>1</td><td>1</td><td>1</td><td>1</td><td>1</td><td>1</td><td>1</td></tr></table>"""

TXS = {
    "in1": {"txid": "in1", "vin": [{"txid": "p1", "prevout": {"scriptpubkey_address": "bc1qwhale", "value": 2100 * S}}],
            "vout": [{"scriptpubkey_address": BINANCE, "value": 2000 * S}, {"scriptpubkey_address": "bc1qwhale", "value": 100 * S}]},
    "old": {"txid": "old", "vin": [{"txid": "p2010", "prevout": {"scriptpubkey_address": "1Old", "value": 300 * S}}],
            "vout": [{"scriptpubkey_address": "bc1qnew", "value": 300 * S}]},
    "shuffle": {"txid": "shuffle", "vin": [{"txid": "p3", "prevout": {"scriptpubkey_address": BINANCE, "value": 5000 * S}}],
                "vout": [{"scriptpubkey_address": BINANCE, "value": 5000 * S}]},
    "big": {"txid": "big", "vin": [{"txid": "p4", "prevout": {"scriptpubkey_address": "bc1qa", "value": 3000 * S}}],
            "vout": [{"scriptpubkey_address": "bc1qb", "value": 3000 * S}]},
    "small": {"txid": "small", "vin": [], "vout": []},
}


class FakeEs:
    def get(self, path, as_json=True, only_first=False):
        if path == "/blocks/tip/height":
            return "900001"
        if path.startswith("/block-height/"):
            return "hash" + path.split("/")[-1]
        if path.startswith("/v1/block/"):
            return [{"txid": t, "value": v} for t, v in [("in1", 2100 * S), ("old", 300 * S), ("shuffle", 5000 * S), ("big", 3000 * S), ("small", 5 * S)]]
        if path.startswith("/block/"):
            return {"timestamp": 1_765_000_000}
        if path.endswith("/status"):
            return {"block_time": 1_280_000_000 if "p2010" in path else 1_764_000_000}
        if path.startswith("/tx/"):
            return TXS[path.split("/")[2]]
        raise AssertionError(path)


class FakeHttp:
    def __init__(self, holdings=852_500):
        self.holdings = holdings

    def get(self, url, params=None, headers=None, as_json=True, retries=2):
        if "farside" in url:
            return FARSIDE
        if "public_treasury" in url:
            return {"companies": [{"name": "Strategy", "total_holdings": self.holdings}, {"name": "Tesla", "total_holdings": 11509}]}
        if "company_tickers" in url:
            return {"0": {"cik_str": 1050446, "ticker": "MSTR", "title": "Strategy Inc"}}
        if "submissions" in url:
            return {"filings": {"recent": {"form": ["8-K", "10-Q"], "accessionNumber": ["0001-26-000999", "0001-26-000500"],
                                           "filingDate": ["2026-12-07", "2026-11-01"], "primaryDocument": ["mstr.htm", "q.htm"], "items": ["7.01,8.01", ""]}}}
        if "Archives" in url:
            return "<p>During the period the Company acquired approximately 1,195 bitcoins for approximately $71.5 million.</p>"
        raise AssertionError(url)


def test_everything():
    os.environ["MIN_TX_BTC"] = "1000"
    cfg = config.load()
    tmp = Path(tempfile.mkdtemp())
    st = State(tmp / "s.db")

    # On-chain: first run handles only the tip block
    found, errs = onchain.scan(cfg, FakeEs(), st, LABELS, price_usd=50_000)
    titles = [a.title for a in found]
    assert any("into Binance" in t for t in titles), titles
    assert any("Dormant coins moved: 300 BTC" in t and "last touched in 2010" in t for t in titles), titles
    assert any(t.startswith("3,000 BTC transferred") for t in titles), titles
    assert not any("5,000" in t for t in titles), "internal exchange shuffle should be skipped"
    for a in found:
        assert st.queue(a)
        assert not st.queue(a), "dedup failed"
    assert st.get("last_height") == 900001

    # ETF: latest complete day only, then never again
    e1 = etf.check(cfg, FakeHttp(), st, price_usd=50_000)
    assert len(e1) == 1 and "04 Dec" in e1[0].title and "outflow of US$535.7M" in e1[0].title, e1
    assert any(l[0].startswith("IBIT: -US$528.4M") for l in e1[0].lines)
    assert any("GBTC: not reported yet" in l[0] for l in e1[0].lines)
    st.queue(e1[0])
    assert etf.check(cfg, FakeHttp(), st, 50_000) == []

    # Treasury: first run saves, second run detects the buy
    assert treasury.check(cfg, FakeHttp(852_500), st) == []
    t2 = treasury.check(cfg, FakeHttp(853_695), st)
    assert len(t2) == 1 and "Strategy added 1,195 BTC" in t2[0].title, t2
    assert treasury.check(cfg, FakeHttp(853_695), st) == []

    # EDGAR: first run only bootstraps, a new filing then alerts with the parsed amount
    cfg.edgar_tickers = ["MSTR"]
    assert edgar.check(cfg, FakeHttp(), st) == []
    st.c.execute("DELETE FROM seen WHERE key='sec:0001-26-000999'")
    st.c.commit()
    sec = edgar.check(cfg, FakeHttp(), st)
    assert len(sec) == 1 and "acquired 1,195 BTC" in sec[0].title, sec

    # Rendering for every channel, plus chunking
    allalerts = found + e1 + t2 + sec
    for ch in ("telegram", "discord", "slack", "email"):
        txt = render(allalerts, ch)
        assert "ETF Flows" in txt and "Whale Transfers" in txt and "Corporate Treasury Moves" in txt
    tg = render(allalerts, "telegram")
    assert '<a href="https://mempool.space/tx/in1">' in tg
    long = "\n".join(["x" * 100] * 100)
    assert all(len(p) <= 1900 for p in chunk(long, 1900))
    print(render(allalerts, "discord"))


if __name__ == "__main__":
    test_everything()
    print("\nALL TESTS PASSED")
