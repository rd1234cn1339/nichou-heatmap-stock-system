"""自选清单存储：内置 66 条种子 + 用户增删（落 App 容器内 Library/Application Support，iOS 可写）。"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
SEED_FILE = _PKG_DIR / "seed_watchlist.json"


def _data_root() -> Path:
    """可写目录：iOS=Library/Application Support/nichou（NPK 之后资源目录只读）"""
    env = os.environ.get("NICHOU_DATA_DIR")
    if env:
        return Path(env)
    plat = sys.platform
    if plat == "ios":
        home = Path.home()
        return home / "Library" / "Application Support" / "nichou"
    if plat == "darwin":
        return Path.home() / "Library" / "Application Support" / "nichou"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "nichou"


def data_root() -> Path:
    return _data_root()


class Store:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.items: list[dict] = []
        self.updated_at = ""
        self.file = _data_root() / "watchlist.json"
        self._load()

    @staticmethod
    def normalize(row: dict, idx: int) -> dict:
        code = str(row.get("代码", "")).strip().split(".")[0]
        code = re.sub(r"\D", "", code).zfill(6)[-6:]
        typ = str(row.get("类型", "股票")).strip() or "股票"
        return {
            "序号": idx,
            "代码": code,
            "名称": str(row.get("名称", "")).strip() or code,
            "类型": typ,
            "交易所": str(row.get("交易所", "")).strip(),
            "行业": str(row.get("行业", "")).strip() or "未分类",
            "可交易": str(row.get("可交易", "是")).strip() or "是",
        }

    def _load(self) -> None:
        rows = None
        if self.file.exists():
            try:
                raw = json.loads(self.file.read_text(encoding="utf-8"))
                rows = raw.get("items", []) if isinstance(raw, dict) else raw
                self.updated_at = raw.get("updated_at", "") if isinstance(raw, dict) else ""
            except Exception:  # noqa: BLE001
                rows = None
        if not rows:
            # 首次启动或文件损坏：用内置种子
            try:
                rows = json.loads(SEED_FILE.read_text(encoding="utf-8"))
                self.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:  # noqa: BLE001
                rows = []
                self.updated_at = ""
        self.items = [self.normalize(r, i) for i, r in enumerate(rows, 1)]

    def save(self) -> None:
        self.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".json.tmp")
            payload = {"updated_at": self.updated_at, "source": "同花顺 v6（d.10jqka.com.cn）",
                       "items": self.items}
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.file)
        except Exception:  # noqa: BLE001
            # 写失败（例如只读环境）也不让接口挂掉
            pass

    def snapshot(self) -> dict:
        with self.lock:
            return {"ok": True, "source": "同花顺 v6", "updated_at": self.updated_at,
                    "items": [dict(x) for x in self.items]}


STORE = Store()
