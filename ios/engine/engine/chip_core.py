# -*- coding: utf-8 -*-
"""纯 Python（仅标准库）的行情「帧」与筹码分布引擎 —— Mac 版 chip_core.py 的等价移植。

设计目标
--------
Mac 版策略/筹码代码基于 numpy + pandas；iOS 内嵌 CPython 3.15 的扩展模块只有标准库，
没有 numpy / pandas。本模块用「列式 dict + 普通 list」的数据模型逐行复刻
chip_core.py 的 compute_chip 递推与派生列，保证信号 / 回测 / 筹码分布与 Mac 版
同一套口径（alpha、分箱、三角核、换手衰减、分位数、集中度、顶格峰等）。

数据模型
--------
Frame 对象：
  cols   : dict[str, list]        每列一个 Python list
  n      : int                    行数
  attrs  : dict                   附加信息（chip_grid / chip_dist / 指标属性）
  dates  : list[str]              'YYYY-MM-DD'（date 列统一成字符串）
访问：f["close"] → 列 list；f.col("close") 同义；f.row(i) → {列名: 值}。
"""
from __future__ import annotations

import math
from dataclasses import dataclass


# --------------------------------------------------------------------------- 数值小工具
NaN = float("nan")


def isnan(v) -> bool:
    try:
        return v != v
    except Exception:  # noqa: BLE001
        return True


def isfinite(v) -> bool:
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def f(v, default=NaN) -> float:
    """尽量转 float；失败返回 default（默认 NaN）。"""
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def fnum(v, default=0.0) -> float:
    """转 float，空值给 default（一定返回有限数）。"""
    x = f(v, default)
    if x != x:
        return default
    return x


def clip(x: float, lo: float, hi: float) -> float:
    if x != x:
        return lo
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


# --------------------------------------------------------------------------- 帧
class Frame:
    __slots__ = ("cols", "n", "attrs")

    def __init__(self, cols: dict | None = None, n: int | None = None, attrs: dict | None = None):
        self.cols: dict[str, list] = cols if cols is not None else {}
        if n is None:
            n = len(next(iter(self.cols.values()))) if self.cols else 0
        self.n = int(n)
        self.attrs: dict = attrs if attrs is not None else {}

    def __getitem__(self, k: str) -> list:
        return self.cols[k]

    def __setitem__(self, k: str, v) -> None:
        self.cols[k] = v

    def __contains__(self, k: str) -> bool:
        return k in self.cols

    def get(self, k: str, default=None):
        return self.cols.get(k, default)

    def keys(self):
        return self.cols.keys()

    def row(self, i: int) -> dict:
        return {k: v[i] for k, v in self.cols.items()}

    def copy(self) -> "Frame":
        return Frame({k: list(v) for k, v in self.cols.items()}, self.n,
                     {k: (v if isinstance(v, (int, float, str, bool)) else _shallow_copy(v))
                      for k, v in self.attrs.items()})

    def add_rows(self, rows: list[dict]) -> None:
        """把若干 dict 行追加进各列（缺列补 None）。"""
        if not rows:
            return
        keys = set(self.cols.keys())
        for r in rows:
            keys |= set(r.keys())
        for k in keys:
            col = self.cols.setdefault(k, [None] * self.n)
            col.extend(r.get(k) for r in rows)
        self.n += len(rows)


def _shallow_copy(v):
    if isinstance(v, list):
        return list(v)
    if isinstance(v, dict):
        return dict(v)
    return v


# --------------------------------------------------------------------------- 参数
@dataclass
class ChipParams:
    """筹码分布与特征参数（与 chip_core.ChipParams 同默认值）。"""

    bins: int = 120
    decay_alpha: float = 1.0
    recent_windows: tuple = (5, 10, 20)
    ma_windows: tuple = (5, 10, 20, 60)
    vol_ma: int = 5
    price_lo: float | None = None
    price_hi: float | None = None
    k_cap: float = 0.99


# --------------------------------------------------------------------------- 三角核 / 分位
def triangle_kernel(grid: list, low: float, avg: float, high: float) -> list:
    """当日成交按 [low, avg, high] 三角分布摊到价格网格，返回归一化权重 list。

    纯 Python 逐点重写 _triangle_kernel；NaN 比较一律为假（与 numpy 一致）。
    """
    if high <= low:
        k = [0.0] * len(grid)
        best_i = 0
        best_d = None
        for idx, g in enumerate(grid):
            d = abs(g - avg)
            if best_d is None or d < best_d:
                best_d = d
                best_i = idx
        k[best_i] = 1.0
        return k
    if avg < low:
        avg = low
    elif avg > high:
        avg = high
    den_l = avg - low
    if den_l < 1e-12:
        den_l = 1e-12
    den_r = high - avg
    if den_r < 1e-12:
        den_r = 1e-12
    k = [0.0] * len(grid)
    s = 0.0
    for idx, g in enumerate(grid):
        if g < low or g > high:
            continue
        if g <= avg:
            v = (g - low) / den_l
            if v < 0.0:
                v = 0.0
            elif v > 1.0:
                v = 1.0
        else:
            v = (high - g) / den_r
            if v < 0.0:
                v = 0.0
            elif v > 1.0:
                v = 1.0
        k[idx] = v
        s += v
    if not (s > 0.0):
        best_i = 0
        best_d = None
        for idx, g in enumerate(grid):
            d = abs(g - avg)
            if best_d is None or d < best_d:
                best_d = d
                best_i = idx
        k = [0.0] * len(grid)
        k[best_i] = 1.0
        s = 1.0
    inv = 1.0 / s
    return [v * inv for v in k]


def quantile_from_dist(grid: list, dist: list, q: float) -> float:
    """按筹码质量求分位数价格（累计归一 + 线性插值，同 np.interp）。"""
    c = []
    acc = 0.0
    for v in dist:
        acc += v
        c.append(acc)
    total = c[-1] if c else 0.0
    if not (total > 0.0):
        return NaN
    inv = 1.0 / total
    xp = [v * inv for v in c]
    return interp(q, xp, grid)


def interp(x: float, xp: list, fp: list) -> float:
    """numpy.interp 语义：xp 升序，x 超出范围取两端值。"""
    n = len(xp)
    if n == 0:
        return NaN
    if n == 1:
        return float(fp[0])
    if x < xp[0]:
        return float(fp[0])
    if x > xp[-1]:
        return float(fp[-1])
    # 二分找区间
    lo, hi = 0, n - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xp[mid] <= x:
            lo = mid
        else:
            hi = mid
    x0, x1 = xp[lo], xp[hi]
    y0, y1 = fp[lo], fp[hi]
    if x1 == x0:
        return float(y0)
    return float(y0 + (x - x0) * (y1 - y0) / (x1 - x0))


# --------------------------------------------------------------------------- 派生列
def rolling_mean(col: list, w: int) -> list:
    """rolling(w, min_periods=w).mean()：前 w-1 个为 NaN。"""
    n = len(col)
    out = [NaN] * n
    if w <= 0 or n < w:
        return out
    for i in range(w - 1, n):
        s = 0.0
        ok = True
        for j in range(i - w + 1, i + 1):
            v = f(col[j])
            if v != v:
                ok = False
                break
            s += v
        out[i] = s / w if ok else NaN
    return out


def pct_change(col: list) -> list:
    """close.pct_change()：第 0 个为 NaN，其余 v[i]/v[i-1]-1。"""
    n = len(col)
    out = [NaN] * n
    for i in range(1, n):
        a = f(col[i - 1])
        b = f(col[i])
        if a == a and b == b and a != 0:
            out[i] = b / a - 1.0
    return out


def ewm_mean(col: list, span: int) -> list:
    """ewm(span=span, adjust=False).mean()：首值=首元素，之后 y=(1-a)*y_prev+a*x。"""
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


def shift(col: list, k: int, fill=NaN) -> list:
    n = len(col)
    out = [fill] * n
    for i in range(k, n):
        out[i] = col[i - k]
    return out


# --------------------------------------------------------------------------- 主函数
def compute_chip(df: Frame, params: ChipParams | None = None,
                 dist_out: list | None = None) -> Frame:
    """逐日筹码特征。与 chip_core.compute_chip 同一口径、同一递推顺序。

    返回新 Frame（不改入参）；attrs["chip_grid"] = 价格网格 list。
    传入 dist_out(list) 时每日分布（归一化，长度=bins）追加进去。
    """
    if params is None:
        params = ChipParams()
    need = {"open", "high", "low", "close", "volume"}
    missing = need - set(df.cols.keys())
    if missing:
        raise ValueError(f"输入缺少必要列: {sorted(missing)}")
    if "turnover" not in df.cols:
        if "float_shares" in df.cols:
            fs = [f(x) for x in df.cols["float_shares"]]
            turnover = []
            for v, sh in zip(df.cols["volume"], fs):
                if sh == 0:
                    turnover.append(NaN)
                else:
                    turnover.append(f(v) / sh)
            df = df.copy()
            df.cols["turnover"] = turnover
        else:
            raise ValueError("需要 turnover(小数) 或 float_shares 列之一")

    d = df.copy()
    n = d.n
    low = [f(x) for x in d.cols["low"]]
    high = [f(x) for x in d.cols["high"]]
    close = [f(x) for x in d.cols["close"]]
    vol = [f(x) for x in d.cols["volume"]]
    if "amount" in d.cols:
        amt = [f(x) for x in d.cols["amount"]]
    else:
        amt = [close[i] * vol[i] for i in range(n)]
    to = [f(x) for x in d.cols["turnover"]]
    to = [0.0 if v != v else v for v in to]
    avg_px = [amt[i] / vol[i] if vol[i] > 0 else close[i] for i in range(n)]

    # 价格网格
    lo = params.price_lo if params.price_lo is not None else _nanmin(low)
    hi = params.price_hi if params.price_hi is not None else _nanmax(high)
    if not _finite(lo) or not _finite(hi) or hi <= lo:
        hi = lo + (abs(lo) * 0.01 if lo else 1.0)
    bins = int(params.bins)
    grid = _linspace(lo, hi, bins)

    out = {k: [NaN] * n for k in (
        "profit_ratio", "trapped_ratio", "avg_cost", "p05", "p50", "p95",
        "conc90_a", "conc90_b", "peak_price", "peak_share", "peak_band_share")}
    for w in params.recent_windows:
        out[f"cost_share_{w}"] = [NaN] * n

    alpha = float(params.decay_alpha)
    k_cap = float(params.k_cap)
    dist = [0.0] * bins
    max_age = max(params.recent_windows) if params.recent_windows else 1
    age_mass = [0.0] * max_age

    for i in range(n):
        k = float(clip(to[i] * alpha, 0.0, k_cap))
        if k > 0:
            one_minus_k = 1.0 - k
            dist = [v * one_minus_k for v in dist]
            age_mass = [v * one_minus_k for v in age_mass]
            kern = triangle_kernel(grid, low[i], avg_px[i], high[i])
            dist = [dist[j] + k * kern[j] for j in range(bins)]
        # 年龄顺延：所有桶老一岁，最新一日（age 0）记入 k
        age_mass = [age_mass[-1]] + age_mass[:-1] if max_age > 1 else [age_mass[0]]
        age_mass[0] = k
        tot = sum(dist)
        if not (tot > 0):
            if dist_out is not None:
                dist_out.append([0.0] * bins)
            continue
        # 累计分布与获利盘
        cdf = []
        acc = 0.0
        for v in dist:
            acc += v
            cdf.append(acc)
        inv = 1.0 / tot
        cdf_n = [v * inv for v in cdf]
        cl = close[i]
        if cl > grid[0]:
            # searchsorted(grid, cl, side="right") - 1
            pos = _searchsorted_right(grid, cl) - 1
            if pos < 0:
                pos = 0
            pr = float(cdf_n[pos])
        else:
            pr = 0.0
        pr = 0.0 if pr < 0.0 else (1.0 if pr > 1.0 else pr)
        out["profit_ratio"][i] = pr
        out["trapped_ratio"][i] = 1.0 - pr
        out["avg_cost"][i] = sum(grid[j] * dist[j] for j in range(bins)) / tot
        p05 = quantile_from_dist(grid, dist, 0.05)
        p50 = quantile_from_dist(grid, dist, 0.50)
        p95 = quantile_from_dist(grid, dist, 0.95)
        out["p05"][i] = p05
        out["p50"][i] = p50
        out["p95"][i] = p95
        pa, pb = p05, p95
        if (pb + pa) > 0:
            conc = (pb - pa) / (pb + pa) * 100.0
        else:
            conc = NaN
        out["conc90_a"][i] = conc
        out["conc90_b"][i] = 2.0 * conc
        # 顶格峰
        pk = 0
        pkv = dist[0]
        for j in range(1, bins):
            if dist[j] > pkv:
                pkv = dist[j]
                pk = j
        out["peak_price"][i] = float(grid[pk])
        out["peak_share"][i] = float(dist[pk] / tot)
        lo_i, hi_i = max(0, pk - 2), min(bins, pk + 3)
        out["peak_band_share"][i] = float(sum(dist[lo_i:hi_i]) / tot)
        for w in params.recent_windows:
            out[f"cost_share_{w}"][i] = float(sum(age_mass[:w]))
        if dist_out is not None:
            dist_out.append([v * inv for v in dist])

    for kname, v in out.items():
        d.cols[kname] = v
    d.attrs["chip_grid"] = grid

    # 派生列（只用 <= t 数据）
    for w in params.ma_windows:
        d.cols[f"ma{w}"] = rolling_mean(d.cols["close"], w)
    d.cols["vma5"] = rolling_mean(d.cols["volume"], params.vol_ma)
    d.cols["vma20"] = rolling_mean(d.cols["volume"], 20)
    vma5 = d.cols["vma5"]
    vma20 = d.cols["vma20"]
    vol_col = d.cols["volume"]
    d.cols["vol_ratio_5"] = [vol_col[i] / vma5[i] if vma5[i] else NaN for i in range(n)]
    d.cols["vol_ratio_20"] = [vol_col[i] / vma20[i] if vma20[i] else NaN for i in range(n)]
    d.cols["turnover_ma5"] = rolling_mean(d.cols["turnover"], 5)
    d.cols["peak_price_chg_10"] = _ratio_shift(d.cols["peak_price"], 10)
    d.cols["peak_band_chg_10"] = _ratio_shift(d.cols["peak_band_share"], 10)
    d.cols["conc90_chg_5"] = _diff_shift(d.cols["conc90_a"], 5)
    ma20 = d.cols.get("ma20")
    d.cols["ma20_slope_10"] = _ratio_shift(ma20, 10) if ma20 else [NaN] * n
    d.cols["close_ret_1"] = pct_change(d.cols["close"])
    d.cols["close_ret_10"] = _ratio_shift(d.cols["close"], 10)
    d.cols["p95_over_close"] = _div_shift(d.cols["p95"], d.cols["close"])
    d.cols["close_over_p05"] = _div_shift(d.cols["close"], d.cols["p05"])
    return d


def _ratio_shift(col: list, k: int) -> list:
    """col[i] / col[i-k] - 1。"""
    n = len(col)
    out = [NaN] * n
    for i in range(k, n):
        a = col[i - k]
        b = col[i]
        if a == a and b == b and a != 0:
            out[i] = b / a - 1.0
    return out


def _diff_shift(col: list, k: int) -> list:
    n = len(col)
    out = [NaN] * n
    for i in range(k, n):
        a = col[i - k]
        b = col[i]
        if a == a and b == b:
            out[i] = b - a
    return out


def _div_shift(a_col: list, b_col: list) -> list:
    """a / b - 1。"""
    n = len(a_col)
    out = [NaN] * n
    for i in range(n):
        a = a_col[i]
        b = b_col[i]
        if a == a and b == b and b != 0:
            out[i] = a / b - 1.0
    return out


def _linspace(lo: float, hi: float, num: int) -> list:
    if num <= 0:
        return []
    if num == 1:
        return [float(lo)]
    step = (hi - lo) / (num - 1)
    return [lo + step * i for i in range(num - 1)] + [hi]


def _searchsorted_right(arr: list, x: float) -> int:
    lo, hi = 0, len(arr)
    while lo < hi:
        mid = (lo + hi) // 2
        if arr[mid] <= x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _nanmin(arr: list) -> float:
    best = NaN
    for v in arr:
        if v == v and (best != best or v < best):
            best = v
    return best


def _nanmax(arr: list) -> float:
    best = NaN
    for v in arr:
        if v == v and (best != best or v > best):
            best = v
    return best


def _finite(v) -> bool:
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False
