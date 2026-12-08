# BTC Flow Watch

Sends you alerts for three things:

- **ETF Flows**: daily net buying or selling by US spot Bitcoin ETFs (IBIT, FBTC, GBTC, BTC, ARKB), in US$ and approximate BTC.
- **Whale Transfers**: single transfers of 1,000+ BTC, coins untouched for 5+ years moving again, and big flows into or out of known exchange wallets.
- **Corporate Treasury Moves**: holdings changes for Strategy, Strive, Twenty One Capital and Metaplanet, plus new SEC 8-K filings that mention bitcoin.

Each alert is sent once. Repeats are blocked by a small database (`data/state.db`).

## How it works

```
every 15 min ──► watcher run
                 ├─ etf.py       Farside table  ──────────────┐
                 ├─ treasury.py  CoinGecko company holdings ──┤
                 ├─ edgar.py     SEC 8-K filings  ────────────┼─► state.db (dedup + outbox) ─► notify.py ─► Telegram / Discord / Slack / email
                 └─ onchain.py   new blocks via mempool.space ┘
                                 (blockstream.info as backup)
```

| Stream | Source | Cost | How fresh |
|---|---|---|---|
| Whale transfers | mempool.space, blockstream.info as backup | Free | One block behind, about 10 to 25 min |
| Exchange flows | Same, matched against `data/labels.json` | Free | Same |
| Dormant coins | Same, checks when the moved coins were last spent | Free | Same |
| ETF flows | Farside Investors table | Free | Once a day, after US close (morning in Sydney) |
| Treasuries | CoinGecko companies treasury list | Free (optional free key) | Hours to a day after a filing |
| SEC 8-Ks | SEC EDGAR | Free | Minutes after filing |

## Folder layout

```
btc-flow-watcher/
├── .env.example            settings template (copy to .env)
├── .github/workflows/      runs it every 15 min on GitHub, free
├── data/labels.json        known exchange and government wallets
├── data/state.db           created on first run: what was already sent
├── requirements.txt
├── tests/test_offline.py   checks everything with fake data, no internet needed
└── watcher/
    ├── __main__.py         commands: run, loop, test
    ├── config.py           reads settings
    ├── db.py               dedup, outbox, saved state
    ├── net.py              retries, pacing, provider failover
    ├── alerts.py           message layout per channel
    ├── notify.py           Telegram, Discord, Slack, email
    └── sources/            etf.py, onchain.py, treasury.py, edgar.py
```

## Setup option A: GitHub (recommended, runs 24/7, no computer needed)

1. **Make a GitHub account** at github.com if you don't have one.
2. **New repository**: click **+**, then **New repository**. Name it `btc-flow-watcher`.
   - **Public** gets unlimited free run time. Your secrets stay hidden, but anyone can see the code and the list of alerts already sent.
   - **Private** gets 2,000 free minutes a month. Change `*/15` to `*/30` in `.github/workflows/watch.yml` to stay inside that.
3. **Upload the files**: on the new repo page click **uploading an existing file** and drag in everything from this folder.
   - The `.github` folder is hidden on a Mac. In Finder press **Cmd + Shift + .** to show it.
4. **Create your Telegram bot**:
   - In Telegram, message **@BotFather**, send `/newbot` and follow the prompts. Copy the token it gives you.
   - Send any message to your new bot.
   - Open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser. Find `"chat":{"id":` and copy the number.
5. **Add your secrets**: in the repo go to **Settings > Secrets and variables > Actions > New repository secret**. Add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `SEC_USER_AGENT`, set to your name and email, for example `Parv Navanathan you@email.com`. The SEC requires this.
   - For Discord, Slack or email instead, add the matching names from `.env.example`.
6. **Optional thresholds**: on the **Variables** tab, add for example `MIN_TX_BTC` = `500`.
7. **Turn it on**: open the **Actions** tab, enable workflows, click **BTC Flow Watch**, then **Run workflow**. Alerts arrive within a few minutes. After that it runs on its own.

## Setup option B: your Mac (good for testing)

```bash
cd ~/Downloads/btc-flow-watcher
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then open .env and fill it in
python -m watcher test      # sends a sample alert
python -m watcher run       # one real check
python -m watcher loop 600  # keeps checking every 10 minutes while the Mac is awake
```

## What to expect

- **First run is quiet.** It records the current state, ETF day and filings, then alerts only on what is new from the next run onwards. The latest ETF day is sent once straight away.
- **Exchange detection is only as good as `data/labels.json`.** It ships with wallets checked on 8 Dec 2026: Binance, Bitfinex, Robinhood, Tether and two US Government wallets. Coinbase isn't included yet, because it spreads coins across many changing addresses. Add any wallet from Arkham in the same format.
- **Problems with a source** arrive as a "Data source problems" alert, at most once per source per day.

## Run the tests

```bash
python tests/test_offline.py
```
