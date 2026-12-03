#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_df_pad_02 · df-f02 轧染开车双路争用脚本（纯标准库）。

对真实运行的 dyefast 服务（Falcon + Waitress，默认 http://127.0.0.1:13401）验证：

  A. 锚点 LOT-朱红12 / PAD-04 / RC-朱红-B(试配)：两端同时点开车
     → 必须双双 400 RECIPE_TRIAL（试配只挡试配开车）；
       PAD-04 仍「待开」、朱红批无「轧染中」、齐套灯 blocked 且拒因含「试配」。

  B1. 同一开车笺四端并发 POST /api/pads/{id}/start（正式配方批）
     → 恰好 1 个 200，其余 409 drive_conflict；该笺「轧染中」，全批仅一条活跃车。

  B2. 同一坯布批两张开车笺、两端各持一笺同时开车
     → 恰好 1 个 200、1 个 409；全批恰好一条「轧染中」，落败笺保持「待开」。

用法：
    python3 scripts/race_df_pad_02.py [--base http://127.0.0.1:13401]
                                     [--user dispatcher] [--password dyefast]
退出码：全部不变量成立为 0，否则为 1。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any

RESULTS: list[tuple[str, bool, str]] = []
PRINT_LOCK = threading.Lock()


def record(name: str, ok: bool, detail: str) -> bool:
    RESULTS.append((name, ok, detail))
    with PRINT_LOCK:
        print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")
    return ok


class Client:
    def __init__(self, base: str, user: str, password: str) -> None:
        self.base = base.rstrip("/")
        self.user = user
        self.password = password
        self.cookie = ""

    def api(self, method: str, path: str, body: dict[str, Any] | None = None,
            timeout: float = 20.0) -> tuple[int, dict[str, Any], str]:
        url = self.base + path
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if self.cookie:
            headers["Cookie"] = self.cookie
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                set_cookie = resp.headers.get("Set-Cookie") or ""
                if set_cookie and not self.cookie:
                    self.cookie = set_cookie.split(";", 1)[0].strip()
                try:
                    return resp.status, json.loads(raw) if raw else {}, raw
                except json.JSONDecodeError:
                    return resp.status, {"_raw": raw}, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"_raw": raw}
            return exc.code, payload, raw

    def login(self) -> bool:
        status, payload, _ = self.api("POST", "/api/login",
                                     {"username": self.user, "password": self.password})
        ok = status == 200 and payload.get("ok") is True and bool(self.cookie)
        record("登录调度账号", ok, f"status={status} cookie={'yes' if self.cookie else 'no'}")
        return ok

    def pads(self) -> list[dict[str, Any]]:
        _, payload, _ = self.api("GET", "/api/pads")
        return payload.get("items", [])

    def board(self) -> dict[str, Any]:
        _, payload, _ = self.api("GET", "/api/pads/drive-board")
        return payload.get("board", payload)

    def ensure_formal_lot(self, lot_no: str, recipe_no: str, dye_code: str) -> None:
        """确保争用批的坯布已点收、配方已定方（可重复执行）。"""
        status, _, _ = self.api("POST", "/api/cloths", {
            "lot_no": lot_no, "fabric": "涤棉府绸", "gsm": 120.0,
            "status": "已点收", "note": "race_df_pad_02 争用批",
        })
        if status == 400:
            cloths = self.api("GET", "/api/cloths")[1].get("items", [])
            cid = next((c["id"] for c in cloths if c["lot_no"] == lot_no), None)
            if cid is not None:
                self.api("POST", f"/api/cloths/{cid}/status", {"status": "已点收"})
        status, _, _ = self.api("POST", "/api/recipes", {
            "recipe_no": recipe_no, "lot_no": lot_no, "dye_code": dye_code,
            "status": "定方", "note": "race_df_pad_02 正式方",
        })
        if status == 400:
            recipes = self.api("GET", "/api/recipes")[1].get("items", [])
            rid = next((r["id"] for r in recipes if r["recipe_no"] == recipe_no), None)
            if rid is not None:
                self.api("POST", f"/api/recipes/{rid}/status", {"status": "定方"})

    def create_ticket(self, run_no: str, lot_no: str, recipe_no: str, speed: float = 20.0) -> int:
        status, payload, _ = self.api("POST", "/api/pads", {
            "run_no": run_no, "lot_no": lot_no, "recipe_no": recipe_no,
            "speed_mpm": speed, "status": "待开", "note": "race_df_pad_02",
        })
        if status != 200:
            raise RuntimeError(f"创建开车笺 {run_no} 失败 status={status} body={payload}")
        return int(payload["item"]["id"])

    def start(self, ticket_id: int) -> tuple[int, str, str]:
        status, payload, _ = self.api("POST", f"/api/pads/{ticket_id}/start", {})
        return status, str(payload.get("code") or ""), str(payload.get("detail") or payload.get("_raw") or "")


def race_same_ticket(cli: Client, ticket_id: int, workers: int) -> list[tuple[int, str, str]]:
    outcomes: list[tuple[int, str, str]] = []
    lock = threading.Lock()
    barrier = threading.Barrier(workers)

    def worker() -> None:
        barrier.wait()
        out = cli.start(ticket_id)
        with lock:
            outcomes.append(out)

    threads = [threading.Thread(target=worker, name=f"race-{ticket_id}-{i}") for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return outcomes


def main() -> int:
    ap = argparse.ArgumentParser(description="race_df_pad_02 轧染双路争用验证")
    ap.add_argument("--base", default=os.environ.get("RACE_DF_BASE", "http://127.0.0.1:13401"))
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="dyefast")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    tag = time.strftime("%H%M%S") + f"-{random.randint(100, 999)}"
    cli = Client(args.base, args.user, args.password)
    print(f"== race_df_pad_02  target={args.base}  tag={tag} ==")

    if not cli.login():
        print("无法登录，终止（请先启动服务，例如 DYEFAST_PORT=13401 python backend/main.py）")
        return 2

    # ---- A. 锚点：LOT-朱红12 试配配方 PAD-04 双端同时开车，必须双拒 ----
    pads = cli.pads()
    p4 = next((p for p in pads if p.get("run_no") == "PAD-04"), None)
    if p4 is None:
        record("A 锚点 PAD-04 存在", False, "轧染册缺少种子 PAD-04（需全新种子库）")
    else:
        record("A 锚点 PAD-04 初始待开", p4.get("status") == "待开",
               f"status={p4.get('status')} recipe={p4.get('recipe_no')}")
        outcomes = race_same_ticket(cli, int(p4["id"]), 2)
        trial_rejects = [o for o in outcomes if o[0] == 400 and o[1] == "RECIPE_TRIAL" and "试配" in o[2]]
        record("A 朱红试配双请求双双拒回(400/RECIPE_TRIAL)", len(trial_rejects) == 2,
               "outcomes=" + json.dumps(outcomes, ensure_ascii=False))
        pads2 = cli.pads()
        p4_after = next(p for p in pads2 if p.get("run_no") == "PAD-04")
        zh_active = [p for p in pads2 if p.get("lot_no") == "LOT-朱红12" and p.get("status") == "轧染中"]
        record("A PAD-04 保持待开（正式零增流转）", p4_after.get("status") == "待开",
               f"status={p4_after.get('status')} last_reject={'有' if p4_after.get('last_reject_reason') else '无'}")
        record("A 朱红批无两条/任何轧染中", len(zh_active) == 0, f"active={[p.get('run_no') for p in zh_active]}")
        board = cli.board()
        b4 = next((i for i in board.get("items", []) if i.get("run_no") == "PAD-04"), None)
        record("A 齐套灯把试配涂红(blocked)", bool(b4 and b4.get("light") == "blocked" and b4.get("can_start") is False
               and "试配" in (b4.get("block_reason") or "")),
               f"light={b4 and b4.get('light')} reason={b4 and b4.get('block_reason')}")

    # ---- B1. 同一正式笺 N 端并发：恰好一成，其余 409 ----
    lot1, rec1 = "LOT-RACE1", "RC-RACE1"
    cli.ensure_formal_lot(lot1, rec1, "RACE-ONE")
    t1 = cli.create_ticket(f"PAD-RACE1-{tag}", lot1, rec1)
    outcomes = race_same_ticket(cli, t1, args.workers)
    oks = [o for o in outcomes if o[0] == 200]
    conflicts = [o for o in outcomes if o[0] == 409 and o[1] == "drive_conflict"]
    record(f"B1 同一笺 {args.workers} 端并发恰好一成", len(oks) == 1,
           "outcomes=" + json.dumps([(s, c) for s, c, _ in outcomes], ensure_ascii=False))
    record(f"B1 其余 {args.workers - 1} 端争用 409", len(conflicts) == args.workers - 1,
           f"conflicts={len(conflicts)}")
    pads = cli.pads()
    t1_row = next(p for p in pads if p["id"] == t1)
    lot1_active = [p for p in pads if p.get("lot_no") == lot1 and p.get("status") == "轧染中"]
    record("B1 该笺落轧染中且全批仅一条", t1_row.get("status") == "轧染中" and len(lot1_active) == 1,
           f"ticket={t1_row.get('status')} active={[p.get('run_no') for p in lot1_active]}")

    # ---- B2. 同批两笺两端并发：一成一拒，全批一条轧染中，落败笺待开 ----
    lot2, rec2 = "LOT-RACE2", "RC-RACE2"
    cli.ensure_formal_lot(lot2, rec2, "RACE-TWO")
    ta = cli.create_ticket(f"PAD-RACE2-A-{tag}", lot2, rec2)
    tb = cli.create_ticket(f"PAD-RACE2-B-{tag}", lot2, rec2)
    outcomes2: list[tuple[int, str, str, int]] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker(idx: int, tid: int) -> None:
        barrier.wait()
        s, c, d = cli.start(tid)
        with lock:
            outcomes2.append((idx, s, c, d))

    threads = [threading.Thread(target=worker, args=(0, ta)),
               threading.Thread(target=worker, args=(1, tb))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    ok_n = sum(1 for _, s, _, _ in outcomes2 if s == 200)
    cf_n = sum(1 for _, s, c, _, in outcomes2 if s == 409 and c == "drive_conflict")
    record("B2 同批两笺两端并发恰好一成一拒", ok_n == 1 and cf_n == 1,
           "outcomes=" + json.dumps([(i, s, c) for i, s, c, _ in outcomes2], ensure_ascii=False))
    pads = cli.pads()
    lot2_active = [p for p in pads if p.get("lot_no") == lot2 and p.get("status") == "轧染中"]
    record("B2 同批只落一条轧染中（不得双落）", len(lot2_active) == 1,
           f"active={[p.get('run_no') for p in lot2_active]}")
    winner_id = lot2_active[0]["id"] if lot2_active else None
    loser_id = next((tid for tid in (ta, tb) if tid != winner_id), None)
    loser = next((p for p in pads if p["id"] == loser_id), None)
    record("B2 落败笺保持待开", bool(loser and loser.get("status") == "待开"),
           f"loser={loser_id} status={loser and loser.get('status')}")

    failed = [r for r in RESULTS if not r[1]]
    print("\n== 汇总 ==")
    print(f"不变量 {len(RESULTS) - len(failed)}/{len(RESULTS)} 成立")
    if failed:
        print("失败项：")
        for name, _, detail in failed:
            print(f"  - {name}: {detail}")
        return 1
    print("race_df_pad_02 全部通过：试配只挡试配开车；同批开车无双落。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
