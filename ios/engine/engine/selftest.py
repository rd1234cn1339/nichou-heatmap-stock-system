"""自检：python -m engine --selftest（不依赖网络时也能跑完基础项）。"""

from __future__ import annotations

import sys
import time
import traceback


def run_selftest() -> bool:
    ok = True
    t0 = time.time()
    try:
        import json  # noqa: F401
        import ssl  # noqa: F401
        import socket  # noqa: F401
        import threading  # noqa: F401
        import http.server  # noqa: F401
        import _thread  # noqa: F401
        import zlib  # noqa: F401
        import _json  # noqa: F401
        import _socket  # noqa: F401
        import _ssl  # noqa: F401
        import _struct  # noqa: F401
        import _hashlib  # noqa: F401
        import _codecs_cn  # noqa: F401
        import _decimal  # noqa: F401
        import math  # noqa: F401
        import _csv  # noqa: F401
        import zipfile  # noqa: F401
        import xml.etree.ElementTree  # noqa: F401
        import base64, hmac, hashlib, secrets, urllib.request, urllib.error  # noqa: F401
        print("[selftest] imports OK", flush=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return False
    try:
        from . import (ai, analytics as an, datasource as ds, margin as mg, market,
                       offline, settings as st, tencent, ths)
        from .store import STORE

        st_ = STORE.snapshot()
        print(f"[selftest] store items={len(st_['items'])} updated_at={st_.get('updated_at')}", flush=True)
        ok &= len(st_["items"]) == 66
        ok &= tencent.qq_symbol("588170", "ETF") == "sh588170"
        ok &= tencent.qq_symbol("159529", "ETF") == "sz159529"
        ok &= tencent.qq_symbol("880471", "板块指数") is None
        ok &= ths.ths_target("880471", "板块指数")[0] == "bk_881155"
        ok &= ths.ths_target("000688", "指数")[0] == "zs_1B0688"
        # 数据种子：日K zip 解压、离线资料、两融
        n_csv = an.ensure_daily_seed()
        print(f"[selftest] daily seed csv={n_csv}", flush=True)
        ok &= n_csv >= 55
        ind = an.indicator_for("588170")
        print(f"[selftest] indicator 588170 ok={ind.get('ok')} bars={ind.get('bars')} as_of={ind.get('as_of')} "
              f"signals={ind.get('signal_counts')} trades={ind.get('trade_counts')}", flush=True)
        ok &= bool(ind.get("ok")) and int(ind.get("bars") or 0) >= 80 and bool(ind.get("signals"))
        if ind.get("ok"):
            last = ind.get("last") or {}
            print(f"[selftest] last date={last.get('date')} close={last.get('close')} "
                  f"profit={last.get('profit_ratio_pct')}% ext={last.get('ext')}", flush=True)
            ok &= bool(last.get("date"))
        bt = an.backtest_for("588170")
        vers = bt.get("versions") or []
        print(f"[selftest] backtest versions={len(vers)} start={bt.get('start')} end={bt.get('end')} "
              f"bars={bt.get('bars')}", flush=True)
        ok &= bool(bt.get("ok")) and len(vers) == 7
        chip = an.chip_for("588170")
        print(f"[selftest] chip days={chip.get('days_n')} bins={chip.get('bins')} as_of={chip.get('as_of')} "
              f"src={chip.get('src')}", flush=True)
        ok &= bool(chip.get("ok")) and int(chip.get("days_n") or 0) > 0 and len(chip.get("grid") or []) == 120
        mp = mg.margin_payload()
        print(f"[selftest] margin ok={mp.get('ok')} latest={mp.get('latest_date')} {mp.get('latest')} "
              f"count={mp.get('count')} src={mp.get('src')}", flush=True)
        ok &= bool(mp.get("ok")) and int(mp.get("count") or 0) > 100
        om = offline.offline_manifest()
        print(f"[selftest] offline count={om.get('count')} dir={om.get('dir')}", flush=True)
        ok &= bool(om.get("ok"))
        dsv = ds.status("588170")
        print(f"[selftest] datasource ok={dsv.get('ok')} source={dsv.get('source')} "
              f"ths={dsv.get('status', {}).get('ths', {}).get('ok')}", flush=True)
        ok &= bool(dsv.get("ok"))
        # 设置：默认未配置大模型接口，但视图结构完整
        sv = market.settings_view()
        print(f"[selftest] settings ok={sv.get('ok')} llm_ready={sv.get('llm_status', {}).get('ready')} "
              f"realtime={sv.get('realtime', {}).get('effective')}", flush=True)
        ok &= bool(sv.get("ok")) and "config" in sv and "runtime" in sv
        # 视角（AI 离线资料）：离线种子可直接读出
        offline_ai = ai.ai_review_for("588170", force=False)
        print(f"[selftest] ai_review offline={offline_ai.get('offline')} ok={offline_ai.get('ok')} "
              f"len={len(offline_ai.get('content') or '')}", flush=True)
        ok &= bool(offline_ai.get("ok"))
        # HTML 页面
        print(f"[selftest] html={market.HTML_FILE.exists()} backtest_html={market.BACKTEST_FILE.exists()}", flush=True)
        ok &= market.HTML_FILE.exists() and market.BACKTEST_FILE.exists()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        ok = False
    # 网络项：失败不影响离线基础项（iOS 真机无网时也能启动）
    try:
        from . import market, tencent, ths

        r = market.heatmap_for(force=True)
        n_ok = sum(1 for x in r["items"] if x.get("price") is not None)
        print(f"[selftest] heatmap(net) {n_ok}/{len(r['items'])} priced; src_counts={r.get('src_counts')} "
              f"missing={len(r.get('missing') or [])} source={r.get('source')} note={r.get('source_note')}", flush=True)
        print(f"[selftest] indexes={[i.get('name') + ':' + str(i.get('pct')) for i in r['indexes']]}", flush=True)
        q = market.quote_for("588170", "ETF")
        print(f"[selftest] quote 588170 {q.get('name')} price={q.get('price')} pct={q.get('pct')} src={q.get('src')}", flush=True)
        k = market.kline_for("588170", "ETF")
        print(f"[selftest] kline 588170 bars={len(k.get('bars') or [])} src={k.get('src')} "
              f"last={[b[0] for b in (k.get('bars') or [])][-1:]}", flush=True)
        print(f"[selftest] net check: heatmap {n_ok} priced / quote {'ok' if q.get('price') else 'fail'} / "
              f"kline {len(k.get('bars') or [])} bars (informational, not gating)", flush=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        print("[selftest] net check skipped (no network)", flush=True)
    print(f"[selftest] {'PASS' if ok else 'FAIL'} in {time.time() - t0:.1f}s", flush=True)
    return ok
