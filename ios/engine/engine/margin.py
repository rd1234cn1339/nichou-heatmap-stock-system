"""两融担保数据（MGR-1 数据源）—— 移植自 Mac 版 watchlist_server.py。

官方权威渠道：中证数据有限责任公司官网「融资融券市场每日数据统计」→ 平均维持担保比例（xlsx）；
个股担保数据：「融资融券担保股票每日数据统计」。
交叉核验 / 回退：东方财富 RPTA_WEB_MARGIN_DAILYTRADE.AVG_GUARANTEE_RATIO。

iOS 差异：缓存文件落在 store.data_root()（App 容器可写目录）；首次启动时从内置种子
（engine/seed_data/*.json）复制到数据目录，离线也能出数据；官网/东财都不可用时优先用磁盘旧值，
不轻易用空数据覆盖。
"""
from __future__ import annotations

import datetime
import io
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .constants import UA
from .store import data_root

CSDATA_HOME = "https://www.csdata.cn"
CSDATA_MARKET_PAGE = CSDATA_HOME + "/cmsmc/cgfb/rzrqsj/rzrqscmrsjtj/index.html"
CSDATA_COLL_PAGE = CSDATA_HOME + "/cmsmc/cgfb/rzrqsj/rzrqscdbqmrsjtj/index.html"
MARGIN_API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
MARGIN_REPORT = "RPTA_WEB_MARGIN_DAILYTRADE"
MARGIN_PAGE_SIZE = 500

SEED_DIR = Path(__file__).resolve().parent / "seed_data"
MARGIN_CACHE_FILE = data_root() / "margin_guarantee.json"        # {日期: 平均担保比例%}
MARGIN_CS_FILE = data_root() / "margin_csdata.json"              # 中证数据官网日度缓存
MARGIN_COLL_FILE = data_root() / "margin_collateral_cache.json"  # 担保股票日度缓存
MARGIN_TTL = 1800.0
_MARGIN_LOCK = threading.Lock()

_MARGIN_CACHE: dict = {"ts": 0.0, "data": {}, "latest_date": "", "latest": None,
                       "error": "", "src": "", "src_label": "", "csdata_url": "", "verify_diff": None}
_MARGIN_CS_CACHE: dict = {"ts": 0.0, "data": {}, "url": "", "error": ""}
_COLL_CACHE: dict = {"ts": 0.0, "date": "", "url": "", "rows": {}, "error": "", "loaded": False}


def _seed_to_data() -> None:
    """首次启动：把内置种子数据复制到可写数据目录（不覆盖已有文件）。"""
    for name in ("margin_guarantee.json", "margin_csdata.json", "margin_collateral_cache.json"):
        dst = data_root() / name
        src = SEED_DIR / name
        if dst.exists() or not src.exists():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        except Exception:  # noqa: BLE001
            pass


_seed_to_data()


def _cs_get(url: str, timeout: float = 20.0) -> bytes:
    from .netutil import http_get_bytes

    return http_get_bytes(url, headers={"Referer": CSDATA_HOME + "/", "Accept": "*/*",
                                        "User-Agent": UA}, timeout=timeout)


def _xlsx_rows(data: bytes) -> list[list[str]]:
    """用标准库解析中证数据官网 xlsx（sharedStrings + sheet1），返回单元格文本矩阵。"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    z = zipfile.ZipFile(io.BytesIO(data))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
    sheets = [n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
    out: list[list[str]] = []
    for sn in sheets[:1]:
        root = ET.fromstring(z.read(sn))
        for row in root.findall(".//m:row", ns):
            cells: dict[int, str] = {}
            for c in row.findall("m:c", ns):
                ref = str(c.get("r") or "")
                m = re.match(r"([A-Z]+)(\d+)", ref)
                if not m:
                    continue
                col = 0
                for ch in m.group(1):
                    col = col * 26 + (ord(ch) - 64)
                v = c.find("m:v", ns)
                val = v.text if v is not None else ""
                if c.get("t") == "s" and val != "":
                    try:
                        val = shared[int(val)]
                    except (ValueError, IndexError):
                        pass
                cells[col - 1] = str(val or "").strip()
            if cells:
                width = max(cells) + 1
                out.append([cells.get(i, "") for i in range(width)])
    return out


def _csdata_links(page_url: str, title_kw: str) -> list[tuple[str, str]]:
    """从官网栏目页提取 (YYYYMMDD, 绝对 xlsx 地址)，按日期倒序。"""
    html = _cs_get(page_url, 15).decode("utf-8", "ignore")
    found: dict[str, str] = {}
    for href, text in re.findall(r'href="([^"]+\.xlsx)"[^>]*>([^<]*)<', html, re.I):
        m = re.search(r"(\d{8})", text)
        if not m or title_kw not in text:
            continue
        url = href if href.startswith("http") else (CSDATA_HOME + href)
        found[m.group(1)] = url
    return sorted(found.items(), reverse=True)


def _excel_date(serial: str) -> str:
    try:
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(serial)))).isoformat()
    except (TypeError, ValueError):
        return ""


def _margin_fetch_csdata(limit: int = 8) -> tuple[dict[str, float], str]:
    """抓取中证数据官网最近 N 个交易日的「平均维持担保比例」（%）。"""
    links = _csdata_links(CSDATA_MARKET_PAGE, "融资融券市场每日数据统计")
    out: dict[str, float] = {}
    latest_url = ""
    for ymd, url in links[:limit]:
        try:
            rows = _xlsx_rows(_cs_get(url, 20))
        except Exception:  # noqa: BLE001
            continue
        date = ""
        ratio = None
        for row in rows:
            joined = "".join(row)
            if "统计指标" in joined and len(row) >= 3 and not date:
                date = _excel_date(row[2])
            if "平均维持担保比例" in joined:
                vals = [x for x in row[1:] if re.fullmatch(r"\d+(\.\d+)?", x)]
                if vals:
                    ratio = float(vals[-1]) * 100.0   # 官网以倍数披露，如 2.45612 → 245.612%
        if not date:
            date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        if ratio is not None:
            out[date] = ratio
            if not latest_url:
                latest_url = url
    return out, latest_url


def _margin_fetch_all() -> dict[str, float]:
    """翻页抓取东方财富「融资融券每日交易统计」AVG_GUARANTEE_RATIO（交叉核验 / 回退源）。"""
    from .netutil import http_get_text

    out: dict[str, float] = {}
    page = 1
    pages = 1
    while page <= pages:
        qs_url = (f"{MARGIN_API}?reportName={MARGIN_REPORT}"
                  f"&columns=STATISTICS_DATE,AVG_GUARANTEE_RATIO"
                  f"&sortColumns=STATISTICS_DATE&sortTypes=-1"
                  f"&pageSize={MARGIN_PAGE_SIZE}&pageNumber={page}&source=WEB&client=WEB")
        t = http_get_text(qs_url, headers={
            "User-Agent": UA, "Referer": "https://data.eastmoney.com/rzrq/zhtjday.html",
            "Accept": "application/json, text/plain, */*",
        }, timeout=15)
        js = json.loads(t)
        res = (js or {}).get("result") or {}
        rows = res.get("data") or []
        if page == 1:
            pages = int(res.get("pages") or 1)
        for it in rows:
            dr = str(it.get("STATISTICS_DATE") or "")[:10]
            v = it.get("AVG_GUARANTEE_RATIO")
            if dr and v is not None:
                try:
                    out[dr] = float(v)
                except (TypeError, ValueError):
                    pass
        page += 1
    return out


def _disk_margin() -> dict[str, float]:
    try:
        if MARGIN_CACHE_FILE.exists():
            old = json.loads(MARGIN_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(old, dict):
                return {k: float(v) for k, v in old.items() if v is not None}
    except Exception:  # noqa: BLE001
        pass
    return {}


def margin_guarantee(force: bool = False) -> dict:
    """两融平均担保比例序列：中证数据官网优先，东方财富交叉核验/历史回退。"""
    now = time.time()
    with _MARGIN_LOCK:
        if not force and _MARGIN_CACHE["data"] and now - _MARGIN_CACHE["ts"] < MARGIN_TTL:
            return dict(_MARGIN_CACHE)
        cs_err, em_err, cs_url = "", "", ""
        cs_data: dict[str, float] = {}
        if not force and _MARGIN_CS_CACHE["data"] and now - _MARGIN_CS_CACHE["ts"] < MARGIN_TTL:
            cs_data = dict(_MARGIN_CS_CACHE["data"])
            cs_url = _MARGIN_CS_CACHE["url"]
        else:
            try:
                cs_data, cs_url = _margin_fetch_csdata()
            except Exception as e:  # noqa: BLE001
                cs_err = str(e)
            if cs_data:
                _MARGIN_CS_CACHE.update({"ts": now, "data": dict(cs_data), "url": cs_url, "error": ""})
                try:
                    old_cs = json.loads(MARGIN_CS_FILE.read_text(encoding="utf-8")) if MARGIN_CS_FILE.exists() else {}
                    merged_cs = dict(old_cs) if isinstance(old_cs, dict) else {}
                    merged_cs.update(cs_data)
                    MARGIN_CS_FILE.write_text(json.dumps(merged_cs, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                    cs_data = merged_cs
                except Exception as e:  # noqa: BLE001
                    cs_err = str(e)
            else:
                cs_err = cs_err or "中证数据官网暂不可用，回退东方财富商业数据"
                if _MARGIN_CS_CACHE["data"]:
                    cs_data = dict(_MARGIN_CS_CACHE["data"])
                    cs_url = _MARGIN_CS_CACHE["url"]
        em_data: dict[str, float] | None = None
        try:
            em_data = _margin_fetch_all()
        except Exception as e:  # noqa: BLE001
            em_err = str(e)
        old = _disk_margin()
        merged: dict[str, float] = dict(old)
        if em_data:
            merged.update(em_data)
        if cs_data:
            merged.update(cs_data)   # 官方权威值优先
        elif not merged and MARGIN_CS_FILE.exists():
            try:
                merged = json.loads(MARGIN_CS_FILE.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                merged = {}
        data = {k: float(v) for k, v in merged.items() if v is not None}
        if data and (em_data or cs_data):
            # 只有真的抓到新数据才写盘（全失败时保留内置历史底稿）
            try:
                MARGIN_CACHE_FILE.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
        latest_date = max(data) if data else ""
        verify_diff = None
        if cs_data and em_data:
            d = max(cs_data)
            if d in em_data:
                verify_diff = round(float(cs_data[d]) - float(em_data[d]), 4)
        src = ("csdata:官网融资融券市场每日数据统计/平均维持担保比例" if cs_data
               else "eastmoney:RPTA_WEB_MARGIN_DAILYTRADE.AVG_GUARANTEE_RATIO")
        src_label = ("中证数据官网（官方权威）· 东方财富交叉核验" if cs_data
                     else "东方财富（商业二次披露，官方源暂不可用）")
        _MARGIN_CACHE.update({
            "ts": now, "data": data, "latest_date": latest_date,
            "latest": data.get(latest_date) if latest_date else None,
            "error": "; ".join(x for x in (cs_err if not cs_data else "", em_err) if x),
            "src": src, "src_label": src_label, "csdata_url": cs_url, "verify_diff": verify_diff,
        })
        return dict(_MARGIN_CACHE)


def margin_payload(force: bool = False) -> dict:
    """供 /api/margin 展示：官方两融平均维持担保比例 + 与商业源核验 + 低于 240% 的区间。"""
    m = margin_guarantee(force=force)
    data: dict[str, float] = m.get("data") or {}
    dates = sorted(data)
    tail = [{"date": d, "ratio": round(float(data[d]), 3)} for d in dates[-60:]]
    below = [d for d in dates if float(data[d]) < 240.0]
    return {
        "ok": True,
        "src": m.get("src"),
        "src_label": m.get("src_label"),
        "official_url": CSDATA_MARKET_PAGE,
        "official_file": (CSDATA_HOME + m["csdata_url"]) if m.get("csdata_url") and not m["csdata_url"].startswith("http") else m.get("csdata_url"),
        "verify_diff": m.get("verify_diff"),
        "threshold": 240.0,
        "latest_date": m.get("latest_date"),
        "latest": m.get("latest"),
        "below_now": bool(m.get("latest") is not None and float(m["latest"]) < 240.0),
        "below_days": len(below),
        "below_last": below[-1] if below else None,
        "count": len(dates),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(m.get("ts") or time.time())),
        "error": m.get("error") or "",
        "tail": tail,
        "channels": {
            "official": "中证数据有限责任公司官网（2025-02-24 起官方披露，四大类18项，独家含平均维持担保比例）",
            "exchange": "沪深北交易所官网（仅每日两融交易汇总，不含平均维持担保比例）",
            "commercial": "东方财富 / 同花顺 / Wind / iFinD / Choice（二次加工或付费终端，用于交叉核验与历史序列）",
            "broker": "券商 APP「标的查询 / 担保品名单」（查具体证券担保资格与折算率，各家折算率不同）",
            "developer": "天软 Tinysoft「融资融券担保券数据」/ 米筐 get_margin_collateral_summary",
        },
    }


def margin_collateral(code: str, force: bool = False) -> dict:
    """按证券代码查中证数据官网「融资融券担保股票每日数据统计」的个股担保数据。"""
    from .analytics import clean_code

    code = clean_code(code)
    now = time.time()
    with _MARGIN_LOCK:
        rows = _COLL_CACHE["rows"]
        if not rows and MARGIN_COLL_FILE.exists():
            # 先读磁盘缓存（含内置种子），避免每次都等官网
            try:
                disk = json.loads(MARGIN_COLL_FILE.read_text(encoding="utf-8"))
                rows = disk.get("rows") or {}
                _COLL_CACHE.update({"date": disk.get("date") or "", "url": disk.get("url") or "", "rows": rows})
            except Exception:  # noqa: BLE001
                pass
        need = force or not _COLL_CACHE["loaded"] or not rows or now - _COLL_CACHE["ts"] > 3600.0
        if need:
            err = ""
            try:
                links = _csdata_links(CSDATA_COLL_PAGE, "融资融券担保股票每日数据统计")
                if not links:
                    raise RuntimeError("官网担保股票列表为空")
                ymd, rel = links[0]
                url = rel if rel.startswith("http") else (CSDATA_HOME + rel)
                date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
                if _COLL_CACHE["date"] == date and _COLL_CACHE["rows"] and not force:
                    rows = _COLL_CACHE["rows"]
                else:
                    table = _xlsx_rows(_cs_get(url, 25))
                    parsed: dict[str, dict] = {}
                    for row in table[2:]:
                        if len(row) < 9 or not re.fullmatch(r"\d{6}", row[1]):
                            continue
                        parsed[row[1]] = {
                            "code": row[1], "name": row[2],
                            "prev_qty_wan": row[3], "qty_delta_wan": row[4], "qty_wan": row[5],
                            "collateral_mv_yi": row[6], "total_mv_yi": row[7], "mv_ratio_pct": row[8],
                        }
                    rows = parsed
                    _COLL_CACHE.update({"ts": now, "date": date, "url": url, "rows": rows, "error": ""})
                    try:
                        MARGIN_COLL_FILE.write_text(json.dumps(
                            {"date": date, "url": url, "rows": rows}, ensure_ascii=False), encoding="utf-8")
                    except Exception:  # noqa: BLE001
                        pass
            except Exception as e:  # noqa: BLE001
                err = str(e)
                if not rows and MARGIN_COLL_FILE.exists():
                    try:
                        disk = json.loads(MARGIN_COLL_FILE.read_text(encoding="utf-8"))
                        rows = disk.get("rows") or {}
                    except Exception:  # noqa: BLE001
                        rows = {}
                _COLL_CACHE["error"] = err
            _COLL_CACHE["loaded"] = True
            if _COLL_CACHE["rows"]:
                rows = _COLL_CACHE["rows"]
        row = rows.get(code)
        return {
            "ok": bool(row), "code": code, "date": _COLL_CACHE["date"],
            "src": "中证数据官网（官方权威）· 融资融券担保股票每日数据统计",
            "url": _COLL_CACHE["url"],
            "row": row,
            "note": "具体证券的担保资格与折算率请以开户券商 APP「担保品名单」为准；此处为官方全市场担保股票统计",
            "error": _COLL_CACHE.get("error") or "",
        }
