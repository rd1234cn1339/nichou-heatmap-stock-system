"""行情数据源抽象层（iOS 内嵌引擎精简版：同花顺 v6 为主，失败回退腾讯）。

接口口径与 Mac 版 datasource.py 的 status()/test_config()/current()/config()/set_config() 对齐，
保证网页版「数据源」弹窗在 iOS 内嵌引擎下仍可正常展示（仅同花顺可用）。
"""
from __future__ import annotations

import json
import os
import threading
import time

from .constants import DS_DESC, DS_LABELS
from .store import data_root

CONF_FILE = data_root() / "data_source.json"
SOURCE_LABELS = DS_LABELS
SOURCE_DESC = DS_DESC

_LOCK = threading.RLock()
_DEFAULT = {"source": "ths", "updated_at": ""}
_CONF = {"source": "ths", "updated_at": ""}


def _load() -> None:
    global _CONF
    try:
        if CONF_FILE.exists():
            raw = json.loads(CONF_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("source") in SOURCE_LABELS:
                _CONF = {"source": raw["source"], "updated_at": str(raw.get("updated_at", ""))}
    except Exception:  # noqa: BLE001
        pass


_load()


def _save(cfg: dict) -> None:
    cfg["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    CONF_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONF_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, CONF_FILE)


def current() -> str:
    with _LOCK:
        return _CONF["source"]


def config() -> dict:
    with _LOCK:
        return json.loads(json.dumps(_CONF))


def set_config(payload: dict) -> dict:
    with _LOCK:
        src = str((payload or {}).get("source") or "").strip()
        if src:
            if src not in SOURCE_LABELS:
                raise ValueError(f"未知的数据源：{src}")
            _CONF["source"] = src
        _save(_CONF)
    return config()


def status(code: str = "588170", probe_cfg: dict | None = None) -> dict:
    """各数据源可用性快照（iOS 仅同花顺；不抛异常）。"""
    from . import ths  # 局部导入避免循环

    cfg = probe_cfg if probe_cfg is not None else config()
    src = cfg.get("source") if cfg.get("source") in SOURCE_LABELS else "ths"
    try:
        q = ths.ths_quote(code, "")
        st = bool(q and q.get("price"))
        detail = f"实时 {q.get('price')} · {(q.get('update_time') or '')[:16]}"
    except Exception as e:  # noqa: BLE001
        st, detail = False, f"实时接口受限：{str(e)[:60]}"
    return {
        "ok": True,
        "probe_code": code,
        "source": src,
        "source_label": SOURCE_LABELS[src],
        "options": [{"id": "ths", "name": SOURCE_LABELS["ths"], "desc": SOURCE_DESC["ths"],
                     "ok": st, "detail": detail}],
        "custom": {"url": "", "api_key": "", "headers": "", "quote_url": "", "kline_url": "",
                   "intraday_url": "", "format": "auto"},
        "tdx": {"tq_url": "", "hosts": []},
        "status": {"ths": {"ok": st, "detail": detail}},
        "updated_at": cfg.get("updated_at", ""),
        "embedded": True,
    }


def test_config(payload: dict, code: str = "588170") -> dict:
    out = status(code)
    out["draft"] = True
    out["active_source"] = current()
    out["source"] = current()
    out["source_label"] = SOURCE_LABELS[current()]
    return out
