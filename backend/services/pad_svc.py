# -*- coding: utf-8 -*-
"""色牢度染厂台 · 轧染开车（纺织印染主链，非冷链/坞检/矿样同骨）。

df-f02 Form A（定方切流锁 · 单轨）：
  - 「开车」唯一正式动作是 start_run：先过 dye_gate.drive_gate_for_pad 联读
    （笺上 recipe_no 必须在 recipe_svc 正式集合 status='定方' 内、坯布已点收）；
  - 试配/未定方 → PadDriveRejected(RECIPE_TRIAL)：不写状态、不增正式笺，
    拒因落 pad_run.last_reject_reason（轧染详情条）并写入 flow_cutover 账册；
  - 放行 → BEGIN IMMEDIATE 内做同批活跃守卫 + 条件 UPDATE（待开→轧染中），
    配合部分唯一索引 ux_pad_run_active_lot，并发双路恰好一成；
  - create_item 写口同样过闸；直接申报「轧染中」先落待开再走 start_run 收口；
  - update_status(..., '轧染中') 路由到 start_run，通用状态口不留旁路。
"""
from __future__ import annotations

from typing import Any

from db import append_cutover, audit, connect, now_iso


class PadDriveError(ValueError):
    """轧染开车业务异常基类（HTTP 层按 http_status 映射）。"""

    code = "pad_drive_error"
    http_status = 400

    def __init__(self, message: str, code: str | None = None, http_status: int | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code
        if http_status:
            self.http_status = http_status


class PadDriveRejected(PadDriveError):
    """闸口拒回（试配配方 / 坯布未点收 / 账实不符等）：正式零增。"""

    code = "drive_rejected"
    http_status = 400


class PadDriveConflict(PadDriveError):
    """争用冲突（重复开车 / 同批已有轧染中 / 状态已变）。"""

    code = "drive_conflict"
    http_status = 409


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM pad_run ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM pad_run WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _record_drive_reject(row: dict[str, Any], reason: str, code: str, actor: str) -> None:
    """拒因停在轧染详情条：pad_run 持久字段 + 切流账册 + 审计三轨一致。"""
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            "UPDATE pad_run SET last_reject_reason=?, last_reject_at=?, updated_at=? WHERE id=?",
            (reason, ts, ts, row["id"]),
        )
        conn.commit()
    append_cutover(
        kind="pad_drive_deny", decision="当场拒回", lot_no=str(row.get("lot_no") or ""),
        recipe_no=row.get("recipe_no"), run_no=str(row.get("run_no") or ""),
        reason=f"[{code}] {reason}", actor=actor or "system",
    )
    audit("pad_run", row["id"], "drive_deny", reason, actor or "system")


def _record_drive_conflict(row: dict[str, Any], reason: str, actor: str) -> None:
    """争用/重复开车只入账册与审计，不覆盖笺上的闸口拒因字段。"""
    append_cutover(
        kind="pad_drive_conflict", decision="争用拒重", lot_no=str(row.get("lot_no") or ""),
        recipe_no=row.get("recipe_no"), run_no=str(row.get("run_no") or ""),
        reason=reason, actor=actor or "system",
    )
    audit("pad_run", row["id"], "drive_conflict", reason, actor or "system")


def _claim_drive_atomic(item_id: int) -> dict[str, Any]:
    """原子认领：串行化写事务内复查状态与同批活跃车，条件更新 待开→轧染中。"""
    ts = now_iso()
    with connect() as conn:
        conn.isolation_level = None  # 显式控制 BEGIN/COMMIT
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM pad_run WHERE id=?", (item_id,)).fetchone()
            if not row:
                conn.execute("ROLLBACK")
                raise PadDriveError(f"开车单不存在：id={item_id}", code="run_missing", http_status=404)
            row = dict(row)
            if row.get("status") == "轧染中":
                conn.execute("ROLLBACK")
                raise PadDriveConflict(f"开车单 {row.get('run_no')} 已在轧染中，同一开车单不得重复开车")
            if row.get("status") == "已落布":
                conn.execute("ROLLBACK")
                raise PadDriveConflict(f"开车单 {row.get('run_no')} 已落布，流程已收尾，不得重复开车")
            active = conn.execute(
                "SELECT run_no FROM pad_run WHERE lot_no=? AND status='轧染中' AND id<>? LIMIT 1",
                (row["lot_no"], item_id),
            ).fetchone()
            if active:
                conn.execute("ROLLBACK")
                raise PadDriveConflict(
                    f"坯布批 {row['lot_no']} 已有轧染中开车 {active['run_no']}，同批开车不得双落"
                )
            cur = conn.execute(
                "UPDATE pad_run SET status='轧染中', updated_at=?, "
                "last_reject_reason=NULL, last_reject_at=NULL WHERE id=? AND status='待开'",
                (ts, item_id),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                raise PadDriveConflict("开车单状态已变化，本次开车未生效")
            conn.execute("COMMIT")
        except PadDriveError:
            raise
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
    item = get_item(item_id)
    if not item:
        raise PadDriveError(f"开车单写入后读取失败：id={item_id}", code="run_missing", http_status=404)
    return item


def start_run(item_id: int, actor: str = "system") -> dict[str, Any]:
    """轧染开车正式动作（开车按钮 / 状态口 / 并发争用的唯一收口）。"""
    row = get_item(item_id)
    if not row:
        raise PadDriveError(f"开车单不存在：id={item_id}", code="run_missing", http_status=404)

    status = str(row.get("status") or "")
    if status == "已落布":
        reason = f"开车单 {row.get('run_no')} 已落布，流程已收尾，不得重复开车"
        _record_drive_conflict(row, reason, actor)
        raise PadDriveConflict(reason)
    if status == "轧染中":
        reason = f"开车单 {row.get('run_no')} 已在轧染中，同一开车单不得重复开车"
        _record_drive_conflict(row, reason, actor)
        raise PadDriveConflict(reason)

    from services import dye_gate

    gate = dye_gate.drive_gate_for_pad(str(row.get("lot_no") or ""), row.get("recipe_no"))
    if not gate["ok"]:
        # 试配偷开车：当场拒回刷——状态不动、正式零增、拒因留存。
        _record_drive_reject(row, gate["reason"], gate["code"], actor)
        raise PadDriveRejected(gate["reason"], code=gate["code"])

    try:
        claimed = _claim_drive_atomic(item_id)
    except PadDriveConflict as exc:
        _record_drive_conflict(row, str(exc), actor)
        raise

    append_cutover(
        kind="pad_drive_allow", decision="放行开车", lot_no=str(claimed.get("lot_no") or ""),
        recipe_no=claimed.get("recipe_no"), run_no=str(claimed.get("run_no") or ""),
        reason=f"开车闸通过（配方 {gate.get('recipe_no')} 为定方正式集合）；待开→轧染中",
        actor=actor or "system",
    )
    audit("pad_run", claimed["id"], "drive_start",
          f"轧染开车 {claimed.get('run_no')}：待开→轧染中", actor or "system")
    return claimed


def drive_board() -> dict[str, Any]:
    """轧染齐套灯板（dye_gate 同源联读；路由 /api/pads/drive-board）。"""
    from services import dye_gate

    return dye_gate.pad_drive_board()


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待开')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("run_no") in (None, ""):
        raise ValueError("run_no不能为空")
    if data.get("lot_no") in (None, ""):
        raise ValueError("lot_no不能为空")
    if data.get("recipe_no") in (None, ""):
        raise ValueError("recipe_no不能为空")
    if data.get("speed_mpm") in (None, ""):
        raise ValueError("speed_mpm不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["speed_mpm"] = float(data["speed_mpm"])

    from services.policy import validate_status
    validate_status("pad_run", str(data["status"]))

    # 写口即闸：新建开车笺也必须挂在定方正式配方上；试配一律拒写、正式列零增。
    from services import dye_gate

    gate = dye_gate.drive_gate_for_pad(str(data["lot_no"]), str(data["recipe_no"]))
    if not gate["ok"]:
        reason = gate["reason"]
        who = actor or data.get("actor") or "system"
        append_cutover(
            kind="pad_drive_deny", decision="当场拒回", lot_no=str(data["lot_no"]),
            recipe_no=str(data["recipe_no"]), run_no=str(data.get("run_no") or ""),
            reason=f"[{gate['code']}] {reason}（新建开车笺写口）", actor=who,
        )
        audit("pad_run", None, "drive_deny", f"新建开车笺 {data.get('run_no')} 被拒：{reason}", who)
        raise PadDriveRejected(reason, code=gate["code"])

    # 直接申报「轧染中」的请求不允许绕过认领闸：先落待开笺，再走 start_run 原子收口。
    activation_requested = str(data["status"]) == "轧染中"
    if activation_requested:
        data["status"] = "待开"

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['run_no', 'lot_no', 'recipe_no', 'speed_mpm', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['run_no', 'lot_no', 'recipe_no', 'speed_mpm', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO pad_run (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("pad_run", item_id, "create", "轧染开车写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    if activation_requested:
        return start_run(item_id, actor or data.get("actor") or "system")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("pad_run", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 「开车」状态流转统一走原子开车闸（含试配拦截与同批争用收口）。
    if status == "轧染中":
        return start_run(item_id, actor)
    with connect() as conn:
        conn.execute(
            "UPDATE pad_run SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("pad_run", item_id, "status", transition_note("pad_run", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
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
    return {"title": "轧染开车", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "pad_svc.py",
        "title": "轧染开车",
        "table": "pad_run",
        "summary": summarize(),
        "note": "轧染开车写口只服务本工序；试配配方闸口拒回；开车与齐套灯同读 dye_gate。",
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
    """织机值班核对 1：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_02() -> str:
    """织机值班核对 2：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_03() -> str:
    """织机值班核对 3：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_04() -> str:
    """织机值班核对 4：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_05() -> str:
    """织机值班核对 5：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_06() -> str:
    """织机值班核对 6：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_07() -> str:
    """织机值班核对 7：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_08() -> str:
    """织机值班核对 8：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_09() -> str:
    """织机值班核对 9：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_10() -> str:
    """织机值班核对 10：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_11() -> str:
    """织机值班核对 11：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_12() -> str:
    """织机值班核对 12：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_13() -> str:
    """织机值班核对 13：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_14() -> str:
    """织机值班核对 14：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_15() -> str:
    """织机值班核对 15：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_16() -> str:
    """织机值班核对 16：轧染开车与邻工序对照。"""
    s = summarize()
    return '轧染开车核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def loom_bundle() -> list[str]:
    return [fn() for fn in [loom_check_01, loom_check_02, loom_check_03, loom_check_04, loom_check_05, loom_check_06, loom_check_07, loom_check_08, loom_check_09, loom_check_10, loom_check_11, loom_check_12, loom_check_13, loom_check_14, loom_check_15, loom_check_16]]
