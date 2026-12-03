# -*- coding: utf-8 -*-
"""df-f02 失败测甲（w）：试配偷开车 —— pad_svc 写口必须当场拒回刷。

场景锚点（LOT-朱红12）：
  cloth_lot   LOT-朱红12        涤棉府绸   待点收（种子背景）
  dye_recipe  RC-朱红-B         RED-B      试配   ← 未定方
  pad_run     PAD-04            LOT-朱红12 / RC-朱红-B  20m/min  待开

工程形态（已拍板 Form A）：定方切流锁写入染程切流账册（flow_cutover），
开车写口经 dye_gate 联读正式集合（dye_recipe.status='定方'）；
试配配方点开车 → 当场拒回、不新增正式开车记录、拒因停在轧染详情条字段。

本文件先于实现编写：首跑必须红（start_run / PadDriveRejected / last_reject_reason
/ flow_cutover 均尚不存在），实现后转绿。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import count_table  # noqa: E402
from seed import seed_data  # noqa: E402
from services import cloth_svc, pad_svc, recipe_svc  # noqa: E402
from session_util import _ser  # noqa: E402

LOT = "LOT-朱红12"
RECIPE_TRIAL = "RC-朱红-B"
RUN_TICKET = "PAD-04"
ACTOR = "dispatcher"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """每个用例独立 SQLite 目录，绝不碰 /data 或开发库。"""
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "dyefast.sqlite3")
    db.ensure_db()
    seed_data()
    return db


def _row(table: str, **kw) -> dict:
    where = " AND ".join(f"{k}=?" for k in kw)
    with db.connect() as conn:
        r = conn.execute(f"SELECT * FROM {table} WHERE {where}", tuple(kw.values())).fetchone()
    return dict(r)


def _auth_headers(username: str = ACTOR, role: str = "dispatcher", label: str = "染厂调度") -> dict:
    token = _ser.dumps({"user": {"username": username, "role": role, "label": label}})
    return {"Cookie": f"dyefast_session={token}"}


@pytest.fixture(name="试配偷开车")
def 试配偷开车(env):
    """夹具「试配偷开车」：朱红12 身上的试配配方 RC-朱红-B 挂着待开轧染笺 PAD-04。"""
    cloth = _row("cloth_lot", lot_no=LOT)
    recipe = _row("dye_recipe", recipe_no=RECIPE_TRIAL)
    pad = _row("pad_run", run_no=RUN_TICKET)
    assert cloth["status"] == "待点收"
    assert recipe["status"] == "试配"
    assert pad["status"] == "待开"
    assert pad["recipe_no"] == RECIPE_TRIAL
    return {"cloth_id": cloth["id"], "recipe_id": recipe["id"], "pad_id": pad["id"]}


def test_试配偷开车_点开车当场拒回刷_正式列零增(env, 试配偷开车):
    """失败测甲核心：试配仍点开车 → 拒写、正式列不涨、拒因落详情条、配方保持试配。"""
    fx = 试配偷开车
    before_pad = count_table("pad_run")
    before_active_zh = [r for r in pad_svc.list_items()
                       if r["lot_no"] == LOT and r["status"] == "轧染中"]
    assert before_active_zh == []

    with pytest.raises(pad_svc.PadDriveRejected) as ei:
        pad_svc.start_run(fx["pad_id"], ACTOR)

    exc = ei.value
    assert exc.code == "RECIPE_TRIAL"
    assert "试配" in str(exc)

    # 开车笺仍停在待开；正式 pad_run 列零增；朱红批没有任何「轧染中」
    pad_after = pad_svc.get_item(fx["pad_id"])
    assert pad_after["status"] == "待开"
    assert count_table("pad_run") == before_pad
    zh_active = [r for r in pad_svc.list_items()
                 if r["lot_no"] == LOT and r["status"] == "轧染中"]
    assert zh_active == []

    # 拒因停在轧染详情条（pad_run 持久字段，供轧染详情条/列表读取）
    assert pad_after.get("last_reject_reason")
    assert "试配" in pad_after["last_reject_reason"]
    assert pad_after.get("last_reject_at")

    # 配方侧对定方态：RC-朱红-B 必须仍是试配，未被偷切流
    assert recipe_svc.get_item(fx["recipe_id"])["status"] == "试配"

    # 染程切流账册留下当场拒回记录（跨表账实可剔）
    denies = db.list_cutover(kind="pad_drive_deny", lot_no=LOT)
    assert len(denies) >= 1
    top = denies[0]
    assert top["run_no"] == RUN_TICKET
    assert top["recipe_no"] == RECIPE_TRIAL
    assert "试配" in top["reason"]
    # 审计轨同步留痕
    audits = db.recent_audit(30)
    assert any(a["entity"] == "pad_run" and a["action"] == "drive_deny"
               and a["entity_id"] == fx["pad_id"] for a in audits)


def test_试配偷开车_新建开车记录同样不得写出(env, 试配偷开车):
    """失败测甲延伸：换一个新开车号直接写开车册，试配配方同样拒写、列不涨、账册留痕。"""
    before = count_table("pad_run")
    payload = {
        "run_no": "PAD-朱红-偷开-W", "lot_no": LOT, "recipe_no": RECIPE_TRIAL,
        "speed_mpm": 20.0, "status": "待开", "note": "w 甲：试配偷开",
    }
    with pytest.raises(pad_svc.PadDriveRejected) as ei:
        pad_svc.create_item(payload, ACTOR)
    assert ei.value.code == "RECIPE_TRIAL"
    assert "试配" in str(ei.value)
    assert count_table("pad_run") == before
    assert not [r for r in pad_svc.list_items() if r["run_no"] == "PAD-朱红-偷开-W"]

    denies = db.list_cutover(kind="pad_drive_deny", lot_no=LOT)
    assert any(e["run_no"] == "PAD-朱红-偷开-W" for e in denies)

    # 冒充写入即「轧染中」也不得绕过闸口
    with pytest.raises(pad_svc.PadDriveRejected):
        pad_svc.create_item({**payload, "run_no": "PAD-朱红-偷开-W2", "status": "轧染中"}, ACTOR)
    assert count_table("pad_run") == before
    assert not [r for r in pad_svc.list_items() if r["run_no"].startswith("PAD-朱红-偷开")]


def test_试配偷开车_HTTP开车口400_拒因进列表_只读账号403(env, 试配偷开车):
    """HTTP 形态：POST /api/pads/{id}/start 对试配回 400 + code + 拒因；列表行带拒因；观察员禁写。"""
    from falcon.testing import TestClient
    from app_factory import create_app

    client = TestClient(create_app())
    pid = 试配偷开车["pad_id"]

    anon = client.simulate_post(f"/api/pads/{pid}/start")
    assert anon.status_code == 401

    observer = client.simulate_post(
        f"/api/pads/{pid}/start",
        headers=_auth_headers(username="observer", role="observer", label="观察员"),
    )
    assert observer.status_code == 403

    resp = client.simulate_post(f"/api/pads/{pid}/start", headers=_auth_headers())
    assert resp.status_code == 400
    body = resp.json
    assert body["code"] == "RECIPE_TRIAL"
    assert "试配" in body["detail"]

    listing = client.simulate_get("/api/pads", headers=_auth_headers())
    assert listing.status_code == 200
    row = next(r for r in listing.json["items"] if r["run_no"] == RUN_TICKET)
    assert row["status"] == "待开"
    assert row.get("last_reject_reason") and "试配" in row["last_reject_reason"]

    # 经集合写口 POST /api/pads 同样被拒（HTTP 层）
    created = client.simulate_post("/api/pads", headers=_auth_headers(), json={
        "run_no": "PAD-朱红-HTTP-W", "lot_no": LOT, "recipe_no": RECIPE_TRIAL,
        "speed_mpm": 18.0, "status": "待开",
    })
    assert created.status_code == 400
    assert "试配" in created.json["detail"]
    assert count_table("pad_run") == 4


def test_朱红补齐点收与定方后开车放行_重复开车再拒(env, 试配偷开车):
    """绿路径对照：坯布点收 + 配方定方（切流账册）后，同一笺可正常开车；重复开车不得双落。"""
    fx = 试配偷开车
    cloth_svc.update_status(fx["cloth_id"], "已点收", ACTOR)
    recipe_svc.update_status(fx["recipe_id"], "定方", ACTOR)

    fixes = db.list_cutover(kind="recipe_fix", lot_no=LOT)
    assert fixes and fixes[0]["recipe_no"] == RECIPE_TRIAL

    item = pad_svc.start_run(fx["pad_id"], ACTOR)
    assert item["status"] == "轧染中"
    assert count_table("pad_run") == 4  # 开车是状态流转，不新增正式笺

    with pytest.raises(pad_svc.PadDriveConflict) as ei:
        pad_svc.start_run(fx["pad_id"], ACTOR)
    assert ei.value.http_status == 409

    active_zh = [r for r in pad_svc.list_items()
                 if r["lot_no"] == LOT and r["status"] == "轧染中"]
    assert len(active_zh) == 1
    # 种子里 PAD-03（靛青19）本就是轧染中，全表轧染中应为 2
    assert db.table_status_histogram("pad_run").get("轧染中") == 2
    allows = db.list_cutover(kind="pad_drive_allow", lot_no=LOT)
    assert any(a["run_no"] == RUN_TICKET for a in allows)
