"""HTTP with retries, polite pacing and failover between blockchain data providers."""
import logging
import time

import requests

log = logging.getLogger(__name__)
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class Http:
    def __init__(self, delay=0.4, timeout=25):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "btc-flow-watcher/1.0"
        self.delay = delay
        self.timeout = timeout
        self._last = 0.0

    def _pace(self):
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def get(self, url, *, params=None, headers=None, as_json=True, retries=2):
        last = "unknown error"
        for attempt in range(retries + 1):
            self._pace()
            try:
                r = self.s.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as e:
                last = f"{type(e).__name__}: {e}"
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                ra = r.headers.get("Retry-After", "")
                time.sleep(min(int(ra) if ra.isdigit() else 5 * (attempt + 1), 30))
                last = f"HTTP {r.status_code}"
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code} from {url.split('?')[0]}")
            return r.json() if as_json else r.text
        raise RuntimeError(f"{last} from {url.split('?')[0]}")

    def post(self, url, *, json=None, data=None):
        r = self.s.post(url, json=json, data=data, timeout=self.timeout)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        return r


class Esplora:
    """Same API on mempool.space and blockstream.info: try each, rest one that fails."""

    def __init__(self, http: Http, bases):
        self.http = http
        self.bases = [b.rstrip("/") for b in bases]
        self.cool = {}

    def get(self, path, as_json=True, only_first=False):
        errors = []
        for base in self.bases[:1] if only_first else self.bases:
            if self.cool.get(base, 0) > time.time():
                continue
            try:
                return self.http.get(base + path, as_json=as_json, retries=1)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{base}: {e}")
                if "HTTP 404" not in str(e):
                    self.cool[base] = time.time() + 300
        raise RuntimeError("; ".join(errors) or "all blockchain providers are cooling down after errors")
