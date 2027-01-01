"""大模型解读接口 —— 移植自 Mac 版 watchlist_server.py（ai_review_for / realtime_ai_for）。

唯一模型通道 = 用户在设置里配置的自定义大模型接口（settings.call_llm），不回退内置通道。
默认离线优先：先读数据目录/offline/ai_<code>.json 落盘的结论；只有 force=True 或离线缺失才调用大模型。
"""
from __future__ import annotations

import threading
import time

from . import analytics as an
from . import datasource as ds
from . import settings as st
from . import system_versions7_pool as sv
from .constants import IND_VERSIONS, version_label, version_legend
from .offline import _offline_ai_src, _offline_ai_stale, offline_read, offline_write
from .store import STORE

_AI_CACHE: dict[str, tuple[float, dict]] = {}
_AI_LOCK = threading.Lock()
AI_SYSTEM_PROMPT = (
    "你是 DeepSeek 量化回测评估官，熟悉A股ETF/股票的筹码分布、量价关系与回测评估。"
    "只能依据用户提供的七版策略回测数据、成交明细和指标数字做分析，"
    "不夸大收益、不编造数字、不构成投资建议。输出简体中文 Markdown，简洁、直接、有数据支撑。"
)


def _watchlist_name(code: str) -> str:
    with STORE.lock:
        for x in STORE.items:
            if x.get("代码") == code:
                return str(x.get("名称", ""))
    return ""


def _fmt_pct(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):+.2f}%"
    except (TypeError, ValueError):
        return "—"


def _pf_txt(s: dict) -> str:
    """盈亏比文案：None 时区分「全赢无亏损（∞）」与「无成交/全亏（—）」，避免误解为数据缺失。"""
    pf = s.get("pf")
    if pf is not None:
        return str(pf)
    if s.get("n") and s.get("win") == s.get("n"):
        return "∞（全赢无亏损）"
    return "—"


def _call_llm(messages: list[dict], max_tokens: int = 4000,
              timeout: float = 150.0) -> tuple[dict, str]:
    """全项目唯一模型入口：设置里配置的自定义大模型接口，不回退任务模型 / 内置通道。"""
    lc = st.llm_cfg()
    user_ok, why = st.llm_ready(lc)
    if not lc.get("enabled", True):
        raise RuntimeError("自定义大模型接口未启用；本项目不回退内置通道")
    if not user_ok:
        raise RuntimeError(why + "；本项目不回退内置通道")
    mt = int(lc.get("max_tokens") or 0) or max_tokens
    tmo = float(lc.get("timeout") or 0) or timeout
    return st.call_llm(messages, max_tokens=mt, timeout=tmo, cfg=lc)


def _call_llm_realtime(messages: list[dict], max_tokens: int = 2200,
                       timeout: float = 150.0) -> tuple[dict, str]:
    """实时计算通道：全项目唯一自定义大模型接口，与回测解读共用同一模型与 Key。"""
    rc = st.realtime_cfg()
    cfg = rc["cfg"]
    if not rc["custom_ready"]:
        raise RuntimeError("实时计算只用自定义大模型接口，但设置里接口地址 / 模型名称 / API Key 尚未填全")
    # 用户把 max_tokens 设为 0 = 显式沿用接口默认；不能再回落到 2200，
    # 否则推理模型的 reasoning_content 会占满上限、返回空内容。
    mt = int(cfg.get("max_tokens") or 0)
    tmo = float(cfg.get("timeout") or 0) or timeout
    return st.call_llm(messages, max_tokens=mt, timeout=tmo, cfg=cfg)


def ai_review_for(code: str, force: bool = False) -> dict:
    """把 7 版回测统计 + 最新筹码/冰点状态交给大模型生成策略解读。"""
    code = an.clean_code(code)
    if not force:
        disk = offline_read(f"ai_{code}") or {}
        hit = disk.get("ai_review")
        if hit and hit.get("ok"):
            obj = dict(hit)
            obj["offline"] = True
            obj["cached"] = True
            obj["stale"] = _offline_ai_stale(code, hit)
            return obj
    with _AI_LOCK:
        hit = _AI_CACHE.get(code)
        if hit and hit[0] > time.time():
            obj = dict(hit[1])
            obj["cached"] = True
            return obj
    bt = an.backtest_for(code, with_trades=True)
    d, sigs, p = an._prepared(code)
    name = _watchlist_name(code)
    rows = []
    trade_lines = []
    for item in bt["versions"]:
        s = item["summary"]
        wr = "—" if s.get("winrate") is None else f"{s['winrate']}%"
        ddays = "—" if s.get("days") is None else f"{s['days']}天"
        future = "，含未来函数⚠" if item["future"] else ""
        hold = "持仓中" if item.get("holding") else "空仓"
        rows.append(
            f"- {version_label(item['version'])}（{item['desc']}{future}）："
            f"成交{s['n']}笔，胜率{wr}，平均收益{_fmt_pct(s['avg'])}，"
            f"复利累计{_fmt_pct(s['total'])}，最大回撤{_fmt_pct(s['mdd'])}，盈亏比{_pf_txt(s)}，"
            f"平均持仓{ddays}，最差{_fmt_pct(s['worst'])}，最好{_fmt_pct(s['best'])}，当前{hold}"
        )
        trs = (item.get("trades") or [])[-4:]
        nm = version_label(item["version"])
        if trs:
            trade_lines.append(
                f"  {nm}：" + "；".join(
                    f"{t.get('entry_date')}买@{t.get('entry_px')}→"
                    f"{t.get('exit_date')}卖@{t.get('exit_px')}（{_fmt_pct(t.get('ret'))}，{t.get('reason')}）"
                    for t in trs))
        else:
            trade_lines.append(f"  {nm}：无成交")
    last = bt["last"]
    nl = "\n"
    target_mode = ("固定 0.842（588170 原版）" if p.fixed_target is not None
                   else f"相对入场价 +{sv.GAIN_FROM_0842 * 100:.2f}%")
    user = (
        f"标的：{code} {name}\n"
        f"数据区间：{bt['start']} ~ {bt['end']}，共 {bt['bars']} 个交易日（本地前复权日K + 换手率）\n"
        f"策略口径（筹码峰+冰点+交易量）：\n"
        f"- 筹码峰：换手衰减 α={p.alpha}，120 价格分箱；"
        f"冰点 = 当日筹码获利盘 ≤ {p.ext_profit * 100:.0f}% **且** 当日成交金额 < "
        f"T 日之前 {p.ice_lookback_years} 年（不含 T 日）最高成交金额的 1/{p.ice_vol_div:g}（严格小于）\n"
        f"- 量能确认：T 日阳线且收盘 > MA5，量比 ≥ {p.vr_min}，涨幅 ≥ {p.chg_min}%，"
        f"距最近冰点低点反弹 ≤ {p.reb_cap * 100:.0f}%\n"
        f"- 冰点伏击·无止损 / 冰点伏击·带止损：纯冰点买入，T 日收盘确认、T+1 开盘买；"
        f"无止损版仅目标止盈，带止损版加 -{p.v2_stop * 100:.0f}% 止损\n"
        f"- 冰点转强：冰点后放量阳线收复 MA5 确认；冰点右足：冰点转强 + 右脚下沉不破前低（筹码峰右侧确认）；"
        f"冰点背离：冰点右足 + 相邻冰点段 DIF 底背离\n"
        f"- 两融担保低吸（网络数据：中证数据有限责任公司官网「融资融券市场每日数据统计」的平均维持担保比例，东方财富交叉核验；不属筹码峰/冰点体系）："
        f"T 日两融平均担保比例 < {p.guarantee_thr:g}% 入场（T 日收盘出信号、T+1 开盘买）；"
        f"出场：收盘跌破 1−{p.fib_stop_r:g} 黄金分割回撤位（S=L+(1−{p.fib_stop_r:g})×(P−L)，L=持仓期最低、P=持仓期最高）"
        f"两日确认 → 次日开盘卖；并含目标止盈（{target_mode}）\n"
        f"- 二次启动·三破七入（公开战法「三破七入」的指标化）：T 日往前最近一次真实涨停"
        f"（名义涨幅≥{p.sp_zt_thr:g}%、20cm 标的≥{p.sp_zt_thr_20:g}%、非一字板）的开盘价=启动位；"
        f"涨停后 {p.sp_break_days} 个交易日内收盘首次跌破启动位（三破），"
        f"跌破日起 {p.sp_entry_days} 个交易日内某日 T 收盘重回启动位上方（七入）且为放量阳线"
        f"（成交量≥前 5 日均量×{p.sp_vol_mult:g}、收盘>开盘且>昨收、未涨停、收盘≤涨停收盘×{p.sp_ztc_cap:g}）；"
        f"T 日收盘确认、T+1 开盘买；出场：目标止盈（{target_mode}）或 信号日最低价×(1−{p.sp_stop * 100:g}%) 止损"
        f"（跳空按开盘价）或 最长持有 {p.sp_hold} 个交易日到期收盘卖\n"
        f"- 七个指标名（结论中一律用指标名，不再使用 V2-A/V2-B/V4-1/V4-2/V4-3/MGR-1/SP-1 代号）：{version_legend()}\n"
        f"- 止盈：{target_mode}；回撤止损：0.382 两日确认（两融担保低吸用 1−{p.fib_stop_r:g} 回撤位）；成本：{bt['cost']}\n\n"
        f"七个指标回测统计：\n{nl.join(rows)}\n\n"
        f"最近成交明细（每个指标最多4笔）：\n{nl.join(trade_lines)}\n\n"
        f"最新交易日（{last['date']}）：收盘 {last['close']}，获利盘 {last['profit_ratio_pct']}%"
        f"（获利盘≤{p.ext_profit * 100:.0f}%={'是' if last['profit_cold'] else '否'}），"
        f"当日成交金额 {last['amount']}，近一年最高额 1/{p.ice_vol_div:g} = {last['ice_amt_cap']}"
        f"（量能达标={'是' if last['ice_vol_ok'] else '否'}），"
        f"冰点={'是' if last['ext'] else '否'}，量比 {last['vr']}，当日涨跌 {last['chg_pct']}%\n\n"
        "你现在是 DeepSeek 回测评估官，请基于以上数据输出 Markdown 综合回测结论（650 字以内），包含：\n"
        "1. **一句话结论与指标排序**：把七个指标按「收益风险比 + 样本可靠度」从优到差排成一行"
        "（直接用指标名，如 冰点转强 > 冰点右足 > …），并点出最关键事实。\n"
        "2. **七指标逐个评级**：必须输出 7 行，每行格式 `- **指标名**：★★★☆☆ 一句话评价`"
        "（如 `- 冰点伏击·无止损：★★★☆☆ …`；★1~5 星；成交笔数过少必须扣分）。\n"
        "3. **推荐参考指标**：在七个指标中选一个当前最值得跟踪的并说明理由。\n"
        "4. **当前买卖状态**：结合最新获利盘/冰点、最近一笔成交与各指标当前持仓状态，"
        "说明当前属于持仓/空仓/观望中的哪一种，以及下一根 K 线触发冰点转强确认需满足的具体条件"
        "（阳线收复 MA5、量比≥1.2、涨幅≥1%、距冰点低点≤25%）与关键价位。\n"
        "5. **风险提示**：2 条，提醒样本内回测、零成本、小样本与参数过拟合风险。\n"
        "只使用上面给出的数字，不要编造；不要给出确定性的买卖指令；全文只用指标名，不出现 V2-A/V4-1 这类代号，也不要用「版本」来指代七个指标（用「指标」或直接写指标名）；只讨论已成交的交易（买点/卖点/持仓），不要输出信号次数或「信号日」这类字样。"
    )
    t0 = time.time()
    model, content = _call_llm([
        {"role": "system", "content": AI_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ])
    obj = {
        "ok": True,
        "code": code,
        "model": str(model.get("id", "")),
        "model_name": str(model.get("name", "") or model.get("id", "")),
        "elapsed": round(time.time() - t0, 2),
        "content": content,
        "cached": False,
        "offline": False,
        "stale": False,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sig_src": _offline_ai_src(code, {"last": last}),
    }
    disk = offline_read(f"ai_{code}") or {}
    disk["ai_review"] = obj
    offline_write(f"ai_{code}", disk)
    with _AI_LOCK:
        _AI_CACHE[code] = (time.time() + 300, obj)
    return obj


def _rt_ai_sig(code: str, r: dict, bt: dict) -> str:
    """大模型结论的输入事实签名（sha1 前 16 位）。

    只取影响「买卖交易结论 / 回测结论」的离散事实：交易日、K 线根数、当前模型名、
    冰点三态（冰点 / 获利盘冷 / 成交额达标）、各指标成交笔数 / 是否持仓 / 最近一笔的日期价格原因。
    不取盘中实时价本身——价格每跳都变，若纳入签名会导致每次点「实时计算」都重复调用大模型。"""
    import hashlib

    positions = r.get("positions") or {}
    last = r.get("last") or {}
    cfg = st.realtime_cfg()
    parts = [
        code,
        str(r.get("as_of") or ""),
        str(r.get("bars") or ""),
        str(cfg.get("effective") or cfg.get("model") or ""),
        ",".join(f"{k}={int(bool(last.get(k)))}" for k in ("ext", "profit_cold", "ice_vol_ok")),
    ]
    for it in (bt.get("versions") or []):
        v = str(it.get("version") or "")
        trs = it.get("trades") or []
        tail = trs[-1] if trs else {}
        parts.append(
            f"{v}:{(it.get('summary') or {}).get('n')}:{int(bool(positions.get(v)))}:"
            f"{tail.get('entry_date', '')}:{tail.get('exit_date', '')}:"
            f"{tail.get('entry_px', '')}:{tail.get('exit_px', '')}:{tail.get('reason', '')}"
        )
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _ai_has_text(hit: object) -> bool:
    """离线里的大模型结论是否为一次成功结果（有正文且当时无错误）。"""
    return bool(
        isinstance(hit, dict)
        and hit.get("ok")
        and (hit.get("content") or hit.get("bt_content"))
        and not hit.get("ai_error")
    )


def _ai_reusable(hit: object, ai_sig: str) -> bool:
    """离线大模型结论能否沿用：本身是成功结论，且落盘时记录的输入事实签名与本轮重算完全一致。"""
    return bool(_ai_has_text(hit) and ai_sig and isinstance(hit, dict) and hit.get("ai_sig") == ai_sig)


def realtime_ai_for(code: str, force: bool = False) -> dict:
    """实时计算：**总是**先用当前最新报价重算七个指标交易 / 逐笔 / 实时回测，再给出大模型结论。

    行为约定（修复「实时计算不一定有效」）：
    - 无论 force 与否，realtime / backtest 都是本轮按最新行情现算的（确定性、秒级、必生效），
      不再出现「离线文件还在、盘中价格变了却原样回传旧结果」。
    - force=True（用大模型重新计算）：无条件调用大模型生成新结论并覆盖离线文件。
    - force=False（实时计算）：离线大模型结论的输入事实签名 `ai_sig` 与本轮重算完全一致时
      沿用该结论（ai_reused=True，不重复调用大模型）；签名不一致（跨日 / 换模型 / 成交变化 / 冰点状态变化）
      或离线缺失 / 旧版无签名时，自动调用大模型更新并落盘。
    - 大模型调用失败时不覆盖离线文件；若离线里有上次成功结论则沿用（ai_reused=True 且 ai_error 非空）。
    """
    code = an.clean_code(code)
    t0 = time.time()
    r, d, sigs, p, quote, added = an._realtime_compute(code)
    bt = an._realtime_backtest_payload(code, d, sigs, p)
    compute_s = round(time.time() - t0, 2)
    ai_sig = _rt_ai_sig(code, r, bt)
    disk = offline_read(f"ai_{code}") or {}
    hit = disk.get("realtime_ai") or {}
    now_txt = time.strftime("%Y-%m-%d %H:%M:%S")

    def _reuse_obj(hit_obj: dict, ai_err: str | None = None) -> dict:
        """本轮最新行情重算结果 + 离线大模型结论（不调用大模型）。"""
        return {
            "ok": True,
            "code": code,
            "model": str(hit_obj.get("model") or ""),
            "model_name": str(hit_obj.get("model_name") or hit_obj.get("model") or ""),
            "model_source": str(hit_obj.get("model_source") or ""),
            "realtime_mode": st.realtime_cfg().get("mode", "custom"),
            "elapsed": compute_s,
            "llm_elapsed": 0.0,
            "content": hit_obj.get("content") or "",
            "bt_content": hit_obj.get("bt_content") or "",
            "ai_error": ai_err,
            "realtime": r,
            "backtest": bt,
            "offline": False,
            "recomputed": True,
            "ai_reused": True,
            "ai_saved_at": str(hit_obj.get("saved_at") or ""),
            "stale": False,
            "saved_at": now_txt,
            "ai_sig": str(hit_obj.get("ai_sig") or ""),
            "sig_src": _offline_ai_src(code, {"realtime": r, "model_name": str(hit_obj.get("model_name") or "")}),
        }

    if not force and _ai_reusable(hit, ai_sig):
        return _reuse_obj(hit)
    last = r.get("last") or {}
    positions = r.get("positions") or {}
    last_date = r.get("as_of")
    name = _watchlist_name(code)
    # 七个指标实时交易与持仓（成交笔数取 summary.n，trades 只下发最近 30 笔）
    n_by_ver = {it.get("version"): (it.get("summary") or {}).get("n")
                for it in (bt.get("versions") or [])}
    today_txt = []
    for v in IND_VERSIONS:
        today_txt.append(f"{version_label(v)}: 成交{n_by_ver.get(v)}笔，当前持仓={'是' if positions.get(v) else '否'}")
    # 最近成交（每个指标最后 2 笔）
    trade_lines = []
    for v in IND_VERSIONS:
        trs = (r.get("trades") or {}).get(v) or []
        tail = trs[-2:]
        if tail:
            trade_lines.append(f"  {version_label(v)}: " + "；".join(
                f"{t.get('entry')}买@{t.get('entry_px')}→{t.get('exit')}卖@{t.get('exit_px')}（{_fmt_pct(t.get('ret'))}，{t.get('reason')}）"
                for t in tail))
        else:
            trade_lines.append(f"  {version_label(v)}: 无成交")
    # 七个指标实时回测统计（用于回测结论）
    bt_rows = []
    for item in bt["versions"]:
        s = item["summary"]
        wr = "—" if s.get("winrate") is None else f"{s['winrate']}%"
        ddays = "—" if s.get("days") is None else f"{s['days']}天"
        hold = "持仓中" if item.get("holding") else "空仓"
        bt_rows.append(
            f"- {version_label(item['version'])}（{item['desc']}）：成交{s['n']}笔，胜率{wr}，"
            f"平均收益{_fmt_pct(s['avg'])}，复利累计{_fmt_pct(s['total'])}，最大回撤{_fmt_pct(s['mdd'])}，"
            f"盈亏比{_pf_txt(s)}，平均持仓{ddays}，最差{_fmt_pct(s['worst'])}，最好{_fmt_pct(s['best'])}，当前{hold}")
    # 止盈口径（与 ai_review_for 同口径）：588170 固定 0.842，其余相对入场价 +GAIN_FROM_0842
    target_mode = ("固定 0.842（588170 原版）" if p.fixed_target is not None
                   else f"相对入场价 +{sv.GAIN_FROM_0842 * 100:.2f}%")
    src_label = r.get("source_label") or quote.get("src_label") or ds.SOURCE_LABELS.get(ds.current(), ds.current())
    user = (
        f"标的：{code} {name}\n"
        f"实时交易日：{last_date}（数据来自本地同花顺全周期日K（前复权）+ 已选行情数据源"
        f"「{src_label}」的今日实时报价重算，共 {r.get('bars')} 根日K）\n"
        f"实时价格：{quote.get('price')}，昨收 {quote.get('pre')}，今开 {quote.get('open')}，最高 {quote.get('high')}，最低 {quote.get('low')}，"
        f"成交额 {quote.get('amount')}，换手 {quote.get('turnover')}%，行情状态 {quote.get('status')}（{quote.get('update_time')}）\n"
        f"实时筹码/冰点：获利盘 {last.get('profit_ratio_pct')}%，冰点={'是' if last.get('ext') else '否'}"
        f"（获利盘≤10%={last.get('profit_cold')}，成交额达标={last.get('ice_vol_ok')}，"
        f"成交额/近一年最高额={last.get('ice_amt_ratio')}，1/3线={last.get('ice_amt_cap')}），"
        f"量比 {last.get('vr')}，当日涨跌 {last.get('chg_pct')}%，MA5 {last.get('ma5')}\n"
        f"冰点口径：获利盘≤10% 且 当日成交金额 < T 日前 1 年（不含 T 日）最高成交金额的 1/3\n"
        f"七个指标名（结论中一律用指标名，不再使用 V2-A/V2-B/V4-1/V4-2/V4-3/MGR-1/SP-1 代号）：{version_legend()}\n"
        f"七个指标（筹码峰+冰点+交易量 + 两融担保比例 + 二次启动·三破七入）实时交易与持仓：\n" + "\n".join(today_txt) + "\n\n"
        f"最近成交（每个指标最多 2 笔）：\n" + "\n".join(trade_lines) + "\n\n"
        f"七个指标实时回测统计（全周期日K + 今日实时bar 重算）：\n" + "\n".join(bt_rows) + "\n\n"
        "判定规则（务必遵守）：T 日收盘确认买点、T+1 开盘买入；持仓中=已买入且未触发卖出条件；"
        "冰点=获利盘≤10% 且 成交额<近一年最高额1/3（两个条件同时满足才是买点）；"
        "冰点转强/冰点右足/冰点背离 需冰点后放量阳线收复 MA5 且量比≥1.2、涨幅≥1% 确认；"
        "两融担保低吸=两融平均担保比例<240% 的 T 日收盘出信号、T+1 开盘买，收盘跌破 1−0.618 回撤位两日确认次日开盘卖（并含目标止盈）；"
        f"二次启动·三破七入=真实涨停开盘价(启动位)后 {p.sp_break_days} 日内收盘跌破、再 {p.sp_entry_days} 日内放量阳线收盘站回启动位、"
        f"T+1 开盘买，止盈（{target_mode}）或 信号日最低价×(1−{p.sp_stop * 100:g}%) 止损 或 最长持有 {p.sp_hold} 日到期收盘卖。\n"
        "你现在是 WorkBuddy 量化策略评估官，请基于以上实时重算结果输出 Markdown，严格分成两段，用如下二级标题开头：\n"
        "## 买卖交易结论\n"
        "（300 字以内：1. 当前结论：一句话说明该标的在七个指标下的整体状态（持仓中/空仓观望/待买入）并给出 1 个最值得关注的指标；"
        "2. 七指标逐个一行：`- 冰点伏击·无止损：持仓中/空仓观望，一句话理由` 共 7 行；3. 关键价位：下一交易日关注的止损/止盈/触发价与观察条件）\n"
        "## 大模型回测结论\n"
        "（300 字以内：1. 七个指标按收益风险比从优到差排序一行；2. 七指标逐个一行评级与理由；3. 最值得跟踪的指标 + 当前持仓状态要点；4. 风险提示）\n"
        "只使用上面给出的数字，不要编造；不要给出确定性的买卖指令；全文只用指标名，不出现 V2-A/V4-1 这类代号，也不要用「版本」来指代七个指标（用「指标」或直接写指标名）；只讨论已成交的交易（买点/卖点/持仓），不要输出信号次数或「信号日」这类字样。"
    )
    t0 = time.time()
    try:
        model, content = _call_llm_realtime([
            {"role": "system", "content": AI_SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ], max_tokens=2200, timeout=150.0)
        ai_err = None
    except Exception as e:  # noqa: BLE001
        model, content, ai_err = {}, "", str(e)
    llm_s = round(time.time() - t0, 2)
    if ai_err and _ai_has_text(hit):
        # 大模型调用失败：不污染离线文件，保留并沿用上次成功结论（ai_error 照常回传供前端提示）
        return _reuse_obj(hit, ai_err=str(ai_err))
    # 拆两段：买卖交易结论 / 大模型回测结论（兼容旧标题「买卖信号结论」）
    sig_txt, bt_txt = content or "", ""
    if content:
        H1 = "## 买卖交易结论" if "## 买卖交易结论" in content else "## 买卖信号结论"
        m1 = content.find(H1)
        m2 = content.find("## 大模型回测结论")
        if m2 >= 0:
            first = content[len(H1):m2] if m1 >= 0 else content[:m2]
            sig_txt = (first.split("\n", 1)[1] if "\n" in first else first).strip()
            bt_txt = content[m2 + len("## 大模型回测结论"):].strip()
        elif m1 >= 0:
            sig_txt = content[m1 + len(H1):].strip()
        else:
            sig_txt = content
    model_name = str(model.get("name", "") or model.get("id", ""))
    obj = {
        "ok": True,
        "code": code,
        "model": str(model.get("id", "")),
        "model_name": model_name,
        "model_source": str(model.get("source", model.get("url", ""))),
        "realtime_mode": st.realtime_cfg().get("mode", "custom"),
        "elapsed": compute_s,
        "llm_elapsed": llm_s,
        "content": sig_txt,
        "bt_content": bt_txt,
        "ai_error": ai_err,
        "realtime": r,
        "backtest": bt,
        "offline": False,
        "recomputed": True,
        "ai_reused": False,
        "stale": False,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "ai_sig": ai_sig,
        "sig_src": _offline_ai_src(code, {"realtime": r, "model_name": model_name}),
    }
    # 仅把含大模型结论的结果落盘，避免用失败/空响应污染离线资料
    if content and not ai_err:
        disk = offline_read(f"ai_{code}") or {}
        disk["realtime_ai"] = obj
        offline_write(f"ai_{code}", disk)
    return obj
