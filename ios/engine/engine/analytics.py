"""策略指标 / 回测 / 筹码分布 / 实时重算 —— 移植自 Mac 版 watchlist_server.py。

与 Mac 版的差异只在「数据读取」：
  - Mac 版用 pandas.read_csv 读 ths_watchlist/daily_<code>.csv；这里用标准库 csv 读成纯 Python 的 Frame
    （engine.chip_core.Frame），再交给同一套语义等价的 system_versions7_pool / chip_core 计算；
  - 实时报价：Mac 版 get_quote → 同花顺 v6 / 自定义源；这里沿用 market.quote_for（同花顺 v6 主、腾讯回退、本地日K兜底）；
  - 本地日K缓存目录：数据目录/ths_watchlist（首次启动时从内置 zip 种子解压）。
"""
from __future__ import annotations

import csv
import json
import math
import re
import threading
import time
import zipfile
from pathlib import Path

from . import chip_core as cc
from . import margin as mg
from . import system_versions7_pool as sv
from .constants import IND_VERSIONS, VERSION_DESC, VERSION_NAME
from .store import STORE, data_root

DAILY_DIR = data_root() / "ths_watchlist"
_ZIP_SEED = Path(__file__).resolve().parent / "seed_data" / "ths_watchlist.zip"

CHIP_KEEP = 300
CHIP_QMAX = 1000


class DataError(Exception):
    """本地日K数据缺失或策略计算失败（对用户可读）。"""


# --------------------------------------------------------------------------- 数据种子：首次启动解压日K缓存
_SEED_LOCK = threading.Lock()


def ensure_daily_seed() -> int:
    """把内置 ths_watchlist.zip 解压到数据目录/ths_watchlist（只补缺失文件，不覆盖用户已更新的）。
    返回当前可用日K文件数。"""
    try:
        DAILY_DIR.mkdir(parents=True, exist_ok=True)
        with _SEED_LOCK:
            if _ZIP_SEED.exists():
                try:
                    with zipfile.ZipFile(_ZIP_SEED) as z:
                        for name in z.namelist():
                            base = name.rsplit("/", 1)[-1]
                            if not base.startswith("daily_") or not base.endswith(".csv"):
                                continue
                            dst = DAILY_DIR / base
                            if dst.exists() and dst.stat().st_size > 0:
                                continue
                            data = z.read(name)
                            tmp = dst.with_suffix(".csv.tmp")
                            tmp.write_bytes(data)
                            tmp.replace(dst)
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
    try:
        return sum(1 for _ in DAILY_DIR.glob("daily_*.csv"))
    except Exception:  # noqa: BLE001
        return 0


def clean_code(code: str) -> str:
    c = re.sub(r"\D", "", str(code or ""))
    if len(c) != 6:
        raise DataError("请输入 6 位数字代码")
    return c


def _fnum(v, nd: int = 4):
    try:
        x = float(v)
        if x != x:  # NaN
            return None
        return round(x, nd)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- 日K CSV → Frame
_NEED_COLS = ("date", "open", "high", "low", "close", "volume", "amount", "turnover")
_NUM_COLS = ("open", "high", "low", "close", "volume", "amount", "turnover", "factor")


def read_daily_csv(f: Path) -> cc.Frame:
    """读 daily_<code>.csv → Frame。逐行 dropna（date/open/high/low/close/volume/amount/turnover 任一缺失即丢）。"""
    with f.open("r", encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh)
        cols_present = set(rd.fieldnames or [])
        missing = [c for c in _NEED_COLS if c not in cols_present]
        if missing:
            raise DataError(f"{f.name} 缺少列：{'、'.join(sorted(missing))}")
        out: dict[str, list] = {c: [] for c in rd.fieldnames or [] if c not in ("", None)}
        has_factor = "factor" in out
        need = _NEED_COLS
        for row in rd:
            r = {}
            ok = True
            for k in need:
                v = row.get(k)
                if v is None:
                    ok = False
                    break
                try:
                    if k == "date":
                        s = str(v).strip()
                        if not s or s.lower() in ("nan", "none"):
                            ok = False
                            break
                        r[k] = s[:10]
                    else:
                        x = float(v)
                        if x != x:
                            ok = False
                            break
                        r[k] = x
                except (TypeError, ValueError):
                    ok = False
                    break
            if not ok:
                continue
            d = r["date"]
            if not re.match(r"^\d{4}-\d{2}-\d{2}", d):
                # 兼容 20250102 这种无横杠格式
                d8 = re.sub(r"\D", "", d)
                d = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) >= 8 else d
            out["date"].append(d)
            for k in _NUM_COLS:
                if k in out:
                    if k == "factor":
                        try:
                            fv = float(row.get("factor") or 1.0)
                            out["factor"].append(fv if fv == fv and fv > 0 else 1.0)
                        except (TypeError, ValueError):
                            out["factor"].append(1.0)
                    else:
                        out[k].append(r[k])
    if not has_factor:
        out["factor"] = [1.0] * len(out["date"])
    return cc.Frame(out)


def _raw_bar(quote: dict, prev_factor: float) -> dict | None:
    """把实时报价拼成一根「今天」的日K bar（与本地 daily CSV 同口径）。"""
    ut = str(quote.get("update_time") or "").strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", ut)
    if not m:
        return None
    try:
        price = float(quote.get("price") or 0)
        vol = float(quote.get("vol") or 0)
        amt = float(quote.get("amount") or 0)
        open_ = float(quote.get("open") or 0)
        high = float(quote.get("high") or 0)
        low = float(quote.get("low") or 0)
        turn = float(quote.get("turnover") or 0) / 100.0
    except (TypeError, ValueError):
        return None
    if not (price > 0 and vol > 0 and amt > 0):
        return None
    pre = float(quote.get("pre") or 0)
    factor = float(prev_factor or 1.0)
    if not (high >= low and high > 0):
        high, low = price, price
    return {
        "date": m.group(1),
        "open": open_ or price,
        "high": high,
        "low": low,
        "close": price,
        "volume": vol * factor,
        "amount": amt,
        "turnover": turn,
        "factor": factor,
    }


def _quote_from_last_bar(code: str) -> dict | None:
    """同花顺实时报价不可用（限流/403）时，用本地全周期日K最后一行兜底构造 quote。"""
    f = DAILY_DIR / f"daily_{clean_code(code)}.csv"
    if not f.exists():
        return None
    try:
        fr = read_daily_csv(f)
    except Exception:  # noqa: BLE001
        return None
    n = fr.n
    if n <= 0:
        return None
    last = fr.row(n - 1)
    prev = fr.row(n - 2) if n > 1 else last
    return {
        "price": float(last["close"]), "pre": float(prev["close"]),
        "open": float(last["open"]), "high": float(last["high"]), "low": float(last["low"]),
        "vol": float(last["volume"]), "amount": float(last["amount"]),
        "turnover": float(last["turnover"]) * 100.0,
        "status": "离线兜底", "update_time": str(last["date"])[:10] + " 15:00",
    }


def _realtime_frame(code: str):
    """返回 (含今日实时bar的Frame, quote, 是否追加了今日bar)。"""
    from . import market

    code = clean_code(code)
    f = DAILY_DIR / f"daily_{code}.csv"
    quote_err = None
    try:
        quote = market.get_quote(code)
    except Exception as e:  # noqa: BLE001
        quote = None
        quote_err = e
    if f.exists():
        raw = read_daily_csv(f)
    else:
        if quote is None:
            raise DataError(f"本地日K缓存缺失且同花顺接口不可用：{quote_err}")
        kl = market.get_kline(code)
        bars = (kl or {}).get("bars") or []
        if len(bars) < 80:
            raise DataError(f"本地日K缓存缺失且实时日K不足 80 根（{f.name}），无法计算策略指标")
        rows = []
        for b in bars:
            try:
                rows.append({
                    "date": f"{b[0][:4]}-{b[0][4:6]}-{b[0][6:8]}",
                    "open": float(b[1]), "high": float(b[2]), "low": float(b[3]), "close": float(b[4]),
                    "volume": float(b[5]), "amount": float(b[6]), "turnover": 0.0, "factor": 1.0,
                })
            except (ValueError, IndexError):
                continue
        rows.sort(key=lambda r: r["date"])
        ded: dict[str, dict] = {}
        for r in rows:
            ded[r["date"]] = r
        rows = [ded[k] for k in sorted(ded)]
        cols = {k: [r[k] for r in rows] for k in ("date", "open", "high", "low", "close", "volume", "amount", "turnover", "factor")}
        raw = cc.Frame(cols)
        if raw.n:
            qvol = float(quote.get("vol") or 0)
            qturn = float(quote.get("turnover") or 0) / 100.0 if quote else 0.0
            if qvol > 0 and qturn > 0:
                shares = qvol / qturn
                raw["turnover"] = [min(0.99, v / shares) for v in raw["volume"]]
    if quote is None:
        quote = _quote_from_last_bar(code)
        if quote is None:
            raise DataError(f"同花顺实时报价不可用：{quote_err}")
    if raw.n < 80:
        raise DataError(f"{f.name} 仅有 {raw.n} 个交易日，少于策略预热期，无法计算指标/回测")
    last_date = str(raw["date"][-1])
    prev_factor = float(raw["factor"][-1]) if "factor" in raw.cols else 1.0
    bar = _raw_bar(quote, prev_factor)
    added = False
    if bar and bar["date"] > last_date:
        raw = raw.copy()
        raw.add_rows([bar])
        added = True
    elif bar and bar["date"] == last_date:
        raw = raw.copy()
        for k in ("open", "high", "low", "close", "volume", "amount", "turnover"):
            raw.cols[k][-1] = bar[k]
    return raw, quote, added


# --------------------------------------------------------------------------- 引擎准备与缓存
_PREP_CACHE: dict[str, tuple] = {}
_PREP_LOCK = threading.Lock()


def _prepared(code: str):
    """计算并缓存 (日K Frame, 7版信号 dict, P7Params)；按文件 mtime + 两融数据更新时间失效。"""
    code = clean_code(code)
    f = DAILY_DIR / f"daily_{code}.csv"
    if not f.exists():
        raise DataError(
            f"本地日K缓存缺失（ths_watchlist/daily_{code}.csv 不存在），无法计算策略指标与回测；"
            "该品种可能是指数/板块，或同花顺历史日K尚未抓全"
        )
    mtime = f.stat().st_mtime
    margin_stats = mg.margin_guarantee()
    margin_ts = float(margin_stats.get("ts") or 0.0)
    with _PREP_LOCK:
        hit = _PREP_CACHE.get(code)
        if hit and hit[0] == mtime and hit[4] == margin_ts:
            return hit[1], hit[2], hit[3]
    raw = read_daily_csv(f)
    if raw.n < 80:
        raise DataError(f"{f.name} 仅有 {raw.n} 个交易日，少于策略预热期，无法计算指标/回测")
    p = sv.P7Params(alpha=1.43, fixed_target=0.842 if code == "588170" else None)
    try:
        d = sv.prepare_v7(raw, p)
        sv.attach_guarantee(d, margin_stats.get("data") or {})
        sv.attach_nominal(d, code, p)
        sigs = _all_signals(d, p)
    except Exception as e:  # noqa: BLE001
        raise DataError(f"策略指标计算失败：{e}") from e
    with _PREP_LOCK:
        _PREP_CACHE[code] = (mtime, d, sigs, p, margin_ts)
    return d, sigs, p


def _all_signals(d, p) -> dict:
    return {
        "V2-A": sv.signals_v2(d, p),
        "V2-B": sv.signals_v2(d, p),
        "V4-1": sv.signals_v4(d, p, "V4-1"),
        "V4-2": sv.signals_v4(d, p, "V4-2"),
        "V4-3": sv.signals_v4(d, p, "V4-3"),
        "MGR-1": sv.signals_margin(d, p),
        "SP-1": sv.signals_sanpo(d, p),
    }


def _sum(sig: list) -> int:
    return sum(1 for x in sig if x)


# --------------------------------------------------------------------------- 实时计算
def _realtime_compute(code: str):
    """实时计算核心：返回 (indicator_payload, d, sigs, p, quote, added)。"""
    raw, quote, added = _realtime_frame(code)
    p = sv.P7Params(alpha=1.43, fixed_target=0.842 if code == "588170" else None)
    try:
        d = sv.prepare_v7(raw, p)
        sv.attach_guarantee(d, mg.margin_guarantee().get("data") or {})
        sv.attach_nominal(d, code, p)
        sigs = _all_signals(d, p)
    except Exception as e:  # noqa: BLE001
        raise DataError(f"实时策略指标计算失败：{e}") from e
    out = _indicator_payload(code, d, sigs, p)
    out["realtime"] = True
    out["today_added"] = added
    out["quote"] = {
        "price": _fnum(quote.get("price")), "pre": _fnum(quote.get("pre")),
        "open": _fnum(quote.get("open")), "high": _fnum(quote.get("high")),
        "low": _fnum(quote.get("low")), "vol": _fnum(quote.get("vol"), 0),
        "amount": _fnum(quote.get("amount"), 2), "turnover": _fnum(quote.get("turnover")),
        "status": quote.get("status"), "update_time": quote.get("update_time"),
        "src": quote.get("src") or "ths",
        "src_label": quote.get("src_label") or "同花顺 v6",
        "fallback": quote.get("fallback"),
    }
    out["source"] = quote.get("src") or "ths"
    out["source_label"] = quote.get("src_label") or "同花顺 v6"
    return out, d, sigs, p, quote, added


def realtime_for(code: str) -> dict:
    """实时计算：用实时报价（今日 bar）+ 同花顺全周期日K，重算 7 版策略信号 / 逐笔 / 冰点。"""
    code = clean_code(code)
    out, *_rest = _realtime_compute(code)
    return out


def _realtime_backtest_payload(code: str, d, sigs: dict, p) -> dict:
    """实时帧（全周期日K + 今日实时bar）上的七版回测：与 backtest_for 同结构。"""
    out = {
        "ok": True,
        "code": code,
        "start": _date8(d, 0),
        "end": _date8(d, -1),
        "bars": d.n,
        "params": _params_info(p),
        "cost": "原版零成本（未计滑点/佣金）",
        "versions": [],
        "last": _last_state(d, p),
        "realtime": True,
    }
    for ver in IND_VERSIONS:
        trades, s = sv.backtest_v7(d, ver, p, sig=sigs[ver])
        recs = [dict(t) for t in trades]
        item = _bt_version_item(ver, s, sigs[ver], recs, out["end"])
        item["trades"] = recs[-30:]
        out["versions"].append(item)
    return out


# --------------------------------------------------------------------------- 状态 / 参数
def _date8(d, i) -> str:
    return str(d.cols["date"][i])[:10]


def _last_state(d, p) -> dict:
    last = d.row(d.n - 1)
    cap = float(last["ice_amt_max_1y"]) if "ice_amt_max_1y" in d.cols else float("nan")

    def ltb(k):
        v = last.get(k)
        return bool(v) if v == v else False

    return {
        "date": str(last["date"])[:10],
        "close": _fnum(last["close"]),
        "profit_ratio_pct": round(float(last["profit_ratio"]) * 100.0, 2),
        "ext": ltb("ext"),
        "profit_cold": ltb("profit_cold"),
        "ice_vol_ok": ltb("ice_vol_ok"),
        "amount": _fnum(last["amount"], 2),
        "ice_amt_max": _fnum(cap, 2),
        "ice_amt_cap": _fnum(cap / p.ice_vol_div, 2),
        "ice_amt_ratio": _fnum(last["ice_amt_ratio"], 4),
        "vr": _fnum(last["vr"]),
        "chg_pct": _fnum(last["chg"]),
        "ma5": _fnum(last["ma5"]),
    }


def _params_info(p) -> dict:
    return {
        "alpha": p.alpha,
        "warmup": p.warmup,
        "ext_profit_pct": round(p.ext_profit * 100, 1),
        "ice_lookback_years": p.ice_lookback_years,
        "ice_vol_div": p.ice_vol_div,
        "ice_def": (f"获利盘≤{p.ext_profit * 100:.0f}% 且成交金额 < T 日前"
                    f"{p.ice_lookback_years} 年（不含 T 日）最高成交金额的 1/{p.ice_vol_div:g}"),
        "vr_min": p.vr_min,
        "chg_min": p.chg_min,
        "reb_cap_pct": round(p.reb_cap * 100, 1),
        "target_mode": ("固定目标 0.842（588170 原版）" if p.fixed_target is not None
                        else f"相对目标 +{sv.GAIN_FROM_0842 * 100:.2f}%"),
        "stop_r": p.stop_r,
        "v2_stop_pct": round(p.v2_stop * 100, 1),
        "guarantee_thr": p.guarantee_thr,
        "fib_stop_r": p.fib_stop_r,
        "mgr_desc": (f"两融平均担保比例<{p.guarantee_thr:g}% 入场 · 跌破 1−{p.fib_stop_r:g} "
                     f"回撤位（S=L+(1−{p.fib_stop_r:g})×(P−L)，两日确认）次日开盘卖出；目标止盈："
                     + ("固定 0.842（588170 原版）" if p.fixed_target is not None
                        else f"相对目标 +{sv.GAIN_FROM_0842 * 100:.2f}%")),
        "sp_zt_thr": p.sp_zt_thr,
        "sp_zt_thr_20": p.sp_zt_thr_20,
        "sp_break_days": p.sp_break_days,
        "sp_entry_days": p.sp_entry_days,
        "sp_lookback": p.sp_lookback,
        "sp_vol_mult": p.sp_vol_mult,
        "sp_dedup": p.sp_dedup,
        "sp_ztc_cap": p.sp_ztc_cap,
        "sp_stop_pct": round(p.sp_stop * 100, 1),
        "sp_hold": p.sp_hold,
        "sp_desc": (f"涨停（名义涨幅≥{p.sp_zt_thr:g}%、20cm 标的≥{p.sp_zt_thr_20:g}%）开盘价=启动位 · "
                    f"{p.sp_break_days} 日内收盘跌破启动位后 {p.sp_entry_days} 日内放量阳线"
                    f"（量≥前5日均量×{p.sp_vol_mult:g}）站回启动位入场 · 目标止盈 + "
                    f"信号日最低价×(1−{p.sp_stop * 100:g}%) 止损 + 最长持有 {p.sp_hold} 日"),
    }


# --------------------------------------------------------------------------- 指标
def indicator_for(code: str) -> dict:
    """7 版策略信号日 + 筹码获利盘序列（供日K图叠加指标）。"""
    code = clean_code(code)
    d, sigs, p = _prepared(code)
    return _indicator_payload(code, d, sigs, p)


def _indicator_payload(code: str, d, sigs, p) -> dict:
    n = d.n
    dates = [str(x)[:10].replace("-", "")[:8] for x in d.cols["date"]]
    per: dict[str, list[str]] = {}
    for ver in IND_VERSIONS:
        for i, on in enumerate(sigs[ver]):
            if on:
                per.setdefault(dates[i], []).append(ver)
    signals = [{"d": k, "v": per[k]} for k in sorted(per)]
    tail = max(0, n - 260)
    profit_ratio = d.cols.get("profit_ratio") or []
    profit = [[dates[i], round(float(profit_ratio[i]) * 100.0, 1)] for i in range(tail, n)]
    ice_ratio = []
    if "ice_amt_ratio" in d.cols:
        ir = d.cols["ice_amt_ratio"]
        ice_ratio = [[dates[i], round(float(ir[i]), 4) if (ir[i] == ir[i] and math.isfinite(float(ir[i]))) else None]
                     for i in range(tail, n)]
    else:
        ice_ratio = [[dates[i], None] for i in range(tail, n)]
    ext = d.cols.get("ext") or []
    ice_dates = [dates[i] for i in range(n) if bool(ext[i])]
    guarantee = []
    if "guarantee_ratio" in d.cols:
        gr = d.cols["guarantee_ratio"]
        guarantee = [[dates[i], round(float(gr[i]), 3) if gr[i] == gr[i] else None] for i in range(tail, n)]
    else:
        guarantee = [[dates[i], None] for i in range(tail, n)]
    end_date = _date8(d, -1)
    trades_out: dict[str, list[dict]] = {}
    positions: dict[str, bool] = {}
    all_recs: dict[str, list[dict]] = {}
    for ver in IND_VERSIONS:
        trades, _ = sv.backtest_v7(d, ver, p, sig=sigs[ver])
        recs = [dict(t) for t in trades]
        all_recs[ver] = recs
        items: list[dict] = []
        for r in recs:
            items.append({
                "sig": str(r.get("sig_date", "")).replace("-", ""),
                "entry": str(r.get("entry_date", "")).replace("-", ""),
                "exit": str(r.get("exit_date", "")).replace("-", ""),
                "entry_px": _fnum(r.get("entry_px"), 3),
                "exit_px": _fnum(r.get("exit_px"), 3),
                "ret": _fnum(r.get("ret"), 2),
                "days": r.get("days"),
                "reason": str(r.get("reason", "")),
            })
        trades_out[ver] = items
        lastr = recs[-1] if recs else None
        positions[ver] = bool(lastr and str(lastr.get("exit_date", "")) == end_date
                              and "未触发" in str(lastr.get("reason", "")))
    pend_vals: dict[str, bool] = {}
    for ver in IND_VERSIONS:
        try:
            pend_vals[ver] = bool(sv.signals_pending(d, p, ver))
        except Exception:  # noqa: BLE001
            pend_vals[ver] = False
    pending = {v: bool(pend_vals[v] and not positions.get(v)) for v in IND_VERSIONS}
    return {
        "ok": True,
        "code": code,
        "as_of": end_date,
        "bars": n,
        "params": _params_info(p),
        "signals": signals,
        "signal_counts": {v: _sum(sigs[v]) for v in IND_VERSIONS},
        "trade_counts": {v: len(trades_out.get(v) or []) for v in IND_VERSIONS},
        "pending": pending,
        "pending_date": end_date,
        "profit": profit,
        "ice_ratio": ice_ratio,
        "ice_dates": ice_dates,
        "guarantee": guarantee,
        "margin": mg.margin_payload(),
        "trades": trades_out,
        "positions": positions,
        "last": _last_state(d, p),
    }


# --------------------------------------------------------------------------- 筹码分布
def _chip_series(d) -> dict:
    """逐日筹码分布（展示用）：按价格网格的千分位整数权重（稀疏存非零格）+ 关键价位。"""
    grid = [float(x) for x in d.attrs["chip_grid"]]
    dist = d.attrs.get("chip_dist") or []
    n = d.n
    s0 = max(0, n - CHIP_KEEP)

    def _q(i: int, q: float) -> float:
        row = dist[i]
        cum = []
        s = 0.0
        for x in row:
            s += x
            cum.append(s)
        if cum[-1] <= 0:
            return float("nan")
        tot = cum[-1]
        return cc.interp(q, [c / tot for c in cum], grid)

    days: dict[str, dict] = {}
    peak_price = d.cols.get("peak_price") or []
    peak_share = d.cols.get("peak_share") or []
    profit_ratio = d.cols.get("profit_ratio") or []
    avg_cost = d.cols.get("avg_cost") or []
    date_col = d.cols["date"]
    for i in range(s0, n):
        row = dist[i]
        tot = float(sum(row))
        if tot <= 0:
            continue
        v = [x / tot * CHIP_QMAX for x in row]
        q = [int(math.floor(x + 1e-9)) for x in v]
        rem = CHIP_QMAX - sum(q)
        if rem:
            am = max(range(len(row)), key=lambda j: row[j])
            q[am] += rem
        nz = [j for j, x in enumerate(q) if x]
        _dk = str(date_col[i]).replace("-", "")[:8]
        days[_dk] = {
            "i": [int(x) for x in nz],
            "q": [int(q[j]) for j in nz],
            "p05": round(_q(i, 0.05), 4),
            "p15": round(_q(i, 0.15), 4),
            "p50": round(_q(i, 0.50), 4),
            "p85": round(_q(i, 0.85), 4),
            "p95": round(_q(i, 0.95), 4),
            "peak": round(float(peak_price[i]), 4),
            "pshare": round(float(peak_share[i]) * 100.0, 2),
            "profit": round(float(profit_ratio[i]) * 100.0, 1),
            "avg": round(float(avg_cost[i]), 4),
        }
    up = d.attrs.get("chip_up", 1.43)
    try:
        up = float(up)
    except (TypeError, ValueError):
        up = 1.43
    return {
        "ok": True,
        "code": "",
        "grid": [round(float(x), 4) for x in grid],
        "bins": int(len(grid)),
        "qmax": CHIP_QMAX,
        "alpha": up,
        "days_n": len(days),
        "dates": list(days.keys()),
        "days": days,
        "basis": "前复权日K（引擎同一序列）+ 换手衰减 alpha=1.43 + 当日三角分布（与指标/回测同一递推）",
    }


def chip_for(code: str) -> dict:
    """逐日筹码分布（悬停日K图查看该日筹码峰 + 70% / 90% 筹码区间）。"""
    code = clean_code(code)
    raw, quote, added = _realtime_frame(code)
    p = sv.P7Params(alpha=1.43, fixed_target=0.842 if code == "588170" else None)
    dist: list = []
    d = cc.compute_chip(raw, cc.ChipParams(decay_alpha=p.alpha, bins=p.bins), dist_out=dist)
    d.attrs["chip_dist"] = dist
    out = _chip_series(d)
    out["code"] = code
    out["alpha"] = float(p.alpha)
    out["as_of"] = str(d.cols["date"][-1])[:10]
    out["realtime_today"] = bool(added or True)
    out["quote_time"] = str((quote or {}).get("update_time") or "")
    out["src"] = (quote or {}).get("src") or "ths"
    return out


# --------------------------------------------------------------------------- 回测
def _bt_version_item(ver: str, s: dict, sig: list, recs: list[dict], end: str) -> dict:
    nm, nver = VERSION_NAME.get(ver, ("", ""))
    lastr = recs[-1] if recs else None
    holdings = bool(lastr and str(lastr.get("exit_date", "")) == end
                   and "未触发" in str(lastr.get("reason", "")))
    return {
        "version": ver,
        "name": nm,
        "ver": nver,
        "future": False,
        "desc": VERSION_DESC.get(ver, ""),
        "summary": s,
        "n_signals": _sum(sig),
        "n_trades": int(s.get("n") or 0),
        "holding": holdings,
    }


def backtest_for(code: str, with_trades: bool = True) -> dict:
    """对单只标的跑 7 版回测（零成本原版口径）。"""
    code = clean_code(code)
    d, sigs, p = _prepared(code)
    out = {
        "ok": True,
        "code": code,
        "start": _date8(d, 0),
        "end": _date8(d, -1),
        "bars": d.n,
        "params": _params_info(p),
        "cost": "原版零成本（未计滑点/佣金）",
        "versions": [],
        "last": _last_state(d, p),
    }
    for ver in IND_VERSIONS:
        trades, s = sv.backtest_v7(d, ver, p, sig=sigs[ver])
        recs = [dict(t) for t in trades]
        item = _bt_version_item(ver, s, sigs[ver], recs, out["end"])
        if with_trades:
            item["trades"] = recs[-30:]
        out["versions"].append(item)
    return out
