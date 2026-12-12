"""Lightweight SQLite persistence for benchmark runs and Fog/Cloud control event logs."""

from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
from typing import List

# Local embedded SQLite database file (serverless, works 100% offline on a Fog Node)
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "ems_fog.db"


# === [1] DATABASE INITIALIZATION (DDL — 2 Normalized Tables) ===
# Creates 'benchmark_runs' (24h experiment history) and 'control_events' (decision audit log).
def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS benchmark_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                house_id TEXT NOT NULL,
                dataset_file TEXT NOT NULL,
                threshold_w REAL NOT NULL,
                fog_avg_latency_ms REAL NOT NULL,
                cloud_avg_latency_ms REAL NOT NULL,
                bandwidth_savings_pct REAL NOT NULL,
                cost_savings_pct REAL NOT NULL,
                summary_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS control_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                sim_timestamp TEXT NOT NULL,
                mode TEXT NOT NULL,
                action TEXT NOT NULL
            )
            """
        )
        conn.commit()


# === [2] SAVE BENCHMARK RESULT (Parameterized INSERT — SQL Injection Safe) ===
def save_benchmark_run(result: dict) -> int:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO benchmark_runs (
                created_at, house_id, dataset_file, threshold_w,
                fog_avg_latency_ms, cloud_avg_latency_ms,
                bandwidth_savings_pct, cost_savings_pct, summary_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                result["house_id"],
                result["dataset_file"],
                result["threshold_w"],
                result["fog"]["avg_latency_ms"],
                result["cloud"]["avg_latency_ms"],
                result["comparison"]["bandwidth_savings_pct"],
                result["comparison"]["cost_savings_fog_pct"],
                json.dumps(result),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


# === [3] QUERY RECENT BENCHMARK HISTORY (SELECT with ORDER BY & LIMIT) ===
def list_benchmark_runs(limit: int = 10) -> List[dict]:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, created_at, house_id, dataset_file, threshold_w,
                   fog_avg_latency_ms, cloud_avg_latency_ms,
                   bandwidth_savings_pct, cost_savings_pct
            FROM benchmark_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


# === [4] LOG INDIVIDUAL CONTROL EVENT (Audit Trail) ===
def log_control_event(sim_timestamp: str, mode: str, action: str) -> None:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO control_events (created_at, sim_timestamp, mode, action) VALUES (?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), sim_timestamp, mode, action),
        )
        conn.commit()
