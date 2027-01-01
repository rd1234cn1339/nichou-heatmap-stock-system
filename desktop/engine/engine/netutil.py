"""极简 HTTPS 客户端 + 进程内 TTL 缓存。

不使用 urllib 的 ProxyHandler（它依赖环境变量 + getproxies，iOS 上行为不一致）；
这里用 http.client 直连，失败时按 macOS/iOS 系统代理设置（scutil --proxy）再试一次。
"""

from __future__ import annotations

import gzip
import http.client
import re
import socket
import ssl
import subprocess
import threading
import time
import zlib
from urllib.parse import urlparse

from .constants import UA

_SSL_CTX: ssl.SSLContext | None = None
_SSL_LOCK = threading.Lock()
_PROXY_CACHE: dict = {"at": 0.0, "proxy": None}
_DNS_CACHE: dict = {}
_DNS_LOCK = threading.Lock()


class NetError(Exception):
    """网络请求失败（对用户可读）。"""


def ssl_ctx() -> ssl.SSLContext:
    global _SSL_CTX
    if _SSL_CTX is None:
        with _SSL_LOCK:
            if _SSL_CTX is None:
                ctx = ssl.create_default_context()
                ctx.check_hostname = True
                ctx.verify_mode = ssl.CERT_REQUIRED
                _SSL_CTX = ctx
    return _SSL_CTX


def _system_proxy() -> tuple[str, int] | None:
    """读取系统代理（macOS/iOS 通用，scutil 不存在时返回 None）。"""
    now = time.time()
    if now - _PROXY_CACHE["at"] < 30 and "proxy" in _PROXY_CACHE:
        return _PROXY_CACHE["proxy"]
    proxy = None
    try:
        out = subprocess.run(["scutil", "--proxy"], capture_output=True, text=True, timeout=1.5).stdout
        en_http = re.search(r"HTTPEnable\s*:\s*1", out)
        en_https = re.search(r"HTTPSEnable\s*:\s*1", out)
        if en_https or en_http:
            mh = re.search(r"HTTPSProxy\s*:\s*(\S+)", out) or re.search(r"HTTPProxy\s*:\s*(\S+)", out)
            mp = re.search(r"HTTPSPort\s*:\s*(\d+)", out) or re.search(r"HTTPPort\s*:\s*(\d+)", out)
            if mh and mp:
                proxy = (mh.group(1), int(mp.group(1)))
    except Exception:  # noqa: BLE001
        proxy = None
    _PROXY_CACHE["at"] = now
    _PROXY_CACHE["proxy"] = proxy
    return proxy


def _resolve(host: str, port: int) -> list[str]:
    key = (host, port)
    with _DNS_LOCK:
        hit = _DNS_CACHE.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    ips: list[str] = []
    try:
        for item in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
            ip = item[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        ips = []
    with _DNS_LOCK:
        _DNS_CACHE[key] = (time.time() + 120, ips)
    return ips


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """连到已解析到的 IP，但保留 SNI / 证书校验用的主机名。"""

    def __init__(self, host, port, ip, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _request_once(url: str, headers: dict, timeout: float) -> tuple[int, bytes, str]:
    u = urlparse(url)
    host = u.hostname or ""
    port = u.port or (443 if u.scheme == "https" else 80)
    path = u.path or "/"
    if u.query:
        path += "?" + u.query
    if u.scheme == "https":
        ctx = ssl_ctx()
        last_err: Exception | None = None
        for ip in _resolve(host, port):
            conn = _PinnedHTTPSConnection(host, port, ip, timeout, ctx)
            try:
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                return resp.status, resp.read(), resp.getheader("Content-Encoding") or ""
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:  # noqa: PERF203
                last_err = e
            finally:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass
        raise NetError(f"HTTPS 连接失败（{host}）：{type(last_err).__name__ if last_err else 'DNS 无解析结果'}")
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.getheader("Content-Encoding") or ""
    finally:
        conn.close()


def _request_via_proxy(url: str, headers: dict, timeout: float, proxy: tuple[str, int]) -> tuple[int, bytes, str]:
    u = urlparse(url)
    ph, pp = proxy
    conn = http.client.HTTPSConnection(ph, pp, timeout=timeout, context=ssl_ctx())
    try:
        conn.set_tunnel(u.hostname or "", u.port or 443)
        conn.request("GET", url, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.getheader("Content-Encoding") or ""
    finally:
        conn.close()


def _deflate(status: int, raw: bytes, enc: str) -> bytes:
    if enc.lower() == "gzip" or raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except Exception:  # noqa: BLE001
            try:
                return zlib.decompress(raw, 16 + zlib.MAX_WBITS)
            except Exception:  # noqa: BLE001
                return raw
    if enc.lower() == "deflate":
        try:
            return zlib.decompress(raw)
        except Exception:  # noqa: BLE001
            return raw
    return raw


def http_get_bytes(url: str, headers: dict | None = None, timeout: float = 8.0) -> bytes:
    """GET 原始字节；状态码非 200 抛 NetError（调用方按需重试）。"""
    h = {"User-Agent": UA, "Connection": "close", "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    try:
        status, raw, enc = _request_once(url, h, timeout)
    except Exception as first:  # noqa: BLE001
        proxy = _system_proxy() if urlparse(url).scheme == "https" else None
        if proxy:
            try:
                status, raw, enc = _request_via_proxy(url, h, timeout, proxy)
            except Exception as second:  # noqa: BLE001
                raise NetError(f"{type(first).__name__}: {first} / 代理重试失败: {second}") from first
        else:
            raise NetError(f"{type(first).__name__}: {first}") from first
    if status != 200:
        raise NetError(f"HTTP {status}")
    return _deflate(status, raw, enc)


def decode_bytes(raw: bytes) -> str:
    """优先 UTF-8，其次 GBK（腾讯行情是 GBK）。"""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def http_get_text(url: str, headers: dict | None = None, timeout: float = 8.0, encoding: str | None = None) -> str:
    raw = http_get_bytes(url, headers=headers, timeout=timeout)
    if encoding:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return decode_bytes(raw)


# --------------------------------------------------------------------------- TTL 缓存
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def cache_get(key: str):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    return None


def cache_set(key: str, ttl: float, val) -> None:
    now = time.time()
    with _cache_lock:
        _cache[key] = (now + ttl, val)
        if len(_cache) > 500:
            for k in [k for k, v in _cache.items() if v[0] <= now][:200]:
                _cache.pop(k, None)


def cached(key: str, ttl: float, fn):
    hit = cache_get(key)
    if hit is not None:
        return hit
    val = fn()
    cache_set(key, ttl, val)
    return val
