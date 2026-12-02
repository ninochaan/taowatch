"""TAO Watch anomaly engine — pure functions over a fetched metagraph.

Inputs are plain dicts built by collector.py from `bittensor.metagraph.fetch`
output, so this module is unit-testable without chain access.

All thresholds are documented in one place; tune them in M3.
"""
import math

# --- thresholds -----------------------------------------------------------
TOP1_CRITICAL = 0.50   # one neuron holds >50% of alpha stake
TOP1_WATCH = 0.35
TOP10_WATCH = 0.80
CONSENSUS_OUTLIER_RATIO = 0.5   # neuron consensus < 50% of subnet median
STALE_BLOCKS = 360              # ~1 hour at 12s blocks (Finney tempo varies)
EMISSION_TRUST_GAP = 0.5        # emission rank high, trust rank low


def hhi(shares):
    """Herfindahl-Hirschman Index over stake shares (0..1)."""
    return sum(s * s for s in shares)


def concentration_metrics(stakes):
    """stakes: list of alpha-stake floats. Returns top1/top10 share + HHI."""
    total = sum(stakes) or 1.0
    ordered = sorted(stakes, reverse=True)
    shares = [s / total for s in ordered]
    return {
        "total": total,
        "top1_share": shares[0] if shares else 0.0,
        "top10_share": sum(shares[:10]),
        "hhi": hhi(shares),
    }


def health_score(conc, median_consensus, median_trust, stale_share):
    """0..100 composite. Higher = healthier. Weights documented in DEV-PLAN."""
    score = 100.0
    score -= min(40.0, conc["top1_share"] * 60.0)          # concentration penalty
    score -= min(20.0, conc["hhi"] * 40.0)                # HHI penalty
    score -= max(0.0, (0.75 - (median_consensus or 0.0))) * 20.0
    score -= max(0.0, (0.75 - (median_trust or 0.0))) * 10.0
    score -= min(10.0, stale_share * 50.0)                # staleness penalty
    return round(max(0.0, min(100.0, score)), 1)


def median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    n = len(vals)
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def detect_alerts(netuid, block, neurons, conc, med_consensus, tempo=100):
    """neurons: list of dicts (see collector.neuron_dict). Returns alert dicts.

    Calibration notes (from the live 2 Dec 2026 sweep):
    - Many permit holders never set weights; staleness only matters for
      HIGH-STAKE validators, so the stale rule requires top-20 stake AND a
      lag of >10 tempos. A flat 360-block threshold flooded the feed.
    - The top-10 alert is suppressed when the top-1 alert already fires.
    """
    alerts = []
    if conc["top1_share"] >= TOP1_CRITICAL:
        alerts.append(("STAKE_CONCENTRATION", "critical",
                       f"Top neuron holds {conc['top1_share']:.0%} of alpha stake",
                       f"Single-uid dominance on netuid {netuid}: top-1 share "
                       f"{conc['top1_share']:.1%}, HHI {conc['hhi']:.3f}."))
    elif conc["top1_share"] >= TOP1_WATCH:
        alerts.append(("STAKE_CONCENTRATION", "watch",
                       f"Top neuron holds {conc['top1_share']:.0%} of alpha stake",
                       f"Elevated concentration on netuid {netuid}."))
    if conc["top10_share"] >= TOP10_WATCH and conc["top1_share"] < TOP1_CRITICAL:
        alerts.append(("STAKE_CONCENTRATION", "watch",
                       f"Top 10 neurons hold {conc['top10_share']:.0%} of stake",
                       "Emission is decided by a small set of uids."))

    top20 = {n["uid"] for n in
             sorted(neurons, key=lambda n: n["stake_share"], reverse=True)[:20]}
    stale_floor = max(STALE_BLOCKS, 10 * (tempo or 100))
    # Root subnet (netuid 0) is excluded: its validators vote on subnet
    # weights via root voting, so last_update is not comparable there —
    # the live sweep showed ALL of root's top-20 "stale" by 500k+ blocks,
    # which is the mechanism, not an anomaly.

    for neu in neurons:
        share = neu["stake_share"]
        cons = neu["consensus"]
        # Consensus outlier: meaningful stake, consensus far below median.
        if (share >= 0.01 and med_consensus and cons is not None
                and cons < med_consensus * CONSENSUS_OUTLIER_RATIO):
            alerts.append(("CONSENSUS_OUTLIER", "watch",
                           f"uid {neu['uid']} holds {share:.1%} stake at "
                           f"consensus {cons:.2f} (median {med_consensus:.2f})",
                           f"Hotkey {neu['hotkey'][:16]}... — high stake, "
                           "low agreement with the subnet."))
        # Stale validator: only meaningful for HIGH-STAKE permit holders.
        # Most permit holders never set weights; flagging all of them is noise.
        if (netuid != 0 and neu["validator_permit"] and neu["uid"] in top20
                and neu["last_update"] is not None):
            lag = block - neu["last_update"]
            if lag > stale_floor:
                alerts.append(("STALE_VALIDATOR", "watch",
                               f"uid {neu['uid']} (top-20 validator) stale for "
                               f"{lag} blocks (~{lag // max(1, tempo)} tempos)",
                               f"Hotkey {neu['hotkey'][:16]}... holds "
                               f"{neu['stake_share']:.1%} of stake and last "
                               f"updated at block {neu['last_update']}."))
        # Emission / trust mismatch: paid well, trusted little.
        if (neu["emission"] and neu["trust"] is not None
                and neu["emission"] > 0 and neu["trust"] < EMISSION_TRUST_GAP
                and neu["rank"] is not None and neu["rank"] > 0.5):
            alerts.append(("EMISSION_MISMATCH", "info",
                           f"uid {neu['uid']} emits with trust "
                           f"{neu['trust']:.2f} and rank {neu['rank']:.2f}",
                           "High emission relative to trust — worth a look, "
                           "not a verdict."))
    return alerts


def copy_clusters(neurons, top_n=10):
    """Weight-copying PROXY (not proof): top validators whose
    (incentive, rank, dividends) vectors are near-identical.
    Only neurons with real activity (incentive or rank > 0.01) are clustered —
    otherwise every zero-profile neuron collapses into one false cluster.
    Returns a list of clusters (lists of uids). Investigate, don't accuse."""
    active = [n for n in neurons
              if (n["incentive"] or 0) > 0.01 or (n["rank"] or 0) > 0.01]
    tops = sorted(active, key=lambda n: n["stake_share"], reverse=True)[:top_n]
    clusters, used = [], set()
    for i, a in enumerate(tops):
        if a["uid"] in used:
            continue
        group = [a["uid"]]
        for b in tops[i + 1:]:
            if b["uid"] in used:
                continue
            d = math.dist(
                (a["incentive"] or 0, a["rank"] or 0, a["dividends"] or 0),
                (b["incentive"] or 0, b["rank"] or 0, b["dividends"] or 0),
            )
            if d < 0.01:
                group.append(b["uid"])
                used.add(b["uid"])
        if len(group) > 1:
            clusters.append(group)
            used.add(a["uid"])
    return clusters
