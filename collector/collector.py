"""TAO Watch collector — read-only Finney metagraph snapshots -> SQLite.

Proven against live mainnet 2 Dec 2026 (bittensor 11.3.7):
  Client("finney") + bt.metagraph.fetch(client, netuid, commitments=False)
  returns a full Metagraph; neurons carry consensus/trust/incentive/
  emission/rank/dividends/last_update/validator_permit/total_stake(alpha).

Usage:
    python -m collector.collector --db data/tao-watch.db [--netuids 1,64] [--max-netuid 256] [--concurrency 8]
No wallet, no keys, no transactions — reads only.
"""
import argparse
import asyncio
import sqlite3
from datetime import datetime, timezone

import bittensor as bt
from bittensor.client import Client

from . import anomalies

SCHEMA_PATH = __file__.rsplit("/", 1)[0] + "/schema.sql"


def stake_amount(neu, netuid):
    """Stake in the subnet's native unit: TAO for netuid 0 (root), alpha else.
    (bittensor Balance raises UnitMismatchError on the wrong accessor.)"""
    if netuid == 0:
        return float(neu.total_stake.tao)
    return float(neu.total_stake.alpha)


def num(x):
    """float() for plain numbers and bittensor Balance objects (TAO- or
    alpha-denominated). Returns None for None."""
    if x is None:
        return None
    # NB: do NOT use hasattr() here — Balance.tao/.alpha are properties that
    # raise UnitMismatchError (not AttributeError) for the wrong unit, and
    # hasattr only swallows AttributeError.
    for attr in ("tao", "alpha"):
        try:
            return float(getattr(x, attr))
        except Exception:
            continue
    return float(x)


def neuron_dict(neu, total_stake, netuid):
    stake = stake_amount(neu, netuid)
    return {
        "uid": int(neu.uid),
        "hotkey": str(neu.hotkey),
        "coldkey": str(neu.coldkey),
        "stake_alpha": stake,
        "stake_share": stake / total_stake if total_stake else 0.0,
        "consensus": num(neu.consensus),
        "trust": num(neu.trust),
        "incentive": num(neu.incentive),
        "dividends": num(neu.dividends),
        "emission": num(neu.emission),
        "rank": num(neu.rank),
        "validator_permit": 1 if neu.validator_permit else 0,
        "last_update": int(neu.last_update) if neu.last_update is not None else None,
        "active": 1 if neu.active else 0,
    }


async def fetch_one(client, netuid, sem):
    async with sem:
        try:
            mg = await bt.metagraph.fetch(client, netuid, commitments=False)
        except Exception as exc:  # subnet missing, pruned, or transient
            print(f"  netuid {netuid}: fetch failed ({type(exc).__name__})")
            return None
        if mg is None:
            return None
        return mg


async def sweep(max_netuid, concurrency):
    client = Client("finney")
    await client.connect()
    block = await client.block()
    print(f"connected — head block {block}")
    sem = asyncio.Semaphore(concurrency)
    results = await asyncio.gather(
        *(fetch_one(client, n, sem) for n in range(max_netuid + 1))
    )
    return block, [mg for mg in results if mg is not None]


def store(db_path, block, metagraphs):
    conn = sqlite3.connect(db_path)
    conn.executescript(open(SCHEMA_PATH).read())
    now = datetime.now(timezone.utc).isoformat()
    n_alerts = 0
    for mg in metagraphs:
        neurons = []
        stakes = [stake_amount(n, mg.netuid) for n in mg.neurons]
        total = sum(stakes) or 1.0
        for neu in mg.neurons:
            neurons.append(neuron_dict(neu, total, mg.netuid))
        conc = anomalies.concentration_metrics(stakes)
        med_cons = anomalies.median([n["consensus"] for n in neurons])
        med_trust = anomalies.median([n["trust"] for n in neurons])
        stale = sum(
            1 for n in neurons
            if n["validator_permit"] and n["last_update"] is not None
            and block - n["last_update"] > anomalies.STALE_BLOCKS
        )
        stale_share = stale / max(1, len(neurons))
        score = anomalies.health_score(conc, med_cons, med_trust, stale_share)
        conn.execute(
            """INSERT OR REPLACE INTO snapshots
               (netuid, block, name, tempo, neurons, total_stake_native, stake_unit,
                top1_share, top10_share, hhi, median_consensus, median_trust,
                health_score, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mg.netuid, block, mg.name, mg.tempo, len(neurons), total, "TAO" if mg.netuid == 0 else "alpha",
             conc["top1_share"], conc["top10_share"], conc["hhi"],
             med_cons, med_trust, score, now),
        )
        conn.executemany(
            """INSERT OR REPLACE INTO neurons
               (netuid, block, uid, hotkey, coldkey, stake_alpha, stake_share,
                consensus, trust, incentive, dividends, emission, rank,
                validator_permit, last_update, active)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [(mg.netuid, block, n["uid"], n["hotkey"], n["coldkey"],
              n["stake_alpha"], n["stake_share"], n["consensus"], n["trust"],
              n["incentive"], n["dividends"], n["emission"], n["rank"],
              n["validator_permit"], n["last_update"], n["active"])
             for n in neurons],
        )
        for kind, sev, title, detail in anomalies.detect_alerts(
                mg.netuid, block, neurons, conc, med_cons, mg.tempo):
            conn.execute(
                """INSERT INTO alerts
                   (netuid, block, kind, severity, title, detail, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (mg.netuid, block, kind, sev, title, detail, now),
            )
            n_alerts += 1
        for cluster in anomalies.copy_clusters(neurons):
            conn.execute(
                """INSERT INTO alerts
                   (netuid, block, kind, severity, title, detail, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (mg.netuid, block, "COPY_CLUSTER", "info",
                 f"Near-identical top-validator profiles: uids {cluster}",
                 "Weight-copying PROXY only — near-identical "
                 "(incentive, rank, dividends) vectors. Investigate, "
                 "do not accuse.", now),
            )
            n_alerts += 1
        print(f"  netuid {mg.netuid} {mg.name!r}: {len(neurons)} neurons, "
              f"top1 {conc['top1_share']:.0%}, health {score}")
    conn.commit()
    conn.close()
    return len(metagraphs), n_alerts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/tao-watch.db")
    ap.add_argument("--max-netuid", type=int, default=256)
    ap.add_argument("--concurrency", type=int, default=8)
    args = ap.parse_args()
    block, metagraphs = asyncio.run(sweep(args.max_netuid, args.concurrency))
    n_sub, n_alerts = store(args.db, block, metagraphs)
    print(f"done: {n_sub} subnets @ block {block}, {n_alerts} alerts -> {args.db}")


if __name__ == "__main__":
    main()
