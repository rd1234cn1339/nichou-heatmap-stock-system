"""东方财富全市场涨跌家数（getTopicZDFenBu），失败返回空 dict。"""

from __future__ import annotations

import json

from .constants import UA
from .netutil import http_get_text


def breadth() -> dict:
    try:
        t = http_get_text(
            "https://push2ex.eastmoney.com/getTopicZDFenBu?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt",
            headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": UA}, timeout=6.0)
        j = json.loads(t)
        data = j.get("data") or {}
        fb = data.get("fenbu") or []
        up = dn = fl = 0
        for d in fb:
            for k, v in d.items():
                iv = int(k)
                if iv > 0:
                    up += int(v)
                elif iv < 0:
                    dn += int(v)
                else:
                    fl += int(v)
        return {"up": up, "down": dn, "flat": fl, "date": str(data.get("qdate") or "")}
    except Exception:  # noqa: BLE001
        return {}
