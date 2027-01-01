"""本地离线资料层（offline/*.json）—— 移植自 Mac 版 watchlist_server.py。

大模型算出的结论与行情快照统一落盘到数据目录/offline/*.json，下次打开先读离线资料，
只有用户主动点「用大模型重新计算」才重新调用大模型并覆盖离线文件。
首次启动时把内置离线种子（engine/offline_seed/*.json）拷入（不覆盖已有文件）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from .store import STORE, data_root

OFFLINE_VERSION = 1
OFFLINE_LOCK = __import__("threading").Lock()
OFFLINE_DIR = data_root() / "offline"
SEED_OFFLINE_DIR = Path(__file__).resolve().parent / "offline_seed"


def seed_offline() -> None:
    try:
        OFFLINE_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        return
    if not SEED_OFFLINE_DIR.exists():
        return
    for src in SEED_OFFLINE_DIR.glob("*.json"):
        dst = OFFLINE_DIR / src.name
        if dst.exists():
            continue
        try:
            dst.write_bytes(src.read_bytes())
        except Exception:  # noqa: BLE001
            pass


seed_offline()


def _offline_path(name: str) -> Path:
    return OFFLINE_DIR / (re.sub(r"[^0-9A-Za-z_.-]", "_", name) + ".json")


def offline_read(name: str):
    try:
        p = _offline_path(name)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except Exception:  # noqa: BLE001
        return None


def offline_write(name: str, obj: dict) -> None:
    p = _offline_path(name)
    tmp = p.with_suffix(".json.tmp")
    with OFFLINE_LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, p)


def _offline_list_sig() -> str:
    """自选清单指纹：增删自选或改名后，离线热力图快照自动失效。"""
    with STORE.lock:
        s = "|".join(f"{x.get('代码')}:{x.get('名称')}:{x.get('类型')}" for x in STORE.items)
    return hashlib.sha1(f"{OFFLINE_VERSION}|{s}".encode("utf-8")).hexdigest()[:12]


def daily_dir() -> Path:
    from .analytics import DAILY_DIR

    return DAILY_DIR


def _daily_mtime(code: str) -> int:
    f = daily_dir() / f"daily_{code}.csv"
    try:
        return int(f.stat().st_mtime) if f.exists() else 0
    except OSError:
        return 0


def _offline_ai_src(code: str, payload: dict) -> dict:
    rt = payload.get("realtime") or {}
    q = rt.get("quote") or {}
    return {
        "mtime": _daily_mtime(code),
        "as_of": rt.get("as_of") or (payload.get("last") or {}).get("date") or "",
        "price": q.get("price"),
        "model": payload.get("model_name") or payload.get("model") or "",
    }


def _offline_ai_stale(code: str, obj: dict) -> bool:
    """离线资料是否落后：日K文件更新、跨日打开、或当前模型名与落盘时不同。"""
    from . import settings as st

    saved = obj.get("sig_src") or {}
    saved_day = str(obj.get("saved_at") or "")[:10]
    today = time.strftime("%Y-%m-%d")
    model = st.realtime_cfg().get("effective") or ""
    return (saved.get("mtime") != _daily_mtime(code)
            or (bool(saved_day) and saved_day != today)
            or (bool(model) and bool(saved.get("model")) and model != saved.get("model")))


def offline_manifest() -> dict:
    """offline/ 离线资料索引（供前端启动与设置弹窗展示）。"""
    OFFLINE_DIR.mkdir(parents=True, exist_ok=True)
    entries = []
    for p in sorted(OFFLINE_DIR.glob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        st_ = p.stat()
        saved = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st_.st_mtime))
        if p.stem == "heatmap":
            entries.append({"kind": "heatmap", "code": "", "saved_at": obj.get("updated_at") or saved,
                            "rows": len(obj.get("items") or []), "size": st_.st_size,
                            "stale": obj.get("list_sig") != _offline_list_sig()})
        elif p.name.startswith("ai_"):
            code = p.stem[3:]
            for k in ("ai_review", "realtime_ai"):
                o = obj.get(k) or {}
                if o.get("ok"):
                    entries.append({"kind": k, "code": code, "saved_at": o.get("saved_at") or saved,
                                    "model": o.get("model_name") or o.get("model") or "",
                                    "size": st_.st_size, "stale": _offline_ai_stale(code, o)})
    return {"ok": True, "dir": str(OFFLINE_DIR), "version": OFFLINE_VERSION,
            "updated_at": max((e["saved_at"] for e in entries), default=""),
            "count": len(entries), "items": entries}


def offline_clear() -> None:
    with OFFLINE_LOCK:
        OFFLINE_DIR.mkdir(parents=True, exist_ok=True)
        for p in OFFLINE_DIR.glob("*.json"):
            try:
                p.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
