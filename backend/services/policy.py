# -*- coding: utf-8 -*-
"""染程状态策略（纺织色牢度语义，非扣留/贯验）。"""
from __future__ import annotations
from typing import Any

ALLOWED_STATUS = {
    "cloth_lot": {"待点收", "已点收"},
    "dye_recipe": {"试配", "定方"},
    "pad_run": {"待开", "轧染中", "已落布"},
    "wash_fast": {"未测", "达标", "未达标"},
    "rub_fast": {"未测", "达标", "未达标"},
    "light_fast": {"未测", "达标", "未达标"},
    "delta_grade": {"待判", "已判"},
    "shade_card": {"草稿色卡", "已封样", "作废"},
}
RANKS = {"待定", "A级", "B级", "退染"}

PAGE_HINTS = {
    "cloths": "待点收坯布不得挂定方配方。",
    "recipes": "试配可改；定方后才允许轧染开车。",
    "pads": "轧染中禁止三项牢度写入；已落布才可测。",
    "washes": "皂洗未测阻断色差判级。",
    "rubs": "摩擦未测阻断色差判级。",
    "lights": "日晒未测阻断色差判级。",
    "grades": "退染不得封出厂色卡。",
    "cards": "草稿色卡不得冒充已封样对外。",
}

def validate_status(table: str, status: str) -> None:
    allowed = ALLOWED_STATUS.get(table)
    if not allowed:
        raise ValueError(f"未知表 {table}")
    if status not in allowed:
        raise ValueError(f"状态「{status}」非法，允许：{' / '.join(sorted(allowed))}")

def validate_rank(rank: str) -> None:
    if rank not in RANKS:
        raise ValueError("色差档只能是 待定 / A级 / B级 / 退染")

def transition_note(table: str, old: str, new: str) -> str:
    return f"{table} 从 {old} 改为 {new}；染程联读须重算。"

def seal_gate_text() -> list[str]:
    return [
        "坯布须已点收",
        "配方须定方",
        "轧染须已落布",
        "皂洗/摩擦/日晒均须达标",
        "色差须已判且非退染",
    ]

def policy_bundle() -> dict[str, Any]:
    return {
        "allowed_status": {k: sorted(v) for k, v in ALLOWED_STATUS.items()},
        "ranks": sorted(RANKS),
        "page_hints": [{"slug": k, "hint": v} for k, v in PAGE_HINTS.items()],
        "seal_gates": seal_gate_text(),
        "note": "本仓不使用扣留匣/齐套贯验/放行证语义。",
    }
