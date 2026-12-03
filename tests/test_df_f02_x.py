# -*- coding: utf-8 -*-
"""df-f02 失败测乙（x）：轧染齐套灯不得把试配涂成可开；轧染册 / 配方详情 / dye_gate 同源。

三层假绿防线之一（dye_gate 联读 + 齐套灯读数；recipe_svc 正式集合供数）：
  - dye_gate.pad_drive_board() 是齐套灯唯一数据源，试配笺必须 light=blocked / can_start=False；
  - HTTP GET /api/pads/drive-board 与 /api/dye/report/{lot}、/api/recipes、/api/pads
    必须读到同一批状态（五道页同源）；
  - recipe_svc.formal_set() 只认 status='定方'；定方切流入账后灯才允许转 go。

本文件先于实现编写：首跑必须红。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import cloth_svc, dye_gate, recipe_svc  # noqa: E402
from session_util import _ser  # noqa: E402

LOT = "LOT-朱红12"
RECIPE_TRIAL = "RC-朱红-B"
RUN_TICKET = "PAD-04"
ACTOR = "dispatcher"


@pytest.fixture
def env(tmp_path, monkeypatch):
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


def _auth_headers(username: str = ACTOR) -> dict:
    token = _ser.dumps({"user": {"username": username, "role": "dispatcher", "label": "染厂调度"}})
    return {"Cookie": f"dyefast_session={token}"}


def _zh_board_item(board: dict) -> dict:
    return next(i for i in board["items"] if i["run_no"] == RUN_TICKET)


def test_齐套灯_朱红试配必须红_不得涂成可开(env):
    """失败测乙核心：PAD-04 绑 RC-朱红-B(试配) → 灯 blocked，can_start=False，拒因含试配。"""
    board = dye_gate.pad_drive_board()
    p4 = _zh_board_item(board)

    assert p4["lot_no"] == LOT
    assert p4["recipe_no"] == RECIPE_TRIAL
    assert p4["recipe_status"] == "试配"
    assert p4["recipe_formal"] is False
    assert p4["can_start"] is False
    assert p4["light"] == "blocked"
    assert "试配" in p4["block_reason"]
    assert p4["gate"]["code"] == "RECIPE_TRIAL"

    # 全板守恒：任何挂非定方配方的开车笺都不得亮 go（防止只给朱红打补丁的假绿）
    for item in board["items"]:
        if not item["recipe_formal"]:
            assert item["can_start"] is False, f"{item['run_no']} 试配却可开"
            assert item["light"] != "go", f"{item['run_no']} 试配却亮可开灯"

    # 正式集合：三张种子定方配方在内，朱红试配在外（开车册改读正式集合）
    assert "RC-靛蓝-A" in board["formal_recipe_nos"]
    assert "RC-秋香-C" in board["formal_recipe_nos"]
    assert "RC-靛青-D" in board["formal_recipe_nos"]
    assert RECIPE_TRIAL not in board["formal_recipe_nos"]

    summary = board["summary"]
    assert summary["blocked"] >= 1
    assert any(RUN_TICKET in (x.get("run_no") or "") for x in board.get("trial_blocked_runs", []))


def test_齐套灯_HTTP板_与染程报告_配方列表_轧染列表同源(env):
    """HTTP 联读：灯板 / dye_report / recipes / pads 对朱红给出同一事实。"""
    from falcon.testing import TestClient
    from app_factory import create_app

    client = TestClient(create_app())

    no_auth = client.simulate_get("/api/pads/drive-board")
    assert no_auth.status_code == 401

    board_resp = client.simulate_get("/api/pads/drive-board", headers=_auth_headers())
    assert board_resp.status_code == 200
    payload = board_resp.json
    board = payload["board"] if "board" in payload else payload
    p4 = _zh_board_item(board)
    assert p4["can_start"] is False
    assert "试配" in p4["block_reason"]

    report = client.simulate_get(f"/api/dye/report/{LOT}", headers=_auth_headers()).json
    assert report["recipe_gate"]["ok"] is False
    assert "试配" in report["recipe_gate"]["reason"]
    assert report["snapshot"]["flags"]["recipe_ok"] is False
    stage_recipe = next(s for s in report["stages"] if s["stage"] == "染液配方")
    assert stage_recipe["status"] == "试配"
    assert stage_recipe["ok"] is False

    recipes = client.simulate_get("/api/recipes", headers=_auth_headers()).json["items"]
    zh_recipe = next(r for r in recipes if r["recipe_no"] == RECIPE_TRIAL)
    assert zh_recipe["status"] == "试配"

    pads = client.simulate_get("/api/pads", headers=_auth_headers()).json["items"]
    zh_pad = next(r for r in pads if r["run_no"] == RUN_TICKET)
    assert zh_pad["recipe_no"] == RECIPE_TRIAL
    assert zh_pad["status"] == "待开"

    # cross 联读口同样携带 snapshot
    cross = client.simulate_get(f"/api/lot/{LOT}/cross", headers=_auth_headers())
    assert cross.status_code == 200
    assert cross.json["snapshot"]["recipe"]["status"] == "试配"


def test_recipe_svc正式集合_只认定方_定方切流后灯才转(env):
    """recipe_svc 层：formal_set 随定方切流更新并写账册；未点收坯布仍会独立拦车。"""
    assert recipe_svc.formal_set() >= {"RC-靛蓝-A", "RC-秋香-C", "RC-靛青-D"}
    assert RECIPE_TRIAL not in recipe_svc.formal_set()

    rec = _row("dye_recipe", recipe_no=RECIPE_TRIAL)
    updated = recipe_svc.update_status(rec["id"], "定方", ACTOR)
    assert updated["status"] == "定方"
    assert RECIPE_TRIAL in recipe_svc.formal_set()

    fixes = db.list_cutover(kind="recipe_fix", lot_no=LOT)
    assert len(fixes) == 1
    assert fixes[0]["decision"] == "定方切流"

    board = dye_gate.pad_drive_board()
    p4 = _zh_board_item(board)
    assert p4["recipe_formal"] is True
    # 配方已正式，但朱红坯布种子为待点收 → 灯仍不可开，拒因切到坯布入厂环节
    assert p4["can_start"] is False
    assert p4["gate"]["code"] == "CLOTH_NOT_READY"
    assert "点收" in p4["block_reason"]

    cloth = _row("cloth_lot", lot_no=LOT)
    cloth_svc.update_status(cloth["id"], "已点收", ACTOR)
    board = dye_gate.pad_drive_board()
    p4 = _zh_board_item(board)
    assert p4["can_start"] is True
    assert p4["light"] == "go"
    assert p4["block_reason"] is None


def test_五页轮看_朱红跨表状态一致_阻断链完整(env):
    """按 轧染开车→染液配方→坯布入厂→摩擦牢度→色差判级 五页读同一库，阻断原因跨表可剔。"""
    from falcon.testing import TestClient
    from app_factory import create_app

    client = TestClient(create_app())
    for path in ("/api/pads", "/api/recipes", "/api/cloths", "/api/rubs", "/api/grades"):
        resp = client.simulate_get(path, headers=_auth_headers())
        assert resp.status_code == 200, path
        assert "items" in resp.json

    report = dye_gate.dye_report(LOT)
    blockers = dye_gate.explain_blockers(LOT)
    assert report["seal"]["blockers"] == blockers
    assert "坯布仍待点收" in blockers
    assert "配方仍为试配" in blockers
    assert "轧染尚未开车" in blockers
    assert any("摩擦" in b for b in blockers)
    assert any("色差" in b for b in blockers)

    # 摩擦页与判级页对朱红无记录时，fastness/grade 联读必须显式报缺，而不是假绿
    bundle = dye_gate.fastness_bundle(LOT)
    assert "摩擦" in bundle["missing"]
    assert bundle["all_ok"] is False
    assert dye_gate.grade_gate_for_card(LOT)["ok"] is False
