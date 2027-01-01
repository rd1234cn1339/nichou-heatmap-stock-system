# -*- coding: utf-8 -*-
"""纯 Python 7 版策略引擎 —— Mac 版 system_versions7_pool.py 的等价移植（无 numpy/pandas）。

冻结口径（逐行对齐 Mac 版）：
  V2-A 纯冰点买入 · 目标止盈无止损
  V2-B 纯冰点买入 · 目标止盈 + -8% 止损
  V4-1 冰点转强：冰点后放量阳线收复 MA5（量比≥1.2、涨幅≥1%、反弹≤25%）
  V4-2 冰点右足：V4-1 + 右脚下沉不破前低
  V4-3 冰点背离：V4-2 + 相邻冰点段 DIF 底背离
  MGR-1 两融担保低吸：担保比例 < 240% 入场 · 1−0.618 回撤位两日确认止损
  SP-1 二次启动·三破七入：涨停开盘价=启动位 · 三破七入 · 信号日最低价×(1−5%) 止损
  V7-A / V7-B 含未来函数（仅上限对照，网页端按用户要求未展示）
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from .chip_core import ChipParams, Frame, compute_chip, f, NaN, isnan

VERSIONS = ["V2-A", "V2-B", "V4-1", "V4-2", "V4-3", "MGR-1", "SP-1", "V7-A", "V7-B"]
FUTURE_VERSIONS = {"V7-A", "V7-B"}
GAIN_FROM_0842 = 0.842 / 0.695 - 1.0


@dataclass
class P7Params:
    alpha: float = 1.43
    bins: int = 120
    warmup: int = 60
    ext_profit: float = 0.10
    ice_lookback_years: int = 1
    ice_vol_div: float = 3.0
    seg_gap: int = 5
    window: int = 3
    vr_min: float = 1.2
    chg_min: float = 1.0
    reb_cap: float = 0.25
    right_foot_lookback: int = 60
    right_foot_cap: float = 1.15
    right_foot_tol: float = 0.99
    right_foot_rise: float = 1.05
    fixed_target: float | None = None
    gain_target: float = GAIN_FROM_0842
    stop_r: float = 0.382
    v2_stop: float = 0.08
    guarantee_thr: float = 240.0
    fib_stop_r: float = 0.618
    sp_zt_thr: float = 9.5
    sp_zt_thr_20: float = 19.5
    sp_break_days: int = 3
    sp_entry_days: int = 7
    sp_lookback: int = 12
    sp_vol_mult: float = 1.2
    sp_dedup: int = 5
    sp_ztc_cap: float = 1.02
    sp_stop: float = 0.05
    sp_hold: int = 10
    slip_k: float = 0.0
    commission: float = 0.0
    slip_lo: float = 0.0005
    slip_hi: float = 0.0040


# --------------------------------------------------------------------------- 小工具
def _na(v) -> bool:
    return v != v or v is None


def _vals(d, k) -> list:
    return d.cols[k]


def _date_str(v) -> str:
    """date 列统一为 'YYYY-MM-DD' 字符串。"""
    return str(v)[:10].replace("/", "-")


def _minus_one_year(datestr: str, years: int) -> str:
    """日期减 years 年（对应 pd.DateOffset(years=1)）：2-29 落到 2-28。"""
    try:
        y, m, dd = int(datestr[0:4]), int(datestr[5:7]), int(datestr[8:10])
    except (ValueError, IndexError):
        return datestr
    y2 = y - years
    m2, d2 = m, dd
    if m == 2 and dd == 29:
        # 目标年非闰年
        leap = (y2 % 4 == 0 and (y2 % 100 != 0 or y2 % 400 == 0))
        if not leap:
            d2 = 28
    return f"{y2:04d}-{m2:02d}-{d2:02d}"


def atr14(d: Frame) -> list:
    """14 日 ATR（Wilder）：a[13]=mean(tr[:14])，a[i]=(13*a[i-1]+tr[i])/14。"""
    h, l, c = d.cols["high"], d.cols["low"], d.cols["close"]
    n = d.n
    tr = [NaN] * n
    for i in range(n):
        hh, ll = f(h[i]), f(l[i])
        pc = f(c[i - 1]) if i > 0 else NaN
        a = hh - ll
        if pc == pc:
            b = abs(hh - pc)
            cc = abs(ll - pc)
            if b > a:
                a = b
            if cc > a:
                a = cc
        tr[i] = a
    out = [NaN] * n
    if n >= 14:
        s = 0.0
        cnt = 0
        for i in range(14):
            if tr[i] == tr[i]:
                s += tr[i]
                cnt += 1
        out[13] = s / cnt if cnt else NaN
    for i in range(14, n):
        prev = out[i - 1]
        if prev == prev and tr[i] == tr[i]:
            out[i] = (13.0 * prev + tr[i]) / 14.0
        else:
            out[i] = NaN
    return out


def _ice_amt_max_1y(d: Frame, years: int = 1) -> list:
    """T 日之前 years 年内（不含 T 日）最高成交金额；不足一年用可得全部历史。"""
    dates = d.cols["date"]
    amt = [f(x) for x in d.cols["amount"]]
    n = d.n
    cap = [NaN] * n
    left = 0
    dq: deque[int] = deque()
    for i in range(n):
        cutoff = _minus_one_year(str(dates[i])[:10], years)
        while left < i and str(dates[left])[:10] <= cutoff:
            if dq and dq[0] == left:
                dq.popleft()
            left += 1
        if i > 0:
            j = i - 1
            while dq and amt[dq[-1]] <= amt[j]:
                dq.pop()
            dq.append(j)
        cap[i] = amt[dq[0]] if dq else NaN
    return cap


# --------------------------------------------------------------------------- prepare_v7
def prepare_v7(raw: Frame, p: P7Params, real1030: dict | None = None) -> Frame:
    """raw 需含 date/open/high/low/close/volume/amount/turnover（升序）。"""
    d = raw.copy()
    if "date" in d.cols:
        d.cols["date"] = [_date_str(x) for x in d.cols["date"]]
    _dist: list = []
    d = compute_chip(d, ChipParams(decay_alpha=p.alpha, bins=p.bins), dist_out=_dist)
    if _dist and len(_dist) == d.n:
        d.attrs["chip_dist"] = _dist
    d.attrs["chip_up"] = float(p.alpha)
    n = d.n
    c = d.cols["close"]
    h = d.cols["high"]
    l = d.cols["low"]
    v = d.cols["volume"]
    o = d.cols["open"]
    # ma5 / vma5(shift1) / vr / chg / yang
    # ma5 与 Mac 版 pandas `c.rolling(5).mean()` 同序：滚动求和（非「先和再除」），
    # 否则 5 个 0.878 平均时与 pandas 差 1 ulp，`close > ma5` 的边界会被翻转。
    ma5 = _roll(c, 5)
    vma5_base = _roll(v, 5)
    vma5 = [NaN] + vma5_base[:-1] if n else []
    d.cols["ma5"] = ma5
    d.cols["vma5"] = vma5
    d.cols["vr"] = [v[i] / vma5[i] if vma5[i] == vma5[i] and vma5[i] != 0 else NaN for i in range(n)]
    chg = [NaN] * n
    for i in range(1, n):
        a = f(c[i - 1])
        b = f(c[i])
        if a == a and b == b and a != 0:
            chg[i] = (b / a - 1.0) * 100.0
    d.cols["chg"] = chg
    yang = []
    for i in range(n):
        cc, oo = f(c[i]), f(o[i])
        prev = f(c[i - 1]) if i > 0 else NaN
        yang.append(bool(cc > oo and cc > prev))
    d.cols["yang"] = yang
    ema12 = _ewm(c, 12)
    ema26 = _ewm(c, 26)
    dif = [ema12[i] - ema26[i] if ema12[i] == ema12[i] and ema26[i] == ema26[i] else NaN for i in range(n)]
    d.cols["dif"] = dif
    cap = _ice_amt_max_1y(d, p.ice_lookback_years)
    amt = d.cols["amount"]
    d.cols["ice_amt_max_1y"] = cap
    d.cols["ice_amt_ratio"] = [amt[i] / cap[i] if cap[i] == cap[i] and cap[i] != 0 else NaN for i in range(n)]
    profit = d.cols["profit_ratio"]
    d.cols["profit_cold"] = [bool(profit[i] <= p.ext_profit) for i in range(n)]
    d.cols["ice_vol_ok"] = [bool(amt[i] < cap[i] / p.ice_vol_div) for i in range(n)]
    d.cols["ext"] = [bool(d.cols["profit_cold"][i] and d.cols["ice_vol_ok"][i]) for i in range(n)]
    d.cols["vwap"] = [amt[i] / v[i] if f(v[i]) > 0 else NaN for i in range(n)]
    if real1030 is not None:
        r1030 = [f(real1030.get(d.cols["date"][i])) for i in range(n)]
    else:
        r1030 = [NaN] * n
    d.cols["real1030"] = r1030
    vwap = d.cols["vwap"]
    d.cols["p1030"] = [vwap[i] if r1030[i] != r1030[i] else r1030[i] for i in range(n)]

    # 冰点段 segs / seg_low / seg_dif / last_seg
    ext = d.cols["ext"]
    ext_idx = [i for i in range(n) if ext[i]]
    segs: list[tuple[int, int]] = []
    if ext_idx:
        cur = [ext_idx[0]]
        for i in ext_idx[1:]:
            if i - cur[-1] <= p.seg_gap:
                cur.append(i)
            else:
                segs.append((cur[0], cur[-1]))
                cur = [i]
        segs.append((cur[0], cur[-1]))
    seg_of = [-1] * n
    for k, (a, b) in enumerate(segs):
        for i in range(a, b + 1):
            seg_of[i] = k
    last_seg = [-1] * n
    k = -1
    for i in range(n):
        if seg_of[i] >= 0:
            k = seg_of[i]
        last_seg[i] = k
    seg_low = []
    seg_dif = []
    for a, b in segs:
        lo_v = min(f(l[i]) for i in range(a, b + 1))
        df_v = min(f(dif[i]) for i in range(a, b + 1))
        seg_low.append(float(lo_v))
        seg_dif.append(float(df_v))
    d.attrs["segs"] = segs
    d.attrs["seg_low"] = seg_low
    d.attrs["seg_dif"] = seg_dif
    d.attrs["last_seg"] = last_seg

    # 滑点
    if p.slip_k > 0:
        atr = atr14(d)
        slip = []
        for i in range(n):
            a = atr[i]
            cc = f(c[i])
            if a == a and cc > 0:
                s = p.slip_k * a / cc
                if s < p.slip_lo:
                    s = p.slip_lo
                elif s > p.slip_hi:
                    s = p.slip_hi
                slip.append(s)
            else:
                slip.append(0.001)
        d.cols["slip"] = slip
    else:
        d.cols["slip"] = [0.0] * n
    return d


def _roll(col: list, w: int) -> list:
    """rolling(w).mean() —— 与 pandas 3.1（numpy 2.x）的快速路径同一口径：

    首窗 mean = sum(col[0:w]) / w；之后逐步增量 mean += (x[i] - x[i-w]) / w。
    「先累加再除」与它可能差 1 ulp（对 close > ma5 这类严格比较会翻转信号），
    所以这里刻意按增量口径实现，而不是简单求和再除。
    """
    n = len(col)
    out = [NaN] * n
    if w <= 0 or n < w:
        return out
    vals = [f(x) for x in col]
    s = 0.0
    for j in range(w):
        x = vals[j]
        if x != x:
            return _slow_roll(vals, w)
        s += x
    mean = s / w
    out[w - 1] = mean
    for i in range(w, n):
        x = vals[i]
        if x != x or vals[i - w] != vals[i - w]:
            return _slow_roll(vals, w)
        mean = mean + (x - vals[i - w]) / w
        out[i] = mean
    return out


def _slow_roll(vals: list, w: int) -> list:
    """含 NaN 时的滚动均值（窗口内有 NaN → 结果 NaN，与 pandas 一致）。"""
    n = len(vals)
    out = [NaN] * n
    if w <= 0 or n < w:
        return out
    for i in range(w - 1, n):
        s = 0.0
        ok = True
        for j in range(i - w + 1, i + 1):
            x = vals[j]
            if x != x:
                ok = False
                break
            s += x
        out[i] = s / w if ok else NaN
    return out


def _ewm(col: list, span: int) -> list:
    n = len(col)
    out = [NaN] * n
    if n == 0:
        return out
    a = 2.0 / (span + 1.0)
    y = f(col[0])
    out[0] = y
    for i in range(1, n):
        x = f(col[i])
        if x != x:
            out[i] = y if y == y else NaN
            continue
        if y != y:
            y = x
        else:
            y = (1.0 - a) * y + a * x
        out[i] = y
    return out


# --------------------------------------------------------------------------- 信号
def _right_foot_ok(d: Frame, p: P7Params, i: int) -> bool:
    k = int(d.attrs["last_seg"][i])
    if k < 0:
        return False
    segs = d.attrs["segs"]
    a1, _ = segs[k]
    low1 = d.attrs["seg_low"][k]
    start = max(a1 - p.right_foot_lookback, 0)
    if start >= a1:
        return False
    lows = d.cols["low"]
    win = [f(lows[j]) for j in range(start, a1)]
    if not win:
        return False
    low0 = min(win)
    # argmin 首次出现位置
    idx0 = start + win.index(low0)
    if low1 < low0 * p.right_foot_tol or low1 > low0 * p.right_foot_cap:
        return False
    highs = d.cols["high"]
    mid = [f(highs[j]) for j in range(idx0, a1)]
    if not mid:
        return False
    mid_high = max(mid)
    return mid_high >= low0 * p.right_foot_rise


def _bottom_div_ok(d: Frame, i: int) -> bool:
    k = int(d.attrs["last_seg"][i])
    if k <= 0:
        return False
    sd = d.attrs["seg_dif"]
    return sd[k] > sd[k - 1]


def _confirm_base(d: Frame, p: P7Params, i: int) -> bool:
    if not (bool(d.cols["yang"][i]) and f(d.cols["close"][i]) > f(d.cols["ma5"][i])
            and f(d.cols["vr"][i]) >= p.vr_min and f(d.cols["chg"][i]) >= p.chg_min):
        return False
    lo = max(i - p.window, 0)
    ext = d.cols["ext"]
    ext_pos = [j for j in range(lo, i + 1) if ext[j]]
    if not ext_pos:
        return False
    lows = d.cols["low"]
    low = min(f(lows[j]) for j in range(ext_pos[-1], i + 1))
    if not (low > 0):
        return False
    return f(d.cols["close"][i]) / low - 1.0 <= p.reb_cap


def signals_v2(d: Frame, p: P7Params) -> list:
    """纯冰点信号：T 日收盘获利盘 ≤10% 且成交金额 < 过去一年最高成交金额的 1/3。"""
    n = d.n
    s = [False] * n
    ext = d.cols["ext"]
    for i in range(p.warmup, n - 1):
        s[i] = bool(ext[i])
    return s


def signals_v4(d: Frame, p: P7Params, variant: str) -> list:
    """variant ∈ {'V4-1','V4-2','V4-3'}；T 日收盘放量右侧确认。"""
    assert variant in ("V4-1", "V4-2", "V4-3")
    n = d.n
    s = [False] * n
    for i in range(p.warmup, n - 1):
        if not _confirm_base(d, p, i):
            continue
        if variant in ("V4-2", "V4-3") and not _right_foot_ok(d, p, i):
            continue
        if variant == "V4-3" and not _bottom_div_ok(d, i):
            continue
        s[i] = True
    return s


def signals_pending(d: Frame, p: P7Params, variant: str) -> bool:
    """最后一根 K 线是否构成「待入场」信号日。"""
    n = d.n
    if n <= p.warmup:
        return False
    i = n - 1
    if variant in ("V2-A", "V2-B"):
        return bool(d.cols["ext"][i])
    if variant == "MGR-1":
        if "guarantee_ratio" not in d.cols:
            return False
        v = d.cols["guarantee_ratio"][i]
        return bool(v == v and v is not None and float(v) < p.guarantee_thr)
    if variant == "SP-1":
        if "nom_open" not in d.cols:
            return False
        return bool(signals_sanpo(d, p)[i])
    if variant not in ("V4-1", "V4-2", "V4-3"):
        return False
    if not _confirm_base(d, p, i):
        return False
    if variant in ("V4-2", "V4-3") and not _right_foot_ok(d, p, i):
        return False
    if variant == "V4-3" and not _bottom_div_ok(d, i):
        return False
    return True


def signals_v7(d: Frame, p: P7Params) -> list:
    return signals_v4(d, p, "V4-1")


def attach_guarantee(d: Frame, series: dict | None) -> Frame:
    """把两融平均担保比例（{YYYY-MM-DD: 百分比值}）按交易日 join 成 d["guarantee_ratio"]。"""
    dates = d.cols["date"]
    out = []
    for dt in dates:
        v = (series or {}).get(str(dt)[:10])
        out.append(f(v) if v is not None else NaN)
    d.cols["guarantee_ratio"] = out
    return d


def signals_margin(d: Frame, p: P7Params) -> list:
    """MGR-1 两融担保低吸：T 日收盘两融平均担保比例 < guarantee_thr → T+1 开盘买。"""
    n = d.n
    s = [False] * n
    if "guarantee_ratio" not in d.cols:
        return s
    g = d.cols["guarantee_ratio"]
    for i in range(p.warmup, n - 1):
        v = g[i]
        if v == v and v is not None and float(v) < p.guarantee_thr:
            s[i] = True
    return s


def _limit_thr(code: str | None, p: P7Params) -> float:
    c = str(code or "")
    if c.startswith(("688", "689", "588", "300", "301", "159948")) or c in ("159948",):
        return float(p.sp_zt_thr_20)
    return float(p.sp_zt_thr)


def attach_nominal(d: Frame, code: str | None = None, p: P7Params | None = None) -> Frame:
    """把前复权日K还原为「名义价」（= 前复权价 × 复权因子 factor），供 SP-1 判真实涨停。"""
    n = d.n
    if "factor" in d.cols:
        fac = [f(x) for x in d.cols["factor"]]
    else:
        fac = [1.0] * n
    fac = [(x if (x == x and x > 0) else 1.0) for x in fac]
    for k in ("open", "high", "low", "close"):
        src = d.cols[k]
        d.cols["nom_" + k] = [f(src[i]) * fac[i] for i in range(n)]
    nc = d.cols["nom_close"]
    chg_nom = [NaN] * n
    for i in range(1, n):
        a = nc[i - 1]
        b = nc[i]
        if a == a and b == b and a != 0:
            chg_nom[i] = (b / a - 1.0) * 100.0
    d.cols["chg_nom"] = chg_nom
    d.attrs["zt_thr"] = _limit_thr(code, p or P7Params())
    return d


def _sanpo_zts(d: Frame) -> list:
    thr = float(d.attrs.get("zt_thr", 9.5))
    g = d.cols["chg_nom"]
    n = d.n
    ok = [bool(g[i] == g[i] and g[i] >= thr) for i in range(n)]
    if n:
        ok[0] = False
    return ok


def signals_sanpo(d: Frame, p: P7Params) -> list:
    """SP-1 二次启动·三破七入。"""
    n = d.n
    s = [False] * n
    if "nom_open" not in d.cols:
        return s
    o = d.cols["nom_open"]
    l = d.cols["nom_low"]
    c = d.cols["nom_close"]
    yang = d.cols["yang"]
    vr = d.cols["vr"]
    zt = _sanpo_zts(d)
    last = -10 ** 9
    for t in range(max(p.warmup, 30), n):
        if t - last <= p.sp_dedup:
            continue
        if zt[t] or not bool(yang[t]):
            continue
        z = -1
        for j in range(t - 2, max(t - p.sp_lookback, 0) - 1, -1):
            if zt[j]:
                z = j
                break
        if z < 0:
            continue
        ZTO, ZTL, ZTC = float(o[z]), float(l[z]), float(c[z])
        if ZTC <= ZTO:
            continue
        b = -1
        for k in range(z + 1, t):
            if c[k] < ZTO:
                b = k
                break
        if b < 0 or (b - z) > p.sp_break_days or (t - b) > p.sp_entry_days:
            continue
        if not (ZTO < c[t] <= ZTC * p.sp_ztc_cap):
            continue
        if not (float(vr[t]) >= p.sp_vol_mult):
            continue
        s[t] = True
        last = t
    return s


# --------------------------------------------------------------------------- 出场
def _sanpo_exit(d: Frame, e: int, ep_raw: float, target: float,
                stop_px: float, p: P7Params):
    n = d.n
    hi, lo, cl, op = d.cols["high"], d.cols["low"], d.cols["close"], d.cols["open"]
    last = min(e + p.sp_hold - 1, n - 1)
    for j in range(e, last + 1):
        if j > e and float(op[j]) <= stop_px:
            return j, float(op[j]), "止损(跳空)"
        if float(lo[j]) <= stop_px:
            return j, stop_px, "止损"
        if float(op[j]) >= target:
            return j, float(op[j]), "目标高开"
        if float(hi[j]) >= target:
            return j, target, "目标触及"
    return last, float(cl[last]), "到期"


def _target(ep_raw: float, p: P7Params) -> float:
    return float(p.fixed_target) if p.fixed_target is not None else ep_raw * (1.0 + p.gain_target)


def _trail_exit(d: Frame, e: int, ep_raw: float, target: float, p: P7Params,
                start: int | None = None, stop_r: float | None = None):
    n = d.n
    r = p.stop_r if stop_r is None else stop_r
    hi, lo, cl, op = d.cols["high"], d.cols["low"], d.cols["close"], d.cols["open"]
    P, L = float(hi[e]), float(lo[e])
    broke = False
    for j in range((e + 1) if start is None else start, n):
        S = L + (1.0 - r) * (P - L)
        pc = float(cl[j - 1])
        if broke and pc < S:
            return j, float(op[j]), "止损(确认)"
        broke = pc < S
        if float(op[j]) >= target:
            return j, float(op[j]), "目标高开"
        if float(hi[j]) >= target:
            return j, target, "目标触及"
        P = max(P, float(hi[j]))
        L = min(L, float(lo[j]))
    return n - 1, float(cl[n - 1]), "未触发(持仓中)"


def _fib_trail_exit(d: Frame, e: int, ep_raw: float, target: float, p: P7Params):
    return _trail_exit(d, e, ep_raw, target, p, stop_r=p.fib_stop_r)


def _fixed_exit(d: Frame, e: int, ep_raw: float, target: float, stop_loss: float | None):
    n = d.n
    hi, cl, op = d.cols["high"], d.cols["close"], d.cols["open"]
    for j in range(e + 1, n):
        if stop_loss is not None and float(cl[j - 1]) < ep_raw * (1.0 - stop_loss):
            return j, float(op[j]), "止损"
        if float(op[j]) >= target:
            return j, float(op[j]), "目标高开"
        if float(hi[j]) >= target:
            return j, target, "目标触及"
    return n - 1, float(cl[n - 1]), "未触发(持仓中)"


# --------------------------------------------------------------------------- 打包 / 统计
def _pack(d: Frame, i: int, e: int, xi: int, ep_raw: float, xp_raw: float,
          reason: str, p: P7Params, sig_label: str, extra: dict | None = None) -> dict:
    slip = d.cols["slip"]
    ep = ep_raw * (1.0 + float(slip[e]))
    xp = xp_raw * (1.0 - float(slip[xi]))
    ret = (xp * (1.0 - p.commission) / (ep * (1.0 + p.commission)) - 1.0) * 100.0
    op, lo = d.cols["open"], d.cols["low"]
    open_exit = (reason in ("止损", "止损(确认)", "止损(跳空)", "目标高开")
                 and abs(float(xp_raw) - float(op[xi])) < 1e-6)
    if open_exit:
        chi = float(op[xi])
        if xi > e:
            lo_min = min(min(float(lo[j]) for j in range(e, xi)), chi)
        else:
            lo_min = chi
    else:
        lo_min = min(float(lo[j]) for j in range(e, xi + 1))
    dates = d.cols["date"]
    row = {
        "sig_date": _date_str(dates[i]),
        "entry_date": _date_str(dates[e]),
        "entry_px": round(float(ep_raw), 4),
        "exit_date": _date_str(dates[xi]),
        "exit_px": round(float(xp_raw), 4),
        "ret": round(ret, 3),
        "days": int(xi - e),
        "mae": round((lo_min / ep_raw - 1.0) * 100.0, 2),
        "reason": reason,
        "version": sig_label,
        # 内部字段（不进前端 / 不进离线快照）：持仓 bar 区间 + 成本校准后的入场价，
        # 供 summarize_v7 构建逐日权益曲线（最大回撤按日算，不再只按成交时点算）
        "_e": int(e), "_x": int(xi), "_ep_cost": float(ep),
    }
    if extra:
        row.update(extra)
    return row


def summarize_v7(trades: list[dict], d: Frame | None = None,
                 p: P7Params | None = None) -> dict:
    """七版统计。mdd 口径（2026-12-31 二次修正，用户要求与逐笔「最大浮亏」统一）：
    - 最大回撤 = 全部成交中最深的一笔账面浮亏（min(mae)），与逐笔明细「最大浮亏」列
      完全同源同值——空仓段无持仓无回撤，持仓期的回撤就是当笔浮亏，两处不再出现两个数；
    - 0 笔交易 → mdd=None（前端显示「—」）；
    - 历史教训：更早的逐日权益曲线口径（realized×close/成本 校准）虽然更"学术"，
      但因峰值含前期盈利，与单笔 MAE 数值不一致，用户明确要求合并为同一口径。
    盈亏比 pf 口径（2026-12-31 修正）：平均盈利 / 平均亏损（中文交易语境的"盈亏比"），
    全赢→None（前端显示 ∞）、全亏→None（前端显示 0.00 由前端处理，均值无意义），
    不再用总盈利/总亏损（profit factor，V2-B 会显示 26.2 这类"离谱"数字）。"""
    if not trades:
        return dict(n=0, win=0, winrate=None, avg=None, avg_w=None, avg_l=None,
                    pf=None, total=0.0, mdd=None, days=None, worst=None, best=None)
    n = len(trades)
    rets = [float(t["ret"]) for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    eq = []
    c = 1.0
    for r in rets:
        c *= (1.0 + r / 100.0)
        eq.append(c)
    total = round((eq[-1] - 1.0) * 100, 2)

    # ---- 最大回撤 = 最差单笔最大浮亏（与逐笔明细「最大浮亏」列同源同值）----
    # 每笔的 mae 已在 _pack 按「持仓区间最低价(含滑点/佣金校准口径) / 入场价 - 1」算好，
    # 组合层面直接取最深一笔；与逐笔明细对账必然一致。
    maes = [float(t["mae"]) for t in trades if t.get("mae") is not None]
    mdd = min(maes) if maes else 0.0

    days = [float(t["days"]) for t in trades]
    avg_w = None
    avg_l = None
    pf = None
    if wins:
        avg_w = round(sum(wins) / len(wins), 2)
    if losses:
        avg_l = round(sum(losses) / len(losses), 2)
    # 盈亏比 = 平均盈利 / 平均亏损（两边都存在且亏损均值非 0 才有意义；全赢/全亏 → None，前端显示 ∞ / 0.00）
    if avg_w is not None and avg_l is not None and avg_l != 0:
        pf = round(avg_w / abs(avg_l), 2)
    return dict(
        n=n, win=len(wins), winrate=round(len(wins) / n * 100, 1),
        avg=round(sum(rets) / n, 2),
        avg_w=avg_w, avg_l=avg_l, pf=pf,
        total=total,
        # mae 是百分数（-25.84 表示 -25.84%），不再 ×100（旧逐日口径遗留）
        mdd=round(mdd, 2),
        days=round(sum(days) / n, 1),
        worst=round(min(rets), 2), best=round(max(rets), 2),
    )


# --------------------------------------------------------------------------- 回测
def backtest_v7(d: Frame, version: str, p: P7Params | None = None, sig: list | None = None):
    """跑指定版本。返回 (逐笔 list[dict], 统计 dict)。"""
    p = p or P7Params()
    assert version in VERSIONS
    n = d.n
    op, cl, p1030 = d.cols["open"], d.cols["close"], d.cols["p1030"]
    trades: list[dict] = []

    if version in ("V2-A", "V2-B"):
        sig = signals_v2(d, p) if sig is None else sig
        stop_loss = p.v2_stop if version == "V2-B" else None
        i = p.warmup
        while i < n - 1:
            if not sig[i]:
                i += 1
                continue
            e = i + 1
            ep_raw = float(op[e])
            target = _target(ep_raw, p)
            if ep_raw >= target:
                i += 1
                continue
            xi, xp_raw, reason = _fixed_exit(d, e, ep_raw, target, stop_loss)
            trades.append(_pack(d, i, e, xi, ep_raw, xp_raw, reason, p, version))
            i = xi + 1

    elif version in ("V4-1", "V4-2", "V4-3"):
        sig = signals_v4(d, p, version) if sig is None else sig
        i = p.warmup
        while i < n - 1:
            if not sig[i]:
                i += 1
                continue
            e = i + 1
            ep_raw = float(op[e])
            target = _target(ep_raw, p)
            if ep_raw >= target:
                i += 1
                continue
            xi, xp_raw, reason = _trail_exit(d, e, ep_raw, target, p)
            trades.append(_pack(d, i, e, xi, ep_raw, xp_raw, reason, p, version))
            i = xi + 1

    elif version == "MGR-1":
        sig = signals_margin(d, p) if sig is None else sig
        i = p.warmup
        while i < n - 1:
            if not sig[i]:
                i += 1
                continue
            e = i + 1
            ep_raw = float(op[e])
            target = _target(ep_raw, p)
            if ep_raw >= target:
                i += 1
                continue
            xi, xp_raw, reason = _fib_trail_exit(d, e, ep_raw, target, p)
            trades.append(_pack(d, i, e, xi, ep_raw, xp_raw, reason, p, version))
            i = xi + 1

    elif version == "SP-1":
        sig = signals_sanpo(d, p) if sig is None else sig
        lo = d.cols["low"]
        i = p.warmup
        while i < n - 1:
            if not sig[i]:
                i += 1
                continue
            e = i + 1
            ep_raw = float(op[e])
            target = _target(ep_raw, p)
            if ep_raw >= target:
                i += 1
                continue
            stop_px = float(lo[i]) * (1.0 - p.sp_stop)
            xi, xp_raw, reason = _sanpo_exit(d, e, ep_raw, target, stop_px, p)
            trades.append(_pack(d, i, e, xi, ep_raw, xp_raw, reason, p, version))
            i = xi + 1

    elif version == "V7-A":
        sig = signals_v7(d, p) if sig is None else sig
        for i in range(p.warmup, n - 1):
            if not sig[i]:
                continue
            e = i - 1
            xi = i + 1
            r1030 = d.cols["real1030"]
            is_real = bool(r1030[xi] == r1030[xi])
            reason = "时间卖点(真实10:30)" if is_real else "时间卖点(10:30VWAP代理)"
            trades.append(_pack(d, i, e, xi, float(cl[e]), float(p1030[xi]),
                                reason, p, version, {"T_date": _date_str(d.cols["date"][i])}))

    elif version == "V7-B":
        sig = signals_v7(d, p) if sig is None else sig
        skip_until = -1
        for i in range(p.warmup, n - 1):
            if not sig[i] or i <= skip_until:
                continue
            e = i - 1
            ep_raw = float(cl[e])
            target = _target(ep_raw, p)
            if ep_raw >= target:
                continue
            xi, xp_raw, reason = _trail_exit(d, e, ep_raw, target, p, start=i)
            trades.append(_pack(d, i, e, xi, ep_raw, xp_raw, reason, p, version,
                                {"T_date": _date_str(d.cols["date"][i])}))
            skip_until = xi

    return trades, summarize_v7(trades, d=d, p=p)
