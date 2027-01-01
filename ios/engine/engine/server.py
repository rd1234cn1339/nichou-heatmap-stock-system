"""HTTP 路由（ThreadingHTTPServer，仅回环监听），接口与 Mac 版 watchlist_server.py 对齐。"""

from __future__ import annotations

import json
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import ai as ai_mod
from . import analytics as an
from . import datasource as ds
from . import margin as mg
from . import market
from . import offline
from . import settings as st
from .analytics import DataError
from .store import STORE, data_root
from .ths import ThsError

SERVER_VERSION = "NichouEngine/2.0"


def _log(msg: str) -> None:
    try:
        sys.stderr.write(f"[engine] {msg}\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = SERVER_VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 降低日志噪音：只记录非 /api/ 请求
        try:
            first = str(args[0]) if args else ""
        except Exception:  # noqa: BLE001
            first = ""
        if "/api/" not in first:
            _log("http " + (fmt % args if args else ""))

    # -- helpers -----------------------------------------------------------
    def _cors_origin(self) -> str | None:
        """按设置里的 cors_origins 决定是否回 Access-Control-Allow-Origin。"""
        try:
            origins = [x.strip() for x in str(st.server_cfg().get("cors_origins") or "").splitlines() if x.strip()]
        except Exception:  # noqa: BLE001
            origins = []
        if not origins:
            return None
        if "*" in origins:
            return "*"
        req_origin = (self.headers.get("Origin") or "").strip()
        return req_origin if req_origin in origins else None

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        co = self._cors_origin()
        if co:
            self.send_header("Access-Control-Allow-Origin", co)
            if co != "*":
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n > 0 else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            return {}

    # -- routes ------------------------------------------------------------
    def do_OPTIONS(self):  # noqa: N802
        self._send(204, b"", "text/plain")

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        qs = parse_qs(u.query)

        def one(k, d=""):
            return (qs.get(k, [d])[0] or d)

        try:
            if u.path in ("/", "/index.html", "/" + market.HTML_FILE.name):
                if not market.HTML_FILE.exists():
                    self._json(404, {"ok": False, "error": "HTML 文件不存在"})
                    return
                self._send(200, market.HTML_FILE.read_bytes(), "text/html; charset=utf-8")
                return
            if u.path in ("/backtest", "/backtest.html", "/" + market.BACKTEST_FILE.name):
                if not market.BACKTEST_FILE.exists():
                    self._json(404, {"ok": False, "error": "回测报告 HTML 不存在"})
                    return
                self._send(200, market.BACKTEST_FILE.read_bytes(), "text/html; charset=utf-8")
                return
            if u.path == "/api/state":
                s = STORE.snapshot()
                s["offline"] = offline.offline_manifest()
                self._json(200, s)
                return
            if u.path == "/api/offline":
                self._json(200, offline.offline_manifest())
                return
            if u.path == "/api/offline/item":
                code = an.clean_code(one("code"))
                self._json(200, {"ok": True, "code": code, "data": offline.offline_read(f"ai_{code}") or {}})
                return
            if u.path == "/api/heatmap":
                self._json(200, market.heatmap_for(force=(one("force") in ("1", "true"))))
                return
            if u.path == "/api/lookup":
                self._json(200, market.lookup(one("code")))
                return
            if u.path == "/api/datasource":
                self._json(200, market.datasource_config())
                return
            if u.path == "/api/settings":
                self._json(200, market.settings_view())
                return
            if u.path == "/api/quote":
                q = market.quote_for(one("code"), one("type"), one("source") or None)
                self._json(200, {"ok": True, "quote": q, "source": q.get("src") or ds.current()})
                return
            if u.path == "/api/intraday":
                self._json(200, market.intraday_for(one("code"), one("type"), one("source") or None))
                return
            if u.path == "/api/kline":
                # all=1 / bars=0：返回与回测同源的全周期日K（日线图「全部」用于显示全部历史 ▲买/▼卖）
                full = (one("all") in ("1", "true", "yes")) or (one("bars") == "0")
                self._json(200, market.kline_for(one("code"), one("type"), source=one("source") or None, full=full))
                return
            if u.path == "/api/indicator":
                self._json(200, an.indicator_for(one("code")))
                return
            if u.path == "/api/chip":
                self._json(200, an.chip_for(one("code")))
                return
            if u.path == "/api/realtime":
                self._json(200, an.realtime_for(one("code")))
                return
            if u.path == "/api/backtest":
                self._json(200, an.backtest_for(one("code")))
                return
            if u.path == "/api/margin":
                self._json(200, mg.margin_payload(force=(one("force") in ("1", "true"))))
                return
            if u.path == "/api/margin/collateral":
                try:
                    self._json(200, mg.margin_collateral(one("code"), force=(one("force") in ("1", "true"))))
                except DataError as e:
                    self._json(400, {"ok": False, "error": str(e)})
                return
            if u.path == "/api/items":
                self._json(200, STORE.snapshot())
                return
            if u.path == "/api/info":
                self._json(200, market.engine_info())
                return
            if u.path == "/api/export.csv":
                self._send(200, market.export_csv(), "text/csv; charset=utf-8",
                           {"Content-Disposition": 'attachment; filename="watchlist.csv"'})
                return
            if u.path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return
            self._json(404, {"ok": False, "error": "not found"})
        except DataError as e:
            self._json(200, {"ok": False, "error": str(e)})
        except ThsError as e:
            self._json(502, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            _log("GET %s 500: %s" % (u.path, traceback.format_exc(limit=3)))
            self._json(500, {"ok": False, "error": f"服务内部错误：{e}"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        try:
            if u.path == "/api/items":
                status, obj = market.add_item(self._read_json())
                self._json(status, obj)
                return
            if u.path == "/api/backtest":
                body = self._read_json()
                self._json(200, an.backtest_for(str(body.get("code", ""))))
                return
            if u.path == "/api/ai-review":
                body = self._read_json()
                self._json(200, ai_mod.ai_review_for(str(body.get("code", "")), force=bool(body.get("force"))))
                return
            if u.path == "/api/realtime-ai":
                body = self._read_json()
                self._json(200, ai_mod.realtime_ai_for(str(body.get("code", "")), force=bool(body.get("force"))))
                return
            if u.path == "/api/offline/refresh":
                body = self._read_json()
                raw_code = str(body.get("code") or "").strip()
                code = an.clean_code(raw_code) if raw_code else ""   # 只刷新 heatmap 时无需标的代码
                kind = str(body.get("kind") or "all")
                if kind != "heatmap" and not code:
                    self._json(400, {"ok": False, "error": "重算大模型结论需要 6 位标的代码"})
                    return
                out: dict = {"ok": True, "code": code, "kind": kind}
                if kind in ("ai_review", "all"):
                    out["ai_review"] = ai_mod.ai_review_for(code, force=True)
                if kind in ("realtime_ai", "all"):
                    out["realtime_ai"] = ai_mod.realtime_ai_for(code, force=True)
                if kind in ("heatmap", "all"):
                    out["heatmap"] = market.heatmap_for(force=True)
                self._json(200, out)
                return
            if u.path == "/api/offline/clear":
                offline.offline_clear()
                self._json(200, {"ok": True, "manifest": offline.offline_manifest()})
                return
            if u.path == "/api/datasource":
                status, obj = market.set_datasource(self._read_json())
                self._json(status, obj)
                return
            if u.path == "/api/datasource/test":
                status, obj = market.test_datasource(self._read_json())
                self._json(status, obj)
                return
            if u.path == "/api/settings":
                status, obj = market.save_settings(self._read_json())
                self._json(status, obj)
                return
            if u.path == "/api/settings/test":
                status, obj = market.test_settings_llm(self._read_json())
                self._json(status, obj)
                return
            self._json(404, {"ok": False, "error": "not found"})
        except (DataError, RuntimeError) as e:
            self._json(200, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            _log("POST %s 500: %s" % (u.path, traceback.format_exc(limit=3)))
            self._json(500, {"ok": False, "error": f"服务内部错误：{e}"})

    def do_DELETE(self):  # noqa: N802
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        try:
            code = ""
            if u.path == "/api/items":
                code = qs.get("code", [""])[0]
            elif u.path.startswith("/api/items/"):
                code = u.path.rsplit("/", 1)[-1]
            if code:
                status, obj = market.delete_item(code)
                self._json(status, obj)
                return
            self._json(404, {"ok": False, "error": "not found"})
        except Exception as e:  # noqa: BLE001
            _log("DELETE %s 500: %s" % (u.path, traceback.format_exc(limit=3)))
            self._json(500, {"ok": False, "error": f"服务内部错误：{e}"})


class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):  # 不让单连接异常打崩进程
        _log("conn error: " + traceback.format_exc(limit=3))


def _prepare_data() -> None:
    """启动时准备数据：解压内置日K种子 + 初始化离线资料目录。"""
    try:
        an.ensure_daily_seed()
    except Exception as e:  # noqa: BLE001
        _log(f"ensure_daily_seed failed: {e}")
    try:
        offline.seed_offline()
    except Exception as e:  # noqa: BLE001
        _log(f"seed_offline failed: {e}")


def serve(host: str = "0.0.0.0", port: int = 8765, wait: bool = True):
    """起 HTTP 服务；端口被占则顺延 9 个端口。wait=False 时后台线程运行并立即返回。

    默认监听 0.0.0.0（局域网可访问）：同一 Wi-Fi 下的手机/平板/电脑浏览器打开
    http://<本机局域网IP>:<端口>/ 即可使用；本机 127.0.0.1 / localhost 同样可访问。
    只想本机访问时，把 settings.json 的 server.host 改成 127.0.0.1 并重启引擎即可。
    """
    # iOS 真机若用户拒绝「本地网络」权限，0.0.0.0 可能 bind 失败；
    # 此时自动回退 127.0.0.1，保证 App 内嵌引擎本身仍可用（仅局域网访问不可用）。
    if host in ("", "localhost", "127.0.0.1", "::1"):
        bind_candidates = ["127.0.0.1"]
    elif host == "0.0.0.0":
        bind_candidates = ["0.0.0.0", "127.0.0.1"]
    else:
        bind_candidates = [host, "127.0.0.1"]
    httpd = None
    bind = bind_candidates[0]
    chosen = port
    last_err = None
    for candidate in bind_candidates:
        for p in range(port, port + 10):
            try:
                httpd = _ReuseThreadingHTTPServer((candidate, p), Handler)
                bind, chosen = candidate, p
                break
            except OSError as e:  # noqa: BLE001
                last_err = e
                continue
        if httpd is not None:
            break
    if httpd is None:
        raise RuntimeError(f"端口 {port}~{port + 9} 都被占用，无法启动内嵌行情引擎（{last_err}）")
    market.SERVER_STATE["host"] = bind
    market.SERVER_STATE["port"] = chosen
    _log(f"nichou engine listening on http://{bind}:{chosen} (items={len(STORE.items)})")
    if not wait:
        import threading
        import time as _time

        # 关键：线程里必须包一层 try/except —— 未捕获异常会让 CPython 调
        # Py_FatalError → abort() → App 闪退（真机崩溃根因之一）。
        def _run_httpd(srv):
            try:
                _prepare_data()
                srv.serve_forever(poll_interval=0.25)
            except BaseException as e:  # noqa: BLE001
                try:
                    _log(f"engine thread died: {type(e).__name__}: {e}")
                except Exception:
                    pass
                while True:  # 线程不退出，避免解释器收尾阶段再出事
                    _time.sleep(3600)

        t = threading.Thread(target=_run_httpd, args=(httpd,), name="nichou-engine", daemon=True)
        t.start()
        _LAST_BIND[0] = (bind, chosen)
        return bind, chosen
    _prepare_data()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return bind, chosen


# 最近一次实际监听的 (host, port)
_LAST_BIND: list = [None]


def last_listen():
    """返回最近一次监听的 (host, port) 或 None。"""
    return _LAST_BIND[0]
