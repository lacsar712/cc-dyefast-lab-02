# -*- coding: utf-8 -*-
from pathlib import Path
import sys
BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
from db import BUSINESS_TABLES, count_table, ensure_db
from seed import seed_data

def test_seed_nonempty(tmp_path, monkeypatch):
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    ensure_db(); seed_data()
    for t in BUSINESS_TABLES:
        if t in ("cloth_lot", "dye_recipe", "pad_run", "wash_fast", "delta_grade", "shade_card"):
            assert count_table(t) >= 1, t
    seed_data()
    assert count_table("cloth_lot") >= 5
