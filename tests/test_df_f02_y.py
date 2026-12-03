# -*- coding: utf-8 -*-
"""df-f02 争用失败测（y）：同一坯布批两端同时开车，不得双成、不得落下两条「轧染中」。

覆盖三条收口：
  1. 同一开车笺被多线程并发 start_run：恰好一成，其余 PadDriveConflict；
  2. 同一坯布批两张开车笺被两端并发开车：全批恰好一条轧染中，落败笺保持待开；
  3. 并发走通用状态口 /api/pads/{id}/status（待开→轧染中）同样被原子闸收口；
  4. 数据库部分唯一索引兜底：pad_run(lot_no) WHERE status='轧染中' 物理上不允许双落。

HTTP 双请求实跑脚本：scripts/race_df_pad_02.py（对真实 Waitress 服务并发）。

本文件先于实现编写：首跑必须红。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import count_table  # noqa: E402
from seed import seed_data  # noqa: E402
from services import cloth_svc, pad_svc, recipe_svc  # noqa: E402

RACE_LOT = "LOT-RACE02"
RACE_RECIPE = "RC-RACE02"
ACTOR = "race-end"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "dyefast.sqlite3")
    db.ensure_db()
    seed_data()
    return db


@pytest.fixture
def race_lot(env):
    """争用批：坯布已点收 + 配方已定方（闸口放行）+ 两张待开开车笺（两端各持一笺）。"""
    cloth_svc.create_item(
        {"lot_no": RACE_LOT, "fabric": "涤棉府绸", "gsm": 120.0, "status": "已点收", "note": "y 争用"},
        ACTOR,
    )
    recipe_svc.create_item(
        {"recipe_no": RACE_RECIPE, "lot_no": RACE_LOT, "dye_code": "RACE-RED",
         "status": "定方", "note": "y 争用正式方"},
        ACTOR,
    )
    p1 = pad_svc.create_item({
        "run_no": "PAD-RACE-1", "lot_no": RACE_LOT, "recipe_no": RACE_RECIPE,
        "speed_mpm": 20.0, "status": "待开",
    }, ACTOR)
    p2 = pad_svc.create_item({
        "run_no": "PAD-RACE-2", "lot_no": RACE_LOT, "recipe_no": RACE_RECIPE,
        "speed_mpm": 22.0, "status": "待开",
    }, ACTOR)
    return {"lot": RACE_LOT, "ticket1": p1["id"], "ticket2": p2["id"], "seed_pad_count": 4}


def _active_runs(lot_no: str) -> list[dict]:
    return [r for r in pad_svc.list_items() if r["lot_no"] == lot_no and r["status"] == "轧染中"]


def test_同一开车笺四端并发_恰好一成三拒(env, race_lot):
    """同一笺号被四个端同时点开车：原子认领 + 状态条件更新保证只有一个成功。"""
    tid = race_lot["ticket1"]
    outcomes: list[tuple[str, str]] = []
    barrier = threading.Barrier(4)
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            item = pad_svc.start_run(tid, ACTOR)
            with lock:
                outcomes.append(("ok", str(item["status"])))
        except pad_svc.PadDriveConflict as exc:
            with lock:
                outcomes.append(("conflict", exc.code))
        except Exception as exc:  # 任何其他异常都视为争用收口失败
            with lock:
                outcomes.append(("other", f"{type(exc).__name__}:{exc}"))

    threads = [threading.Thread(target=worker, name=f"race-same-{i}") for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert all(not t.is_alive() for t in threads), "并发线程未结束"

    oks = [o for o in outcomes if o[0] == "ok"]
    conflicts = [o for o in outcomes if o[0] == "conflict"]
    others = [o for o in outcomes if o[0] == "other"]
    assert others == [], outcomes
    assert len(oks) == 1, outcomes
    assert len(conflicts) == 3, outcomes

    assert pad_svc.get_item(tid)["status"] == "轧染中"
    active = _active_runs(RACE_LOT)
    assert len(active) == 1
    assert active[0]["id"] == tid
    # 没有多出任何正式笺
    assert count_table("pad_run") == race_lot["seed_pad_count"] + 2
    # 账册：恰好一条放行；冲突尝试有账可剔
    allows = db.list_cutover(kind="pad_drive_allow", lot_no=RACE_LOT)
    assert len(allows) == 1


def test_同批两张笺两端并发_全批只落一条轧染中(env, race_lot):
    """任务书原景：两端同时给同一坯布批开车（各持一笺）→ 不得双成两条轧染中。"""
    ids = [race_lot["ticket1"], race_lot["ticket2"]]
    outcomes: list[tuple[int, str]] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def worker(idx: int) -> None:
        barrier.wait()
        try:
            pad_svc.start_run(ids[idx], ACTOR)
            with lock:
                outcomes.append((idx, "ok"))
        except pad_svc.PadDriveConflict:
            with lock:
                outcomes.append((idx, "conflict"))
        except Exception as exc:
            with lock:
                outcomes.append((idx, f"other:{type(exc).__name__}"))

    threads = [threading.Thread(target=worker, args=(i,), name=f"race-lot-{i}") for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert all(not t.is_alive() for t in threads)

    results = dict(outcomes)
    assert sorted(results.keys()) == [0, 1]
    assert sum(1 for v in results.values() if v == "ok") == 1, outcomes
    assert sum(1 for v in results.values() if v == "conflict") == 1, outcomes

    active = _active_runs(RACE_LOT)
    assert len(active) == 1, [r["run_no"] for r in active]
    winner_id = active[0]["id"]
    loser_id = next(i for i in ids if i != winner_id)
    loser = pad_svc.get_item(loser_id)
    assert loser["status"] == "待开", f"落败笺被写成 {loser['status']}"
    # 全表仍只有种子 4 + 争用 2 条笺，无第三条开车记录
    assert count_table("pad_run") == race_lot["seed_pad_count"] + 2


def test_并发走通用状态口_待开改轧染中同样收口(env, race_lot):
    """StatusResource 背后的 update_status(..., '轧染中') 必须路由到同一原子开车闸。"""
    tid = race_lot["ticket1"]
    outcomes: list[str] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            item = pad_svc.update_status(tid, "轧染中", ACTOR)
            with lock:
                outcomes.append(f"ok:{item['status']}")
        except pad_svc.PadDriveConflict as exc:
            with lock:
                outcomes.append(f"conflict:{exc.code}")
        except Exception as exc:
            with lock:
                outcomes.append(f"other:{type(exc).__name__}")

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert sorted(outcomes) == ["conflict:drive_conflict", "ok:轧染中"], outcomes
    assert pad_svc.get_item(tid)["status"] == "轧染中"
    assert len(_active_runs(RACE_LOT)) == 1


def test_数据库部分唯一索引_物理禁止同批两条轧染中(env, race_lot):
    """兜底防线：绕过服务直接写两条同批「轧染中」必须被 SQLite 部分唯一索引拒绝。"""
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO pad_run(run_no, lot_no, recipe_no, speed_mpm, status, note, actor, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("PAD-DB-DUP-1", RACE_LOT, RACE_RECIPE, 20.0, "轧染中", "db兜底", "test",
                 db.now_iso(), db.now_iso()),
            )
            conn.commit()
            conn.execute(
                "INSERT INTO pad_run(run_no, lot_no, recipe_no, speed_mpm, status, note, actor, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("PAD-DB-DUP-2", RACE_LOT, RACE_RECIPE, 20.0, "轧染中", "db兜底", "test",
                 db.now_iso(), db.now_iso()),
            )
            conn.commit()
    # 已落布/待开不受该索引限制（换轨后允许同批新笺）
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO pad_run(run_no, lot_no, recipe_no, speed_mpm, status, note, actor, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("PAD-DB-IDLE", RACE_LOT, RACE_RECIPE, 20.0, "待开", "db兜底", "test",
             db.now_iso(), db.now_iso()),
        )
        conn.commit()
    # 种子 4 + 争用两笺 2 + 成功的 DUP-1 1 + 待开 IDLE 1 = 8；DUP-2 被唯一索引回滚
    assert count_table("pad_run") == race_lot["seed_pad_count"] + 4
