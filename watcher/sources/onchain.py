"""On-chain whale watcher.

For every new block:
1. Get each transaction's total output value (one call via mempool.space's block summary,
   or page through the block's transactions as a fallback).
2. Fetch full details only for transactions above the lowest threshold.
3. Classify: exchange inflow / outflow, dormant coins waking up, or a large transfer.
"""
import json
import logging
from datetime import datetime, timezone

from ..alerts import Alert, btc, short

log = logging.getLogger(__name__)
SATS = 100_000_000
TX_URL = "https://mempool.space/tx/{}"
ADDR_URL = "https://mempool.space/address/{}"


def load_labels(path):
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        log.warning("Labels file %s not found, exchange detection disabled", path)
        return {}
    return {a: v for a, v in raw.items() if not a.startswith("_")}


def _block_values(es, bhash):
    """[(txid, total_output_sats)] for every transaction in a block."""
    try:
        summary = es.get(f"/v1/block/{bhash}/summary", only_first=True)
        if isinstance(summary, list) and summary and "txid" in summary[0]:
            return [(t["txid"], int(t.get("value", 0))) for t in summary]
    except Exception as e:  # noqa: BLE001
        log.info("Block summary unavailable (%s), paging transactions instead", e)
    out, start = [], 0
    while start < 8000:
        page = es.get(f"/block/{bhash}/txs/{start}")
        if not page:
            break
        out += [(t["txid"], sum(o.get("value", 0) for o in t.get("vout", []))) for t in page]
        if len(page) < 25:
            break
        start += 25
    return out


def _sides(tx):
    ins, outs = {}, {}
    for v in tx.get("vin", []):
        p = v.get("prevout") or {}
        a = p.get("scriptpubkey_address")
        if a:
            ins[a] = ins.get(a, 0) + p.get("value", 0)
    for o in tx.get("vout", []):
        a = o.get("scriptpubkey_address")
        if a:
            outs[a] = outs.get(a, 0) + o.get("value", 0)
    return ins, outs


def _oldest_input_year(es, tx, budget):
    """Year the oldest input coins were last moved. Skips big consolidations (many inputs)."""
    prev = list({v["txid"] for v in tx.get("vin", []) if v.get("txid") and not v.get("is_coinbase")})
    if not prev or len(prev) > 10 or budget[0] <= 0:
        return None
    oldest = None
    for p in prev:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        try:
            st = es.get(f"/tx/{p}/status")
        except Exception:  # noqa: BLE001
            continue
        t = st.get("block_time")
        if t and (oldest is None or t < oldest):
            oldest = t
    return oldest


def scan(cfg, es, state, labels, price_usd=None):
    alerts, errors = [], []
    tip = int(str(es.get("/blocks/tip/height", as_json=False)).strip())
    last = state.get("last_height")
    if last is None:
        last = tip - 1  # first run: start from the newest block only
    start = max(last + 1, tip - cfg.max_blocks_per_run + 1)
    if start > last + 1:
        log.warning("Skipped %d older block(s) to catch up", start - last - 1)
    low = min(cfg.min_tx_btc, cfg.min_exchange_flow_btc, cfg.dormant_min_btc) * SATS
    budget = [60]  # dormancy lookups per run, to stay polite to free APIs

    for h in range(start, tip + 1):
        bhash = str(es.get(f"/block-height/{h}", as_json=False)).strip()
        block = es.get(f"/block/{bhash}")
        btime = block.get("timestamp")
        candidates = [(t, v) for t, v in _block_values(es, bhash) if v >= low]
        log.info("Block %d: %d candidate transaction(s)", h, len(candidates))
        for txid, _ in candidates:
            key = f"tx:{txid}"
            if state.is_seen(key):
                continue
            try:
                tx = es.get(f"/tx/{txid}")
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
                continue
            a = classify(cfg, es, tx, labels, btime, budget, price_usd)
            if a:
                a.key = key
                alerts.append(a)
        state.set("last_height", h)
    return alerts, errors


def classify(cfg, es, tx, labels, btime, budget, price_usd=None):
    ins, outs = _sides(tx)
    if any(v.get("is_coinbase") for v in tx.get("vin", [])):
        return None
    txid = tx["txid"]
    moved = sum(v for a, v in outs.items() if a not in ins) / SATS  # excludes change back to sender
    total = sum(outs.values()) / SATS
    lab_in = {labels[a]["name"] for a in ins if a in labels}
    lab_out = {labels[a]["name"] for a in outs if a in labels}
    ex_in = {labels[a]["name"] for a in ins if a in labels and labels[a].get("kind") == "exchange"}
    ex_out = {labels[a]["name"] for a in outs if a in labels and labels[a].get("kind") == "exchange"}
    usd_txt = f" (~US${moved * price_usd / 1e6:,.1f}M)" if price_usd else ""
    usd_c = f", ~US${moved * price_usd / 1e6:,.1f}M" if price_usd else ""
    lines = []

    # Exchange flows
    if ex_out and not (ex_out & ex_in):
        flow = sum(v for a, v in outs.items() if a in labels and labels[a]["name"] in ex_out) / SATS
        if flow >= cfg.min_exchange_flow_btc:
            src = ", ".join(sorted(lab_in)) or "unlabelled wallet"
            title = f"{btc(flow)} BTC into {', '.join(sorted(ex_out))} (exchange inflow, possible selling)"
            lines.append([f"From {src} to {', '.join(sorted(ex_out))}", ""])
            lines.append([f"View transaction {short(txid)}", TX_URL.format(txid)])
            return Alert("", "whale", title, lines)
    if ex_in and not (ex_in & ex_out):
        flow = moved
        if flow >= cfg.min_exchange_flow_btc:
            dst = ", ".join(sorted(lab_out)) or "unlabelled wallet"
            title = f"{btc(flow)} BTC out of {', '.join(sorted(ex_in))} (exchange outflow, likely holding)"
            lines.append([f"To {dst}", ""])
            lines.append([f"View transaction {short(txid)}", TX_URL.format(txid)])
            return Alert("", "whale", title, lines)
    if ex_in and ex_in == ex_out and not cfg.show_internal_moves:
        return None  # an exchange shuffling its own wallets

    # Dormant coins waking up
    oldest = _oldest_input_year(es, tx, budget) if moved >= cfg.dormant_min_btc else None
    if oldest and btime and (btime - oldest) / (365.25 * 86400) >= cfg.dormant_years:
        yrs = (btime - oldest) / (365.25 * 86400)
        yr = datetime.fromtimestamp(oldest, timezone.utc).year
        title = f"Dormant coins moved: {btc(moved)} BTC{usd_c}, last touched in {yr} ({yrs:.0f} years ago)"
        dest = ", ".join(sorted(lab_out)) if lab_out else "unlabelled wallet(s)"
        lines.append([f"Sent to {dest}" + (" (exchange: likely sale)" if ex_out else ""), ""])
        top = max(ins, key=ins.get) if ins else None
        if top:
            lines.append([f"Old wallet {short(top)}", ADDR_URL.format(top)])
        lines.append([f"View transaction {short(txid)}", TX_URL.format(txid)])
        return Alert("", "whale", title, lines)

    # Plain large transfer
    if moved >= cfg.min_tx_btc:
        frm = ", ".join(sorted(lab_in)) or "an unlabelled wallet"
        to = ", ".join(sorted(lab_out)) or "an unlabelled wallet"
        title = f"{btc(moved)} BTC transferred{usd_txt}"
        lines.append([f"From {frm} to {to}", ""])
        if total - moved >= 1:
            lines.append([f"Plus {btc(total - moved)} BTC returned to the sender as change", ""])
        lines.append([f"View transaction {short(txid)}", TX_URL.format(txid)])
        return Alert("", "whale", title, lines)
    return None
