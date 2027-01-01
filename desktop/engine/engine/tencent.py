"""腾讯行情：qt.gtimg.cn 批量快照 / ifzq.gtimg.cn 前复权日K。字段位口径与 Mac 版一致。"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

from .constants import UA
from .netutil import NetError, http_get_text

_RE_REF = "https://gu.qq.com/"


def _get(url: str, timeout: float = 8.0) -> str:
    last: Exception | None = None
    for attempt in range(2):
        try:
            return http_get_text(url, headers={"Referer": _RE_REF, "User-Agent": UA},
                                 timeout=timeout, encoding="gbk")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.3 * (attempt + 1))
    raise NetError(f"腾讯行情不可用：{type(last).__name__ if last else '?'}")


def qq_symbol(code: str, typ: str) -> str | None:
    """代码 → 腾讯行情代码。板块指数 880xxx 腾讯未收录，返回 None 由同花顺补齐。"""
    c = str(code).zfill(6)[-6:]
    if typ == "板块指数" or c.startswith("88"):
        return None
    if typ == "指数":
        return ("sh" if c.startswith("000") else "sz") + c
    if c[0] in "569":
        return "sh" + c
    if c[0] in "48":
        return "bj" + c
    return "sz" + c


def qq_batch(pairs: list[tuple[str, str, str]]) -> dict[str, dict]:
    """腾讯批量快照：现价 / 昨收 / 涨跌幅 / 成交额 / 量比 / 总市值。

    pairs: [(key, 腾讯代码, 类型)]，返回 {key: {...}}。
    字段位：3 现价 / 4 昨收 / 31 涨跌额 / 32 涨跌幅% / 37 成交额(万) / 44 流通市值(亿) / 45 总市值(亿) / 49 量比
    """
    if not pairs:
        return {}
    txt = _get("https://qt.gtimg.cn/q=" + ",".join(p[1] for p in pairs))
    by_sym: dict[str, list[str]] = {}
    for ln in txt.strip().split("\n"):
        if '="' not in ln:
            continue
        sym = ln.split("=")[0].strip().replace("v_", "")
        body = ln.split('="', 1)[1].rstrip('";\r')
        by_sym[sym] = body.split("~")

    def num(p, i):
        try:
            v = p[i].strip()
            return float(v) if v not in ("", "--", "None") else None
        except Exception:  # noqa: BLE001
            return None

    out: dict[str, dict] = {}
    for key, sym, _typ in pairs:
        p = by_sym.get(sym)
        if not p or len(p) < 50:
            continue
        cap = num(p, 45)        # 总市值（亿元）
        amt = num(p, 37)        # 成交额（万元）
        out[key] = {
            "price": num(p, 3), "pre": num(p, 4), "chg": num(p, 31), "pct": num(p, 32),
            "amount": (amt * 1e4) if amt is not None else None,
            "vol_ratio": num(p, 49),
            "mktcap": (cap * 1e8) if cap is not None else None,
            "float_cap": (num(p, 44) * 1e8) if num(p, 44) is not None else None,
            "vol_ratio_qq": num(p, 49),
            "src": "qq",
        }
    return out


def kline_pct3(syms: list[str], workers: int = 12) -> dict[str, float]:
    """并发抓腾讯前复权日K（最近 6 根），算 3 日涨幅 = 最新收盘 / 3 个交易日前收盘 - 1。"""

    def one(sym: str):
        for url in (
            f"https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,6,qfq",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={sym},day,,,6,qfq",
        ):
            try:
                t = _get(url, timeout=6.0)
                d = ((json.loads(t).get("data") or {}).get(sym)) or {}
                arr = d.get("qfqday") or d.get("day") or []
                closes = [float(x[2]) for x in arr if len(x) > 2]
                if len(closes) >= 4 and closes[-4] > 0:
                    return sym, round((closes[-1] / closes[-4] - 1) * 100, 2)
            except Exception:  # noqa: BLE001
                continue
        return sym, None

    out: dict[str, float] = {}
    if not syms:
        return out
    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(syms)))) as ex:
        for sym, v in ex.map(one, syms):
            if v is not None:
                out[sym] = v
    return out


def qq_kline(sym: str, n: int = 160) -> list[list]:
    """腾讯前复权日K → [[YYYYMMDD, open, high, low, close, vol(股), amount(元)], ...]。

    三个通道返回的行格式相同：[date, open, close, high, low, vol(手), {}, turnover, amount(万), ...]
    （注意是 开/收/高/低，与同花顺 开/高/低/收 不同，这里统一换算成 开/高/低/收）。
    """
    urls = (
        f"https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={sym},day,,,{n},qfq",
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq",
    )
    for url in urls:
        try:
            t = _get(url, timeout=8.0)
            d = ((json.loads(t).get("data") or {}).get(sym)) or {}
            arr = d.get("qfqday") or d.get("day") or []
            bars = []
            for row in arr:
                if len(row) < 6:
                    continue
                try:
                    date = str(row[0]).replace("-", "")[:8]
                    o, c, h, l = float(row[1]), float(row[2]), float(row[3]), float(row[4])
                    # 腾讯成交量单位是“股”，同花顺是“手”：×100 让 K 线弹窗里的“成交量”口径一致
                    vol = float(row[5]) * 100.0
                    # 行尾：newfqkline 为 [..., vol, {}, turnover, amount(万), ""]
                    #      web.ifzq  为 [..., vol]（无成交额），用“有数值的字段依次取”避免下标错位
                    rest = []
                    for v in row[6:]:
                        if isinstance(v, (int, float)):
                            rest.append(float(v))
                        elif isinstance(v, str):
                            try:
                                rest.append(float(v))
                            except ValueError:
                                pass
                    amt = rest[1] * 1e4 if len(rest) >= 2 else None   # 万元 → 元
                    bars.append([date, o, h, l, c, vol, amt])
                except (TypeError, ValueError):
                    continue
            if bars:
                return bars
        except Exception:  # noqa: BLE001
            continue
    return []


def qq_full_quote(sym: str) -> dict:
    """单只腾讯快照（字段比批量全：开高低 / 换手 / 均价 / 涨跌停 / 买卖一）。"""
    txt = _get("https://qt.gtimg.cn/q=" + sym)
    ln = ""
    for line in txt.strip().split("\n"):
        if '="' in line:
            ln = line
            break
    if not ln:
        raise NetError("腾讯行情返回为空")
    body = ln.split('="', 1)[1].rstrip('";\r')
    p = body.split("~")
    if len(p) < 50:
        raise NetError("腾讯行情字段不足")

    def num(i):
        try:
            v = p[i].strip()
            return float(v) if v not in ("", "--", "None") else None
        except Exception:  # noqa: BLE001
            return None

    pre = num(4)
    price = num(3)
    if price is not None and price <= 0 and pre:
        price = pre
    chg = num(31)
    pct = num(32)
    vol = num(6)   # 成交量（手）
    amt = num(37)  # 成交额（万元）
    return {
        "name": p[1].strip(),
        "code": (p[2].strip() or sym[2:]),
        "price": price, "pre": pre,
        "open": num(5), "high": num(33), "low": num(34),
        "chg": chg, "pct": pct,
        "vol": (vol * 100.0) if vol is not None else None,   # 手 → 股（与同花顺口径一致）
        "amount": (amt * 1e4) if amt is not None else None,
        "turnover": num(38), "vol_ratio": num(49), "avg": num(51),
        "limit_up": None, "limit_down": None,
        "bid1": num(9), "bid1_vol": (num(10) * 100.0) if num(10) is not None else None,
        "ask1": None, "ask1_vol": None,
        "status": "",
        "update_time": (p[30].strip() if len(p) > 30 else ""),
        "quote_time": (p[30].strip() if len(p) > 30 else ""),
        "mktcap": (num(45) * 1e8) if num(45) is not None else None,
        "float_cap": (num(44) * 1e8) if num(44) is not None else None,
    }
