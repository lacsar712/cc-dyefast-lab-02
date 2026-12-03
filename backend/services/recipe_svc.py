# -*- coding: utf-8 -*-
"""色牢度染厂台 · 染液配方（纺织印染主链，非冷链/坞检/矿样同骨）。"""
from __future__ import annotations

from typing import Any

from db import append_cutover, audit, connect, now_iso

FORMAL_STATUS = "定方"
TRIAL_STATUS = "试配"


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM dye_recipe ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM dye_recipe WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def get_by_recipe_no(recipe_no: str) -> dict[str, Any] | None:
    """按配方号精确定位（轧染笺绑定的是 recipe_no，不是 lot 最新一条）。"""
    if not recipe_no:
        return None
    with connect() as conn:
        r = conn.execute("SELECT * FROM dye_recipe WHERE recipe_no=?", (recipe_no,)).fetchone()
    return dict(r) if r else None


def formal_set(lot_no: str | None = None) -> set[str]:
    """正式集合：仅 status='定方' 的配方号；试配/未定方一律在集合外。

    开车册/齐套灯只读此集合（Form A 单轨），不得把试配误判为可开。
    """
    sql = "SELECT recipe_no FROM dye_recipe WHERE status=?"
    args: list[Any] = [FORMAL_STATUS]
    if lot_no:
        sql += " AND lot_no=?"
        args.append(lot_no)
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return {str(r["recipe_no"]) for r in rows}


def formal_recipe_nos(lot_no: str | None = None) -> list[str]:
    return sorted(formal_set(lot_no))


def is_formal(recipe_no: str | None) -> bool:
    r = get_by_recipe_no(str(recipe_no or ""))
    return bool(r and r.get("status") == FORMAL_STATUS)


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", TRIAL_STATUS)
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("recipe_no") in (None, ""):
        raise ValueError("recipe_no不能为空")
    if data.get("lot_no") in (None, ""):
        raise ValueError("lot_no不能为空")
    if data.get("dye_code") in (None, ""):
        raise ValueError("dye_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")


    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['recipe_no', 'lot_no', 'dye_code', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['recipe_no', 'lot_no', 'dye_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO dye_recipe (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("dye_recipe", item_id, "create", "染液配方写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("dye_recipe", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    old_status = str(old.get("status") or "")
    with connect() as conn:
        conn.execute(
            "UPDATE dye_recipe SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("dye_recipe", item_id, "status", transition_note("dye_recipe", old_status, status), actor)
    # 定方切流锁：配方进入正式集合的瞬间写入染程切流账册；退回试配同样入账，供跨表联剔。
    if status == FORMAL_STATUS and old_status != FORMAL_STATUS:
        append_cutover(
            kind="recipe_fix", decision="定方切流", lot_no=str(old.get("lot_no") or ""),
            recipe_no=str(old.get("recipe_no") or ""),
            reason=f"配方 {old.get('recipe_no')} 由「{old_status}」定为「{FORMAL_STATUS}」，切入开车正式集合",
            actor=actor,
        )
    elif old_status == FORMAL_STATUS and status == TRIAL_STATUS:
        append_cutover(
            kind="recipe_reopen", decision="退回试配", lot_no=str(old.get("lot_no") or ""),
            recipe_no=str(old.get("recipe_no") or ""),
            reason=f"配方 {old.get('recipe_no')} 由「{FORMAL_STATUS}」退回「{TRIAL_STATUS}」，退出开车正式集合",
            actor=actor,
        )
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def finalize_item(item_id: int, actor: str, note: str | None = None) -> dict[str, Any]:
    """定方动作的语义化入口（定方切流锁）。"""
    item = update_status(item_id, FORMAL_STATUS, actor)
    if note:
        with connect() as conn:
            conn.execute("UPDATE dye_recipe SET note=?, updated_at=? WHERE id=?", (note, now_iso(), item_id))
            conn.commit()
        item = get_item(item_id) or item
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "染液配方", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "recipe_svc.py",
        "title": "染液配方",
        "table": "dye_recipe",
        "summary": summarize(),
        "note": "染液配方写口只服务本工序；下游可读须走 dye_gate 联读。定方才进开车正式集合。",
    }


def lot_snapshot(lot_no: str) -> dict[str, Any]:
    with connect() as conn:
        cloth = conn.execute("SELECT * FROM cloth_lot WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        recipe = conn.execute("SELECT * FROM dye_recipe WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        pad = conn.execute("SELECT * FROM pad_run WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        wash = conn.execute("SELECT * FROM wash_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        rub = conn.execute("SELECT * FROM rub_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        light = conn.execute("SELECT * FROM light_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        grade = conn.execute("SELECT * FROM delta_grade WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        card = conn.execute("SELECT * FROM shade_card WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
    return {
        "lot_no": lot_no,
        "cloth": dict(cloth) if cloth else None,
        "recipe": dict(recipe) if recipe else None,
        "pad": dict(pad) if pad else None,
        "wash": dict(wash) if wash else None,
        "rub": dict(rub) if rub else None,
        "light": dict(light) if light else None,
        "grade": dict(grade) if grade else None,
        "card": dict(card) if card else None,
    }


def loom_check_01() -> str:
    """织机值班核对 1：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_02() -> str:
    """织机值班核对 2：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_03() -> str:
    """织机值班核对 3：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_04() -> str:
    """织机值班核对 4：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_05() -> str:
    """织机值班核对 5：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_06() -> str:
    """织机值班核对 6：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_07() -> str:
    """织机值班核对 7：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_08() -> str:
    """织机值班核对 8：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_09() -> str:
    """织机值班核对 9：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_10() -> str:
    """织机值班核对 10：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_11() -> str:
    """织机值班核对 11：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_12() -> str:
    """织机值班核对 12：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_13() -> str:
    """织机值班核对 13：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_14() -> str:
    """织机值班核对 14：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_15() -> str:
    """织机值班核对 15：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_16() -> str:
    """织机值班核对 16：染液配方与邻工序对照。"""
    s = summarize()
    return '染液配方核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def loom_bundle() -> list[str]:
    return [fn() for fn in [loom_check_01, loom_check_02, loom_check_03, loom_check_04, loom_check_05, loom_check_06, loom_check_07, loom_check_08, loom_check_09, loom_check_10, loom_check_11, loom_check_12, loom_check_13, loom_check_14, loom_check_15, loom_check_16]]
