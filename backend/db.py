# -*- coding: utf-8 -*-
"""SQLite · 纺织印染色牢度台."""
from __future__ import annotations

import os
import sqlite3
import uuid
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
    updated_at TEXT NOT NULL,
    last_reject_reason TEXT,
    last_reject_at TEXT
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
-- 染程切流账册（Form A）：定方切流锁、轧染放行、试配当场拒回、争用冲突逐笔入账。
CREATE TABLE IF NOT EXISTS flow_cutover (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ledger_no TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    decision TEXT NOT NULL,
    lot_no TEXT NOT NULL,
    recipe_no TEXT,
    run_no TEXT,
    reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);
-- 同坯布批物理兜底：同一 lot 至多一条「轧染中」，双路争用不可能双落。
CREATE UNIQUE INDEX IF NOT EXISTS ux_pad_run_active_lot
    ON pad_run(lot_no) WHERE status = '轧染中';
CREATE INDEX IF NOT EXISTS idx_flow_cutover_lot ON flow_cutover(lot_no, id DESC);
CREATE INDEX IF NOT EXISTS idx_pad_run_lot_status ON pad_run(lot_no, status);
"""

BUSINESS_TABLES = (
    "cloth_lot", "dye_recipe", "pad_run", "wash_fast", "rub_fast",
    "light_fast", "delta_grade", "shade_card",
)

LEDGER_TABLES = ("flow_cutover",)

# 旧库平滑迁移：CREATE TABLE IF NOT EXISTS 不会为已存在的 pad_run 补列。
_PAD_RUN_ADDED_COLUMNS = (
    ("last_reject_reason", "TEXT"),
    ("last_reject_at", "TEXT"),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(pad_run)").fetchall()}
    for col, decl in _PAD_RUN_ADDED_COLUMNS:
        if col not in cols:
            conn.execute(f"ALTER TABLE pad_run ADD COLUMN {col} {decl}")


def ensure_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA_SQL)
        _migrate(conn)
        conn.commit()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    ensure_db()
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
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


def append_cutover(
    *,
    kind: str,
    decision: str,
    lot_no: str,
    reason: str = "",
    actor: str = "system",
    recipe_no: str | None = None,
    run_no: str | None = None,
    ledger_no: str | None = None,
) -> dict[str, Any]:
    """写入染程切流账册一笔（定方切流 / 开车放行 / 试配拒回 / 争用冲突）。"""
    ts = now_iso()
    if not ledger_no:
        ledger_no = f"FL-{kind.upper()}-{ts.replace('-', '').replace(':', '').replace('T', '')[:14]}-{uuid.uuid4().hex[:8]}"
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO flow_cutover(ledger_no, kind, decision, lot_no, recipe_no, run_no, reason, actor, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (ledger_no, kind, decision, lot_no, recipe_no, run_no, reason, actor, ts),
        )
        conn.commit()
        entry_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM flow_cutover WHERE id=?", (entry_id,)).fetchone()
    return dict(row) if row else {"id": entry_id, "ledger_no": ledger_no}


def list_cutover(limit: int = 50, lot_no: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM flow_cutover WHERE 1=1"
    args: list[Any] = []
    if lot_no:
        sql += " AND lot_no=?"
        args.append(lot_no)
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def latest_cutover(lot_no: str | None = None, kind: str | None = None, run_no: str | None = None) -> dict[str, Any] | None:
    sql = "SELECT * FROM flow_cutover WHERE 1=1"
    args: list[Any] = []
    if lot_no:
        sql += " AND lot_no=?"
        args.append(lot_no)
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    if run_no:
        sql += " AND run_no=?"
        args.append(run_no)
    sql += " ORDER BY id DESC LIMIT 1"
    with connect() as conn:
        r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


def count_table(table: str) -> int:
    if table not in BUSINESS_TABLES and table not in LEDGER_TABLES and table != "audit_trail":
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
