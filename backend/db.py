# -*- coding: utf-8 -*-
"""SQLite · 纺织印染色牢度台."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(os.environ.get("DYEFAST_DATA", "/data"))
DB_PATH = DATA_DIR / "dyefast.sqlite3"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cloth_lot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot_no TEXT NOT NULL UNIQUE,
    fabric TEXT NOT NULL,
    gsm REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '待点收',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dye_recipe (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    dye_code TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '试配',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pad_run (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    recipe_no TEXT NOT NULL,
    speed_mpm REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '待开',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wash_fast (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    grade REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '未测',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rub_fast (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    dry_grade REAL NOT NULL,
    wet_grade REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '未测',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS light_fast (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    hours REAL NOT NULL,
    grade REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '未测',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS delta_grade (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grade_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    de_cmc REAL NOT NULL,
    rank TEXT NOT NULL DEFAULT '待定',
    status TEXT NOT NULL DEFAULT '待判',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shade_card (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_no TEXT NOT NULL UNIQUE,
    lot_no TEXT NOT NULL,
    grade_no TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '草稿色卡',
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_trail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

BUSINESS_TABLES = (
    "cloth_lot", "dye_recipe", "pad_run", "wash_fast", "rub_fast",
    "light_fast", "delta_grade", "shade_card",
)

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def ensure_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()

@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    ensure_db()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def audit(entity: str, entity_id: int | None, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_trail(entity, entity_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (entity, entity_id, action, detail, actor, now_iso()),
        )
        conn.commit()

def count_table(table: str) -> int:
    if table not in BUSINESS_TABLES and table != "audit_trail":
        raise ValueError(f"未知表 {table}")
    with connect() as conn:
        return int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])

def table_status_histogram(table: str) -> dict[str, int]:
    if table not in BUSINESS_TABLES:
        raise ValueError(f"未知表 {table}")
    with connect() as conn:
        rows = conn.execute(f"SELECT status, COUNT(*) AS c FROM {table} GROUP BY status").fetchall()
    return {str(r["status"]): int(r["c"]) for r in rows}

def recent_audit(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM audit_trail ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]

def health_snapshot() -> dict[str, Any]:
    return {
        "ok": True,
        "db": str(DB_PATH),
        "counts": {t: count_table(t) for t in BUSINESS_TABLES},
        "hist": {t: table_status_histogram(t) for t in BUSINESS_TABLES},
        "chain": "cloth→recipe→pad→wash/rub/light→grade→card",
    }
