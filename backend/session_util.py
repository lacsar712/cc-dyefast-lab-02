# -*- coding: utf-8 -*-
from __future__ import annotations
import os
from typing import Any
from itsdangerous import BadSignature, URLSafeSerializer

SECRET = os.environ.get("DYEFAST_SECRET", "dyefast-dev-secret-key-32bytes!!")
COOKIE = "dyefast_session"
_ser = URLSafeSerializer(SECRET, salt="cc-dyefast-session")

def read_session(req) -> dict[str, Any]:
    raw = req.cookies.get(COOKIE)
    if not raw:
        return {}
    try:
        data = _ser.loads(raw)
        return data if isinstance(data, dict) else {}
    except BadSignature:
        return {}

def set_cookie(resp, data: dict[str, Any]) -> None:
    resp.set_cookie(COOKIE, _ser.dumps(data), path="/", http_only=True, same_site="Lax")

def clear_cookie(resp) -> None:
    resp.unset_cookie(COOKIE, path="/")
