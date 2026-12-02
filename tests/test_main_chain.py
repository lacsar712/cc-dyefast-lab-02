# -*- coding: utf-8 -*-
from pathlib import Path
import sys
BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from seed import seed_data
from db import ensure_db, health_snapshot, table_status_histogram
from services import cloth_svc, card_svc
from services.dye_gate import explain_blockers, can_seal_card, snapshot
from services.policy import validate_status, policy_bundle


def test_cloth_seed(tmp_path, monkeypatch):
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    ensure_db(); seed_data()
    assert cloth_svc.list_items()
    assert table_status_histogram("cloth_lot").get("已点收", 0) >= 1


def test_blockers_autumn(tmp_path, monkeypatch):
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    ensure_db(); seed_data()
    reasons = explain_blockers("LOT-秋香03")
    assert any("退染" in r or "未达标" in r for r in reasons)
    assert can_seal_card("LOT-秋香03")["ok"] is False


def test_indigo_seal_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    ensure_db(); seed_data()
    assert can_seal_card("LOT-靛蓝07")["ok"] is True
    snap = snapshot("LOT-靛蓝07")
    assert snap["flags"]["grade_ok"] is True


def test_policy_card_status(tmp_path, monkeypatch):
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    ensure_db(); seed_data()
    assert "seal_gates" in policy_bundle()
    validate_status("shade_card", "草稿色卡")
    item = card_svc.create_item(
        {"card_no": "SC-TEST-9", "lot_no": "LOT-靛蓝07", "grade_no": "DG-01", "status": "草稿色卡"},
        "tester",
    )
    assert card_svc.update_status(item["id"], "已封样", "tester")["status"] == "已封样"
    health = health_snapshot()
    assert health["counts"]["cloth_lot"] >= 1
