-- TAO Watch snapshot store (SQLite)
CREATE TABLE IF NOT EXISTS snapshots (
    netuid      INTEGER NOT NULL,
    block       INTEGER NOT NULL,
    name        TEXT,
    tempo       INTEGER,
    neurons     INTEGER NOT NULL,
    total_stake_native REAL NOT NULL,
    stake_unit TEXT NOT NULL,
    top1_share  REAL NOT NULL,
    top10_share REAL NOT NULL,
    hhi         REAL NOT NULL,
    median_consensus REAL,
    median_trust REAL,
    health_score REAL,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (netuid, block)
);
CREATE TABLE IF NOT EXISTS neurons (
    netuid      INTEGER NOT NULL,
    block       INTEGER NOT NULL,
    uid         INTEGER NOT NULL,
    hotkey      TEXT NOT NULL,
    coldkey     TEXT,
    stake_alpha REAL NOT NULL,
    stake_share REAL NOT NULL,
    consensus   REAL,
    trust       REAL,
    incentive   REAL,
    dividends   REAL,
    emission    REAL,
    rank        REAL,
    validator_permit INTEGER NOT NULL,
    last_update INTEGER,
    active      INTEGER NOT NULL,
    PRIMARY KEY (netuid, block, uid)
);
CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    netuid      INTEGER NOT NULL,
    block       INTEGER NOT NULL,
    kind        TEXT NOT NULL,   -- STAKE_CONCENTRATION | CONSENSUS_OUTLIER | STALE_VALIDATOR | EMISSION_MISMATCH | COPY_CLUSTER
    severity    TEXT NOT NULL,   -- info | watch | critical
    title       TEXT NOT NULL,
    detail      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_netuid ON alerts(netuid, block);
CREATE INDEX IF NOT EXISTS idx_snapshots_block ON snapshots(block);
