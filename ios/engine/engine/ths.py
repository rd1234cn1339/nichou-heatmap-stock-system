"""同花顺 v6 行情（d.10jqka.com.cn realhead / time / line），口径对齐 Mac 版 watchlist_server.py。"""

from __future__ import annotations

import json
import re
import threading
import time

from .constants import BOARD_ALIAS, INDEX_CODES, MIN_GAP, UA
from .netutil import NetError, cached, http_get_text


class ThsError(Exception):
    """同花顺接口错误（对用户可读）。"""


_gate_lock = threading.Lock()
_last_req = 0.0


def _pace() -> None:
    """保证两次同花顺请求之间至少间隔 MIN_GAP 秒。"""
    global _last_req
    with _gate_lock:
        wait = MIN_GAP - (time.time() - _last_req)
        if wait > 0:
            time.sleep(wait)
        _last_req = time.time()


def _http_get(url: str, referer: str, timeout: float = 12.0) -> str:
    last_status = "?"
    for attempt in range(4):
        _pace()
        try:
            body = http_get_text(url, headers={
                "Referer": referer, "User-Agent": UA, "Accept": "*/*", "Connection": "close",
            }, timeout=timeout)
            status = 200
        except NetError as e:
            msg = str(e)
            m = re.search(r"HTTP (\d{3})", msg)
            if m:
                status = int(m.group(1))
            else:
                last_status = type(e).__name__
                time.sleep(0.8 * (attempt + 1))
                continue
            body = ""
        last_status = str(status)
        if status == 200 and body.lstrip().startswith("quotebridge"):
            return body
        if status == 404:
            raise ThsError("同花顺查无此代码，或该品种暂无行情数据")
        if status in (403, 429):
            time.sleep(1.3 * (attempt + 1))
            continue
        if status >= 500:
            time.sleep(0.8 * (attempt + 1))
            continue
        break
    raise ThsError(f"同花顺接口暂不可用（{last_status}），请稍后重试")


def _cb_json(body: str) -> dict:
    m = re.search(r"\((.*)\)\s*$", body.strip(), re.S)
    if not m:
        raise ThsError("同花顺返回格式异常")
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError as e:
        raise ThsError("同花顺返回数据解析失败") from e


def _f(v) -> float | None:
    try:
        s = str(v).strip()
        if s in ("", "null", "None", "--"):
            return None
        return float(s)
    except (TypeError, ValueError):
        return None


def ths_target(code: str, typ: str = "") -> tuple[str, str]:
    """返回 (同花顺标的代号, Referer)。"""
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    if code in BOARD_ALIAS:
        prefix, bid = BOARD_ALIAS[code]
        return prefix, f"https://q.10jqka.com.cn/thshy/detail/code/{bid}/"
    if code.startswith("88"):
        raise ThsError("该板块指数为通达信代码，同花顺未收录对应板块行情")
    if typ == "指数" or code in INDEX_CODES:
        idx = INDEX_CODES.get(code)
        if not idx:
            idx = ("1B" + code[1:]) if code.startswith("000") else code
        return f"zs_{idx}", f"https://stockpage.10jqka.com.cn/{idx}/"
    return f"hs_{code}", f"https://stockpage.10jqka.com.cn/{code}/"


def parse_quote(items: dict) -> dict:
    pre = _f(items.get("6"))
    price = _f(items.get("10"))
    if price is not None and price <= 0 and pre:
        price = pre
    chg = _f(items.get("264648"))
    pct = _f(items.get("199112"))
    if chg is None and price is not None and pre:
        chg = round(price - pre, 4)
    if pct is None and pre and price is not None:
        pct = (price - pre) / pre * 100
    return {
        "name": items.get("name", ""),
        "code": str(items.get("5", "")).strip(),
        "price": price, "pre": pre,
        "open": _f(items.get("7")), "high": _f(items.get("8")), "low": _f(items.get("9")),
        "chg": chg, "pct": pct,
        "vol": _f(items.get("13")), "amount": _f(items.get("19")),
        "turnover": _f(items.get("1968584")), "vol_ratio": _f(items.get("526792")),
        "avg": _f(items.get("1378761")),
        "limit_up": _f(items.get("69")), "limit_down": _f(items.get("70")),
        "bid1": _f(items.get("24")), "bid1_vol": _f(items.get("25")),
        "ask1": _f(items.get("30")), "ask1_vol": _f(items.get("31")),
        "status": str(items.get("stockStatus", "") or "").strip(),
        "update_time": str(items.get("updateTime", "") or "").strip(),
        "quote_time": str(items.get("time", "") or "").strip(),
    }


def ths_quote(code: str, typ: str = "") -> dict:
    """同花顺实时快照（4 秒缓存）。失败抛 ThsError。"""
    prefix, ref = ths_target(code, typ)

    def load():
        body = _http_get(f"https://d.10jqka.com.cn/v6/realhead/{prefix}/last.js", ref)
        d = _cb_json(body)
        return parse_quote(d.get("items", {}))

    return cached(f"rh:{prefix}", 4.0, load)


def ths_intraday(code: str, typ: str = "") -> dict:
    prefix, ref = ths_target(code, typ)

    def load():
        body = _http_get(f"https://d.10jqka.com.cn/v6/time/{prefix}/last.js", ref)
        d = _cb_json(body)
        v = d.get(prefix) or (next(iter(d.values())) if d else {})
        pts = []
        for ln in str(v.get("data", "")).split(";"):
            p = ln.split(",")
            if len(p) < 5:
                continue
            try:
                pts.append([p[0], float(p[1]), float(p[3]), float(p[4]), float(p[2])])
            except ValueError:
                continue
        return {"ok": True, "name": v.get("name", ""), "pre": _f(v.get("pre")),
                "date": str(v.get("date", "")), "rt": v.get("rt", ""), "points": pts}

    def safe():
        try:
            return load()
        except ThsError as e:
            return {"ok": False, "error": str(e)}

    return cached(f"tm:{prefix}", 20.0, safe)


def ths_kline(code: str, typ: str = "") -> dict:
    """同花顺日K（不复权），90 秒缓存。失败抛 ThsError。"""
    prefix, ref = ths_target(code, typ)

    def load():
        body = _http_get(f"https://d.10jqka.com.cn/v6/line/{prefix}/01/last.js", ref)
        d = _cb_json(body)
        bars = []
        for ln in str(d.get("data", "")).split(";"):
            p = ln.split(",")
            if len(p) < 8:
                continue
            try:
                bars.append([p[0], float(p[1]), float(p[2]), float(p[3]), float(p[4]),
                             float(p[5]), float(p[6])])
            except ValueError:
                continue
        return {"ok": True, "name": d.get("name", ""), "bars": bars}

    return cached(f"kl:{prefix}", 90.0, load)


def board_fast(code: str, typ: str) -> dict | None:
    """板块指数单次快速尝试（3 秒超时，不走重试与全局限速；失败返回 None）。"""
    try:
        prefix, ref = ths_target(code, typ)
    except Exception:  # noqa: BLE001
        return None
    try:
        body = http_get_text(f"https://d.10jqka.com.cn/v6/realhead/{prefix}/last.js",
                             headers={"Referer": ref, "User-Agent": UA, "Accept": "*/*"},
                             timeout=3.0)
        d = _cb_json(body)
        q = parse_quote(d.get("items", {}))
        if q.get("price") is None:
            return None
        return {"price": q.get("price"), "pct": q.get("pct"), "chg": q.get("chg"),
                "pre": q.get("pre"), "amount": q.get("amount"),
                "vol_ratio": q.get("vol_ratio"), "src": "ths"}
    except Exception:  # noqa: BLE001
        return None
