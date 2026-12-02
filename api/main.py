"""TAO Watch API — FastAPI over the collector's SQLite snapshot DB (read-only)."""
import os
import sqlite3

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

DB = os.environ.get("TAO_WATCH_DB", "data/tao-watch.db")
WEB_DIR = os.path.join(os.path.dirname(__file__), "..", "web")

app = FastAPI(title="TAO Watch API")


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


@app.get("/api/health")
def health():
    conn = db()
    row = conn.execute(
        "SELECT MAX(block) AS block, COUNT(DISTINCT netuid) AS subnets "
        "FROM snapshots").fetchone()
    conn.close()
    return {"status": "ok", "block": row["block"], "subnets": row["subnets"]}


@app.get("/api/subnets")
def subnets():
    """Latest snapshot per subnet, worst health first."""
    conn = db()
    rows = conn.execute(
        """SELECT s.* FROM snapshots s
           INNER JOIN (SELECT netuid, MAX(block) AS b FROM snapshots GROUP BY netuid) m
           ON s.netuid = m.netuid AND s.block = m.b
           ORDER BY s.health_score ASC""").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.get("/api/subnets/{netuid}")
def subnet(netuid: int):
    conn = db()
    snap = conn.execute(
        "SELECT * FROM snapshots WHERE netuid=? ORDER BY block DESC LIMIT 1",
        (netuid,)).fetchone()
    if snap is None:
        conn.close()
        raise HTTPException(404, "subnet not in snapshot DB")
    neurons = conn.execute(
        """SELECT * FROM neurons WHERE netuid=? AND block=?
           ORDER BY stake_alpha DESC LIMIT 100""",
        (netuid, snap["block"])).fetchall()
    alerts = conn.execute(
        "SELECT * FROM alerts WHERE netuid=? AND block=? ORDER BY id",
        (netuid, snap["block"])).fetchall()
    conn.close()
    return {"snapshot": dict(snap),
            "neurons": [dict(r) for r in neurons],
            "alerts": [dict(r) for r in alerts]}


@app.get("/api/alerts")
def alerts(severity: str | None = None, limit: int = 100):
    conn = db()
    q = ("SELECT * FROM alerts WHERE block = (SELECT MAX(block) FROM snapshots)"
         + (" AND severity=?" if severity else "") + " ORDER BY id DESC LIMIT ?")
    params = ([severity] if severity else []) + [limit]
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
