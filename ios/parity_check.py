#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对拍脚本：iOS 引擎纯 Python 版 vs Mac 版 (numpy/pandas) —— 同一份 daily CSV、同一参数。

逐项对比：
  - prepare_v7 后的列（profit_ratio / ma5 / vr / chg / yang / dif / ice_amt_max_1y / ext / segs...）
  - 7 个策略信号序列
  - backtest_v7 逐笔 + 统计
  - 筹码分布 chip_dist（float32 量化后的展示口径）
"""
import sys
import json
import math
from pathlib import Path

# 路径按环境变量或仓库相对位置解析，避免硬编码本机绝对路径
ROOT = Path(__file__).resolve().parent.parent
IOS_ENGINE = Path(__import__("os").environ.get("NICHOU_IOS_ENGINE", str(Path(__file__).resolve().parent / "engine")))
CAL = Path(__import__("os").environ.get("NICHOU_CAL", str(ROOT / "倪仁勇筹码峰跟庄体系资料库/09_交易系统/calibration")))
CODE = Path(__import__("os").environ.get("NICHOU_HOST_CODE", str(CAL.parent / "code")))
sys.path.insert(0, str(IOS_ENGINE))
sys.path.insert(0, str(CAL))
sys.path.insert(0, str(CODE))

import pandas as pd
import numpy as np
import chip_core as cc
import system_versions7_pool as sv

from engine import chip_core as cn
from engine import system_versions7_pool as sn
from engine.chip_core import Frame

CODES = sys.argv[1:] or ["588170", "002579", "512880", "512660", "159941", "588000", "512480", "159502"]
MARGIN = json.loads((CAL / "margin_guarantee.json").read_text()) if (CAL / "margin_guarantee.json").exists() else {}


def frame_from_pdf(raw: pd.DataFrame) -> Frame:
    cols = {}
    for k in raw.columns:
        s = raw[k]
        if k in ("date",):
            cols[k] = [str(x)[:10] for x in s.tolist()]
        else:
            cols[k] = [float(x) for x in s.tolist()]
    return Frame(cols)


def close(a, b, tol=1e-9):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and (math.isnan(a) or math.isnan(b)):
        return (a != a) and (b != b)
    try:
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(a)), abs(float(b)))
    except Exception:
        return a == b


def show(o):
    print("OK", json.dumps(o, ensure_ascii=False))


def main():
    for code in CODES:
        f = CAL / "ths_watchlist" / f"daily_{code}.csv"
        if not f.exists():
            print("skip", code)
            continue
        raw = pd.read_csv(f)
        need = ["date", "open", "high", "low", "close", "volume", "amount", "turnover"]
        raw = raw.dropna(subset=need).reset_index(drop=True)
        if len(raw) < 80:
            print("skip(short)", code, len(raw))
            continue
        p = sv.P7Params(alpha=1.43, fixed_target=0.842 if code == "588170" else None)
        md = sv.prepare_v7(raw, p)
        sv.attach_guarantee(md, MARGIN.get("data") or {})
        sv.attach_nominal(md, code, p)
        mg = MARGIN.get("data") or {}
        fr = frame_from_pdf(raw)
        np_ = sn.P7Params(alpha=1.43, fixed_target=0.842 if code == "588170" else None)
        nd = sn.prepare_v7(fr, np_)
        sn.attach_guarantee(nd, mg)
        sn.attach_nominal(nd, code, np_)

        # 1) 列对比
        cols = ["profit_ratio", "avg_cost", "p05", "p50", "p95", "peak_price", "peak_share",
                "peak_band_share", "conc90_a", "ma5", "ma20", "ma60", "vma5", "vr", "chg", "dif",
                "ice_amt_max_1y", "ice_amt_ratio", "vwap", "p1030", "nom_close", "nom_open",
                "chg_nom", "guarantee_ratio", "slip"]
        bad = []
        for k in cols:
            if k not in md.columns or k not in nd.cols:
                continue
            a = md[k].tolist()
            b = nd.cols[k]
            for i in range(len(a)):
                if not close(a[i], b[i], 1e-7):
                    bad.append((k, i, a[i], b[i]))
                    if len(bad) > 6:
                        break
        # 布尔列
        for k in ["yang", "profit_cold", "ice_vol_ok", "ext"]:
            a = md[k].tolist()
            b = nd.cols[k]
            for i in range(len(a)):
                if bool(a[i]) != bool(b[i]):
                    bad.append((k, i, a[i], b[i]))
                    break
        attrs_ok = (md.attrs["segs"] == nd.attrs["segs"]
                    and all(close(x, y, 1e-7) for x, y in zip(md.attrs["seg_low"], nd.attrs["seg_low"]))
                    and all(close(x, y, 1e-7) for x, y in zip(md.attrs["seg_dif"], nd.attrs["seg_dif"])))
        print(f"[{code}] n={len(md)} cols_bad={bad[:8]} attrs_ok={attrs_ok}")

        # 2) 信号 + 回测对比
        base = {
            "V2-A": (sv.signals_v2(md, p), sn.signals_v2(nd, np_)),
            "V2-B": (sv.signals_v2(md, p), sn.signals_v2(nd, np_)),
            "V4-1": (sv.signals_v4(md, p, "V4-1"), sn.signals_v4(nd, np_, "V4-1")),
            "V4-2": (sv.signals_v4(md, p, "V4-2"), sn.signals_v4(nd, np_, "V4-2")),
            "V4-3": (sv.signals_v4(md, p, "V4-3"), sn.signals_v4(nd, np_, "V4-3")),
            "MGR-1": (sv.signals_margin(md, p), sn.signals_margin(nd, np_)),
            "SP-1": (sv.signals_sanpo(md, p), sn.signals_sanpo(nd, np_)),
        }
        for ver, (sa, sb) in base.items():
            nsa = int(np.asarray(sa).sum())
            nsb = int(sum(sb))
            diff = sum(1 for x, y in zip(list(sa), sb) if bool(x) != bool(y))
            ta, sta = sv.backtest_v7(md, ver, p, sig=sa)
            tb, stb = sn.backtest_v7(nd, ver, np_, sig=sb)
            recs = json.loads(ta.to_json(orient="records", force_ascii=False)) if len(ta) else []
            tb_keys = ["sig_date", "entry_date", "entry_px", "exit_date", "exit_px", "ret", "days", "reason"]
            trade_diff = []
            if len(recs) != len(tb):
                trade_diff.append(("count", len(recs), len(tb)))
            for k2 in range(min(len(recs), len(tb))):
                for key in tb_keys:
                    va = recs[k2].get(key)
                    vb = tb[k2].get(key)
                    if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                        if not close(va, vb, 1e-6):
                            trade_diff.append((k2, key, va, vb))
                    elif str(va) != str(vb):
                        trade_diff.append((k2, key, va, vb))
            sum_diff = {k3: (sta.get(k3), stb.get(k3)) for k3 in ("n", "winrate", "avg", "total", "mdd", "days", "worst", "best", "pf")
                        if not (close(sta.get(k3), stb.get(k3), 1e-6) if not isinstance(sta.get(k3), str) else sta.get(k3) == stb.get(k3))}
            print(f"[{code}] {ver}: sig {nsa}/{nsb} diff={diff} trades {len(recs)}/{len(tb)} trade_diff={trade_diff[:4]} sum_diff={sum_diff}")

        # 3) 筹码分布（float32 量化后的展示口径）
        da = md.attrs["chip_dist"]
        db = nd.attrs["chip_dist"]
        # db 是 list of lists；da 是 np float32 2D
        maxerr = 0.0
        for i in range(len(da)):
            ra = da[i]
            rb = db[i]
            for j in range(len(ra)):
                e = abs(float(ra[j]) - float(rb[j]))
                if e > maxerr:
                    maxerr = e
        grid_err = max(abs(float(x) - float(y)) for x, y in zip(md.attrs["chip_grid"], nd.attrs["chip_grid"]))
        print(f"[{code}] chip_dist maxerr={maxerr:.3e} grid_err={grid_err:.3e}")

        # 4) pending 对比
        pa = {v: bool(sv.signals_pending(md, p, v)) for v in ["V2-A", "V2-B", "V4-1", "V4-2", "V4-3", "MGR-1", "SP-1"]}
        pb = {v: bool(sn.signals_pending(nd, np_, v)) for v in ["V2-A", "V2-B", "V4-1", "V4-2", "V4-3", "MGR-1", "SP-1"]}
        if pa != pb:
            print(f"[{code}] pending diff {pa} vs {pb}")


if __name__ == "__main__":
    main()
