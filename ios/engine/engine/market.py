"""对外数据函数：heatmap / quote / kline / intraday / lookup / items / datasource / settings / 指标 / 回测 / AI。
字段与路由口径对齐 Mac 版 watchlist_server.py。
"""

from __future__ import annotations

import copy
import os
import re
import sys
import time
from pathlib import Path

from . import analytics as an
from . import datasource as ds
from . import eastmoney, margin as mg, offline, settings as st, tencent, ths
from . import ai as ai_mod
from .constants import (BOARD_ALIAS, HM_INDEXES, INDEX_CODES, KINDS, SOURCE_LABELS,
                        exchange_of)
from .netutil import cache_get, cache_set
from .store import STORE, data_root
from .ths import ThsError

HERE = Path(__file__).resolve().parent
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
HTML_FILE = WEB_DIR / "自选股全量清单_2026-12-28.html"
BACKTEST_FILE = WEB_DIR / "自选62只可交易品种_同花顺日K_保留4版回测.html"

# 当前监听的 (host, port)：server.serve() 启动后写入，settings_view 读取
SERVER_STATE = {"host": "127.0.0.1", "port": 8765}


# --------------------------------------------------------------------------- 主页热力图
_hm_cache: dict = {}
_hm_cache_at = 0.0
_hm_lock = __import__("threading").Lock()


def _hm_qq_symbol(code: str, typ: str) -> str | None:
    return tencent.qq_symbol(code, typ)


def _hm_local_last(code: str) -> dict | None:
    """离线兜底：本地全周期日K最后两行（现价 / 昨收 / 涨跌幅 / 成交额）。"""
    try:
        f = an.DAILY_DIR / f"daily_{an.clean_code(code)}.csv"
        if not f.exists():
            return None
        lines = f.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        if len(lines) < 3:
            return None
        a = lines[-2].split(",")
        b = lines[-1].split(",")
        close, pre = float(b[4]), float(a[4])
        if pre <= 0:
            return None
        return {"price": close, "pre": pre, "chg": round(close - pre, 4),
                "pct": round((close / pre - 1) * 100, 2),
                "amount": (float(b[6]) if len(b) > 6 and b[6] else None), "src": "local"}
    except Exception:  # noqa: BLE001
        return None


def heatmap_for(force: bool = False) -> dict:
    """主页热力图快照：自选逐只行情 + 指数条 + 涨跌家数。

    离线优先：非 force 一律读本地落盘快照（offline/heatmap.json），清单指纹一致才返回；
    否则抓取：腾讯批量 → 板块指数走同花顺快速 → 本地日K兜底 → 仍缺留 missing。
    """
    global _hm_cache_at, _hm_cache
    # 服务端节流：force 抓取最小间隔 45s（前端主页轮询 60s + 打开页面强制刷一次，
    # 多端同时打开也不会高频打腾讯接口）；45s 内的重复 force 直接回最近一次抓取结果。
    if force and _hm_cache and (time.time() - _hm_cache_at) < 45:
        out = dict(_hm_cache)
        out["throttled"] = True
        return out
    if not force:
        disk = offline.offline_read("heatmap")
        if (disk and disk.get("ok") and isinstance(disk.get("items"), list)
                and disk.get("list_sig") == offline._offline_list_sig()):
            out = dict(disk)
            out["offline"] = True
            return out
    with STORE.lock:
        items = [dict(x) for x in STORE.items]
    pairs: list[tuple[str, str, str]] = []
    for it in items:
        sym = _hm_qq_symbol(it["代码"], it["类型"])
        if sym:
            pairs.append((it["代码"], sym, it["类型"]))
    idx_pairs = [("idx:" + nm, sym, "指数") for nm, sym, _typ in HM_INDEXES]
    qq: dict[str, dict] = {}
    qq_err = ""
    try:
        qq = tencent.qq_batch(pairs + idx_pairs)
    except Exception as e:  # noqa: BLE001
        qq_err = f"腾讯批量行情不可用：{e}"
    sym_of = {p[0]: p[1] for p in pairs}
    try:
        pct3 = tencent.kline_pct3([sym_of[k] for k in sym_of])
    except Exception:  # noqa: BLE001
        pct3 = {}
    # 指数条（amount=成交额，腾讯快照 37 位万元 → 元；供前端"资金量"展示）
    idx_rows = []
    for nm, sym, _typ in HM_INDEXES:
        d = qq.pop("idx:" + nm, None) or {}
        if d.get("price") is not None:
            idx_rows.append({"name": nm, "price": d.get("price"), "pre": d.get("pre"),
                             "pct": d.get("pct"), "chg": d.get("chg"),
                             "amount": d.get("amount"), "ok": True})
        else:
            idx_rows.append({"name": nm, "ok": False})
    # 逐只合并：腾讯批量 → 板块指数同花顺快速补 → 本地日K离线兜底 → 仍缺则 missing
    rows, missing, src_cnt = [], [], {}
    for it in items:
        code, typ = it["代码"], it["类型"]
        q = dict(qq.get(code) or {})
        if q.get("price") is None and (typ == "板块指数" or code.startswith("88")):
            b = ths.board_fast(code, typ)
            if b:
                q = {**q, **b}
        if q.get("price") is None:
            loc = _hm_local_last(code)
            if loc:
                q = {**q, **loc}
            else:
                missing.append(code)
        sym = sym_of.get(code)
        if sym and sym in pct3 and q.get("pct3") is None:
            q["pct3"] = pct3[sym]
        if q.get("price") is not None:
            src_cnt[q.get("src") or "?"] = src_cnt.get(q.get("src") or "?", 0) + 1
        rows.append({
            **it,
            "price": q.get("price"), "pre": q.get("pre"), "pct": q.get("pct"), "chg": q.get("chg"),
            "amount": q.get("amount"), "vol_ratio": q.get("vol_ratio"),
            "mktcap": q.get("mktcap"), "float_cap": q.get("float_cap"),
            "pct3": q.get("pct3"), "src": q.get("src") or "",
        })
    res = {
        "ok": True,
        "ts": int(time.time()),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "qq+ths" if not qq_err else "quote-fallback",
        "source_note": qq_err,
        "src_counts": src_cnt,
        "indexes": idx_rows,
        "breadth": eastmoney.breadth(),
        "items": rows,
        "missing": missing,
        "list_sig": offline._offline_list_sig(),
        "offline": False,
    }
    try:
        offline.offline_write("heatmap", res)
    except Exception:  # noqa: BLE001
        pass
    with _hm_lock:
        _hm_cache = res
        _hm_cache_at = time.time()
    return res


# --------------------------------------------------------------------------- 单只行情
def _type_guess(code: str) -> str:
    if code in INDEX_CODES:
        return "指数"
    if code in BOARD_ALIAS or code.startswith("88"):
        return "板块指数"
    return ""


def _watchlist_name(code: str) -> str:
    with STORE.lock:
        for it in STORE.items:
            if it["代码"] == code:
                return it.get("名称", "")
    return ""


def _quote_from_last_bar(code: str) -> dict | None:
    return an._quote_from_last_bar(code)


def quote_for(code: str, typ: str = "", source: str | None = None) -> dict:
    """单只实时快照：同花顺 v6 为主；失败回退腾讯行情；再失败用本地日K最后一行兜底。
    返回 quote dict（含 src / src_label / fallback）。"""
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    typ = typ or _type_guess(code)
    key = f"q:{code}:{typ}"
    hit = cache_get(key)
    if hit is not None:
        return hit
    src = (source or ds.current() or "ths").strip() or "ths"
    err_msg = ""
    q: dict | None = None
    try:
        q = dict(ths.ths_quote(code, typ))
        q.setdefault("name", "")
        if not q.get("name"):
            q["name"] = _watchlist_name(code) or ""
        q["src"] = "ths"
        q["src_label"] = SOURCE_LABELS["ths"]
        # 同花顺 realhead 不含总市值/流通市值；iOS 行情详情页要显示，用腾讯补（同代码同口径：元）
        sym = tencent.qq_symbol(code, typ)
        if sym:
            try:
                one = tencent.qq_batch([(code, sym, typ)]).get(code) or {}
                if q.get("mktcap") is None:
                    q["mktcap"] = one.get("mktcap")
                if q.get("float_cap") is None:
                    q["float_cap"] = one.get("float_cap")
            except Exception:  # noqa: BLE001
                pass
    except Exception as e:  # noqa: BLE001
        err_msg = str(e)
        q = None
    if q is None:
        sym = tencent.qq_symbol(code, typ)
        if sym:
            try:
                q = tencent.qq_full_quote(sym)
                if not q.get("name"):
                    q["name"] = _watchlist_name(code) or ""
                q["src"] = "qq"
                q["src_label"] = SOURCE_LABELS["qq"]
                q["fallback"] = f"同花顺不可用，已回退腾讯行情（{err_msg}）"
            except Exception as e2:  # noqa: BLE001
                q = None
                err_msg = f"{err_msg} / {e2}"
        if q is None:
            # 同花顺 + 腾讯均失败：本地日K最后一行兜底（与 Mac 版 get_quote 口径一致）
            last = _quote_from_last_bar(code)
            if last is not None:
                q = dict(last)
                q["name"] = _watchlist_name(code) or ""
                q["src"] = "ths"
                q["src_label"] = SOURCE_LABELS["ths"]
                q["fallback"] = f"同花顺与腾讯行情均不可用，已回退本地日K（{err_msg}）"
        if q is None:
            raise ThsError(f"同花顺与腾讯行情均不可用：{err_msg}")
    cache_set(key, 3.0, q)
    return q


def get_quote(code: str, typ: str = "", source: str | None = None) -> dict:
    """Mac 版 get_quote 同名入口：按当前（或指定）数据源取实时快照。"""
    return quote_for(code, typ, source)


def intraday_for(code: str, typ: str = "", source: str | None = None) -> dict:
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    typ = typ or _type_guess(code)
    try:
        r = ths.ths_intraday(code, typ)
    except ThsError as e:
        return {"ok": False, "error": str(e), "src": "ths"}
    if isinstance(r, dict):
        r = dict(r)
        r.setdefault("src", "ths")
        r.setdefault("src_label", SOURCE_LABELS["ths"])
    return r


def get_intraday(code: str, typ: str = "", source: str | None = None) -> dict:
    return intraday_for(code, typ, source)


def _clip_bars(r):
    """按设置里的「日K根数上限」裁剪 bars（留末尾最新的 N 根）。"""
    try:
        lim = int(st.server_cfg().get("kline_limit") or 0)
    except Exception:  # noqa: BLE001
        lim = 0
    if lim > 0 and isinstance(r, dict) and isinstance(r.get("bars"), list) and len(r["bars"]) > lim:
        r = dict(r)
        r["bars"] = r["bars"][-lim:]
        r["truncated"] = len(r["bars"])
    return r


_FULL_TTL = 20.0
_full_cache: dict[str, tuple] = {}


def _frame_bars(fr) -> list:
    """Frame → bars [[YYYYMMDD, open, high, low, close, vol, amount], ...]。"""
    cols = fr.cols
    ds = cols.get("date") or []
    os_, hs, ls, cs = cols.get("open") or [], cols.get("high") or [], cols.get("low") or [], cols.get("close") or []
    vs, ams = cols.get("volume") or [], cols.get("amount") or []
    out = []
    for i in range(fr.n):
        try:
            d = str(ds[i])[:10].replace("-", "")
            if len(d) != 8:
                continue
            out.append([d, float(os_[i]), float(hs[i]), float(ls[i]), float(cs[i]),
                        float(vs[i]) if i < len(vs) else 0.0,
                        float(ams[i]) if i < len(ams) else 0.0])
        except (TypeError, ValueError, IndexError):
            continue
    out.sort(key=lambda b: b[0])
    return out


def kline_full(code: str, typ: str = "", source: str | None = None) -> dict:
    """全周期日K：直接取策略回测同源的 Frame（本地全周期 daily CSV + 当日实时 bar）。
    与逐笔成交共用同一序列（K 线根数 / 日期 / 价格逐一对应，策略信号里的每个 entry/exit 日期都能在图上找到）；
    无本地 CSV 缓存（指数 / 板块指数等）时回退 kline_for 的最近 140 根。"""
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    typ = typ or _type_guess(code)
    now = time.time()
    hit = _full_cache.get(code)
    if hit and (now - hit[0]) < _FULL_TTL:
        return dict(hit[1])
    res = None
    try:
        fr, quote, _added = an._realtime_frame(code)
        bars = _frame_bars(fr)
        if len(bars) >= 60:
            res = {"ok": True, "name": (quote or {}).get("name") or _watchlist_name(code),
                   "bars": bars, "src": "ths", "via": "本地全周期日K（与回测同口径）",
                   "src_label": SOURCE_LABELS["ths"], "full": True, "count": len(bars)}
    except Exception:  # noqa: BLE001
        res = None
    if res is None:
        res = dict(kline_for(code, typ, source=source))
        res["full_fallback"] = True
    _full_cache[code] = (now, res)
    return dict(res)


def kline_for(code: str, typ: str = "", limit: int = 0, source: str | None = None, full: bool = False) -> dict:
    """日K（默认最近 140 根，同花顺不复权为主；失败回退腾讯前复权）。
    full=True 返回全周期日K（与回测同源），供日线图「全部」显示全部历史买卖点。
    bars=[[YYYYMMDD, open, high, low, close, vol, amount], ...]。"""
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    typ = typ or _type_guess(code)
    if full:
        return kline_full(code, typ, source=source)
    key = f"k:{code}:{typ}"
    hit = cache_get(key)
    if hit is not None:
        r = _clip_bars(hit) if not limit else _clip(hit, limit)
        return r
    res: dict
    try:
        r = ths.ths_kline(code, typ)
        bars = list(r.get("bars") or [])[-140:]
        res = {"ok": True, "name": r.get("name", "") or _watchlist_name(code), "bars": bars,
               "src": "ths", "via": "同花顺v6", "src_label": SOURCE_LABELS["ths"]}
    except Exception as e:  # noqa: BLE001
        sym = tencent.qq_symbol(code, typ)
        bars = tencent.qq_kline(sym, 160) if sym else []
        if not bars:
            res = {"ok": False, "error": f"同花顺与腾讯日K均不可用：{e}", "src": "ths"}
        else:
            res = {"ok": True, "name": _watchlist_name(code), "bars": bars[-140:],
                   "src": "qq", "via": "腾讯前复权日K", "src_label": SOURCE_LABELS["qq"],
                   "fallback": f"同花顺日K不可用，已回退腾讯（{e}）"}
    cache_set(key, 60.0, res)
    return _clip(res, limit) if limit else _clip_bars(res)


def get_kline(code: str, typ: str = "", source: str | None = None) -> dict:
    return kline_for(code, typ, limit=0, source=source)


def _clip(r: dict, limit: int) -> dict:
    if limit and limit > 0 and isinstance(r.get("bars"), list) and len(r["bars"]) > limit:
        r = dict(r)
        r["bars"] = r["bars"][-limit:]
        r["truncated"] = len(r["bars"])
    return r


# --------------------------------------------------------------------------- 自选清单增删查
def _infer_meta(code: str, name: str, typ_hint: str = "") -> dict:
    up = name.upper()
    if code in BOARD_ALIAS or code.startswith("88"):
        typ, ex = "板块指数", "同花顺板块"
    else:
        ex = "上交所" if code[0] in "569" else ("深交所" if code[0] in "0123" else "")
        if "ETF" in up:
            typ = "ETF"
        elif "LOF" in up:
            typ = "LOF"
        elif code in INDEX_CODES or typ_hint == "指数":
            typ = "指数"
        else:
            typ = "股票"
    return {"类型": typ, "交易所": ex, "可交易": "否" if typ in ("指数", "板块指数") else "是"}


def lookup(code: str) -> dict:
    code = re.sub(r"\D", "", str(code))
    if len(code) != 6:
        raise ThsError("请输入 6 位数字代码")
    typ_guess = "指数" if code in INDEX_CODES else ("板块指数" if (code in BOARD_ALIAS or code.startswith("88")) else "")
    q = quote_for(code, typ_guess)
    meta = _infer_meta(code, q.get("name", ""))
    if q.get("name"):
        meta = _infer_meta(code, q["name"])
    elif typ_guess:
        meta = _infer_meta(code, "")
    return {"ok": True, "code": code, "quote": q, "meta": meta}


def add_item(payload: dict) -> tuple[int, dict]:
    code = re.sub(r"\D", "", str(payload.get("代码") or payload.get("code") or ""))
    if len(code) != 6:
        return 400, {"ok": False, "error": "请输入 6 位数字代码"}
    with STORE.lock:
        if any(x["代码"] == code for x in STORE.items):
            return 409, {"ok": False, "error": "该代码已在自选清单中"}
    typ_guess = "指数" if code in INDEX_CODES else ("板块指数" if (code in BOARD_ALIAS or code.startswith("88")) else "")
    try:
        q = quote_for(code, typ_guess)
    except ThsError as e:
        return 400, {"ok": False, "error": str(e)}
    name = str(payload.get("名称") or "").strip() or str(q.get("name") or "").strip()
    if not name:
        return 400, {"ok": False, "error": "同花顺未返回该代码名称，无法添加"}
    meta = _infer_meta(code, name)
    item = {
        "代码": code,
        "名称": name,
        "类型": str(payload.get("类型") or meta["类型"]),
        "交易所": str(payload.get("交易所") or meta["交易所"]),
        "行业": str(payload.get("行业") or "").strip() or "未分类",
        "可交易": str(payload.get("可交易") or meta["可交易"]),
    }
    if item["类型"] not in KINDS:
        item["类型"] = meta["类型"]
    with STORE.lock:
        if any(x["代码"] == code for x in STORE.items):
            return 409, {"ok": False, "error": "该代码已在自选清单中"}
        STORE.items.append(item)
        for i, row in enumerate(STORE.items, 1):
            row["序号"] = i
        STORE.save()
        return 200, {"ok": True, "item": dict(item), "state": STORE.snapshot()}


def delete_item(code: str) -> tuple[int, dict]:
    code = re.sub(r"\D", "", str(code)).zfill(6)[-6:]
    with STORE.lock:
        before = len(STORE.items)
        STORE.items = [x for x in STORE.items if x["代码"] != code]
        if len(STORE.items) == before:
            return 404, {"ok": False, "error": "自选清单中没有该代码"}
        for i, row in enumerate(STORE.items, 1):
            row["序号"] = i
        STORE.save()
        return 200, {"ok": True, "state": STORE.snapshot()}


def export_csv() -> bytes:
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["序号", "代码", "名称", "类型", "交易所", "行业", "可交易"])
    with STORE.lock:
        for r in STORE.items:
            w.writerow([r["序号"], r["代码"], r["名称"], r["类型"], r["交易所"], r["行业"], r["可交易"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def engine_info() -> dict:
    from . import __version__

    with STORE.lock:
        n = len(STORE.items)
    return {"ok": True, "engine": "nichou-embedded", "version": __version__, "api_version": "2.0.0", "items": n,
            "sources": SOURCE_LABELS, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "features": ["heatmap", "quote", "kline", "intraday", "lookup", "indicator", "chip",
                         "realtime", "backtest", "margin", "ai_review", "realtime_ai",
                         "offline", "settings", "datasource", "web_ui"]}


# --------------------------------------------------------------------------- 数据源
def _default_probe_code() -> str:
    code = "588170"
    with STORE.lock:
        for x in STORE.items:
            if x.get("可交易") == "是":
                code = x["代码"]
                break
    return code


def datasource_config() -> dict:
    """当前数据源配置 + 各源可用性诊断（iOS 内嵌：仅同花顺 v6）。"""
    return ds.status(_default_probe_code())


def set_datasource(payload: dict) -> tuple[int, dict]:
    try:
        ds.set_config(payload or {})
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    return 200, {"ok": True, **datasource_config()}


def test_datasource(payload: dict) -> tuple[int, dict]:
    try:
        out = ds.test_config(payload or {}, _default_probe_code())
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    return 200, {"ok": True, **out}


# --------------------------------------------------------------------------- 设置（大模型接口 + 服务器）
def _realtime_summary() -> dict:
    rc = st.realtime_cfg()
    label = (rc["model"] + "（自定义接口）") if rc["custom_ready"] else "未配置（只用自定义接口）"
    return {"mode": "custom", "model": rc["model"], "custom_ready": rc["custom_ready"],
            "effective": label, "builtin_models": []}


def _lan_ip() -> str:
    """本机局域网 IPv4（UDP connect 取默认出口网卡地址，不发包；失败返回空串）。"""
    try:
        import socket

        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:  # noqa: BLE001
        pass
    return ""


def settings_view() -> dict:
    raw = st.read_raw()
    srv = raw["server"]
    cur_port = SERVER_STATE.get("port") or srv.get("port")
    cur_host = SERVER_STATE.get("host") or srv.get("host")
    # 对外展示地址：监听 0.0.0.0 时不能把 0.0.0.0 当链接给出，换成局域网 IP（取不到就退回 127.0.0.1）
    shown_host = cur_host
    if cur_host in ("0.0.0.0", ""):
        shown_host = _lan_ip() or "127.0.0.1"
    elif cur_host == "localhost":
        shown_host = "127.0.0.1"
    ok, why = st.llm_ready(raw["llm"])
    return {
        "ok": True,
        "config": st.masked(raw),
        "runtime": {
            "pid": os.getpid(),
            "port": cur_port,
            "host": cur_host,
            "url": f"http://{shown_host}:{cur_port}/",
            "lan_ip": _lan_ip(),
            "lan_url": f"http://{_lan_ip() or shown_host}:{cur_port}/" if cur_host == "0.0.0.0" else "",
            "restart_required": bool(cur_port != srv.get("port") or cur_host != srv.get("host")),
            "python": sys.version.split()[0],
            "cwd": str(HERE),
        },
        "datasource": ds.current(),
        "datasource_label": ds.SOURCE_LABELS.get(ds.current(), ds.current()),
        "datasource_updated_at": ds.config().get("updated_at", ""),
        "llm_status": {"ready": ok, "detail": why},
        "realtime": _realtime_summary(),
        "files": {"settings": str(st.CONF_FILE), "datasource": str(ds.CONF_FILE)},
        "embedded": True,
    }


def save_settings(payload: dict) -> tuple[int, dict]:
    try:
        st.update(payload or {})
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    srv = (payload or {}).get("server") or {}
    if isinstance(srv, dict) and srv.get("data_source"):
        try:
            ds.set_config({"source": srv["data_source"]})
        except ValueError:
            pass
    out = settings_view()
    out["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return 200, out


def test_settings_llm(payload: dict) -> tuple[int, dict]:
    """按表单草稿探活大模型接口（不落盘）。"""
    if isinstance(payload, dict) and payload.get("realtime"):
        d = payload.get("llm") if isinstance(payload.get("llm"), dict) else payload
        saved = st.read_raw()["llm"]
        try:
            if isinstance(d, dict):
                cur = copy.deepcopy(saved)
                for k in ("base_url", "model", "realtime_mode", "temperature",
                          "max_tokens", "timeout", "extra_headers"):
                    if k in d and d[k] is not None:
                        cur[k] = d[k]
                if str(d.get("api_key") or "").strip():
                    cur["api_key"] = str(d["api_key"]).strip()
                if d.get("clear_key") and not str(d.get("api_key") or "").strip():
                    cur["api_key"] = ""
                rc = st.realtime_cfg(cur)
                msg = [{"role": "user", "content": "只回复两个字：可用"}]
                t0 = time.time()
                if not rc["custom_ready"]:
                    return 200, {"ok": True, "probe": {"ok": False, "error": "实时计算只用自定义大模型接口，但接口地址 / 模型名称 / API Key 未填全"}}
                model, content = st.call_llm(msg, max_tokens=0, timeout=30.0, cfg=rc["cfg"])
                return 200, {"ok": True, "probe": {"ok": True,
                            "detail": f"实时计算通道可用（自定义接口）：{model.get('name') or model.get('id')}（{time.time() - t0:.2f}s）",
                            "reply": content[:60], "model": model}}
        except Exception as e:  # noqa: BLE001
            return 200, {"ok": True, "probe": {"ok": False, "error": str(e)[:300]}}
    d = payload.get("llm") if isinstance(payload, dict) and isinstance(payload.get("llm"), dict) else (payload or {})
    return 200, {"ok": True, **st.probe(d)}


# --------------------------------------------------------------------------- 策略指标 / 回测 / 筹码 / 两融 / AI（转发到 analytics / margin / ai）
def indicator_for(code: str) -> dict:
    return an.indicator_for(code)


def chip_for(code: str) -> dict:
    return an.chip_for(code)


def realtime_for(code: str) -> dict:
    return an.realtime_for(code)


def backtest_for(code: str, with_trades: bool = True) -> dict:
    return an.backtest_for(code, with_trades)


def margin_payload(force: bool = False) -> dict:
    return mg.margin_payload(force=force)


def margin_collateral(code: str, force: bool = False) -> dict:
    return mg.margin_collateral(code, force=force)


def ai_review_for(code: str, force: bool = False) -> dict:
    return ai_mod.ai_review_for(code, force)


def realtime_ai_for(code: str, force: bool = False) -> dict:
    return ai_mod.realtime_ai_for(code, force)
