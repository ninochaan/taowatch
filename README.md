# TAO Watch — Subnet Health & Consensus Anomaly Monitor

**2026 Bittensor Global Hackathon · Track 2 — Developer Tools & Infrastructure**

TAO Watch gives builders real-time visibility into Bittensor subnet health,
emissions, rankings, and **consensus anomalies** — computed live from Finney
mainnet metagraphs, with no API key, no wallet, and no third-party indexer.

Built during the hackathon (27 Nov 2026 – 12 Jan 2027). All code in this repo
is new work for this event.

## What it detects
- **Stake concentration** — top-1 / top-10 share and HHI per subnet (e.g. SN1 Apex:
  one neuron holds ~77% of alpha stake at the time of writing).
- **Consensus outliers** — high-stake neurons whose consensus is far below the subnet median.
- **Stale validators** — `validator_permit` holders whose `last_update` lags the chain head.
- **Emission / trust mismatch** — high emission with low trust or incentive rank.
- **Weight-copying proxy** — clusters of top validators with near-identical
  (incentive, rank, dividends) profiles, flagged as "investigate", never as proof.

## Architecture
```
collector (async Python, bittensor SDK) -> SQLite snapshots
    -> FastAPI (/api/subnets, /api/subnets/{netuid}, /api/alerts)
    -> static web dashboard (overview, drill-down, alerts feed, trends)
```
Chain access is **read-only**: the collector only calls `metagraph.fetch`
against the public Finney endpoint. No wallet, no transactions, no keys.

## Quickstart
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
# 1. Collect a snapshot sweep (all subnets, ~1-2 min with concurrency 8)
python -m collector.collector --db data/tao-watch.db
# 2. Serve the API + dashboard
uvicorn api.main:app --host 0.0.0.0 --port 8000
# 3. Open http://localhost:8000
```

## Layout
- `collector/` — chain poller + anomaly engine + SQLite schema
- `api/` — FastAPI service over the snapshot DB
- `web/` — static dashboard (no build step)
- `docs/` — demo video plan

## License
MIT.
