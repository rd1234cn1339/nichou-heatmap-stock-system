"""iOS 内嵌引擎版设置模块：大模型接口 + 服务器设置（移植自 Mac 版 settings.py）。

与 Mac 版差异：
  - 配置文件落在 App 可写目录 store.data_root()/settings.json（iOS: Library/Application Support/nichou）；
  - API Key 加密主密钥：iOS 上没有 macOS 钥匙串，用「uid|home|nichou-hw-fallback」派生的本机材料
    （与 Mac 版 ioreg 失败时的兜底口径一致）；
  - 其余字段、校验、调用逻辑与 Mac 版逐行一致。
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .store import data_root

HERE = Path(__file__).resolve().parent
CONF_FILE = data_root() / "settings.json"
_LOCK = threading.RLock()

# --------------------------------------------------------------------------- API Key 加密存储（stdlib）
_ENC_PREFIX = "enc:v1:"
_KDF_SALT = b"nichou-settings-apikey-v1"
_KDF_ROUNDS = 120_000
_MASTER_CACHE: bytes | None = None
_MASTER_LOCK = threading.Lock()


def _hw_material() -> bytes:
    parts = [str(os.getuid()), str(Path.home())]
    try:
        out = subprocess.check_output(["ioreg", "-l"], timeout=4,
                                      stderr=subprocess.DEVNULL).decode("utf-8", "ignore")
        m = re.search(r'"serial-number"\s*=\s*"([^"]+)"', out)
        if m:
            parts.append(m.group(1))
    except Exception:  # noqa: BLE001
        pass
    return ("|".join(parts) + "|nichou-hw-fallback").encode("utf-8")


def _master_material() -> bytes:
    """主密钥种子：iOS 无钥匙串，直接走本机材料派生（keychain 仅 macOS 桌面版使用）。"""
    global _MASTER_CACHE
    with _MASTER_LOCK:
        if _MASTER_CACHE is not None:
            return _MASTER_CACHE
        _MASTER_CACHE = _hw_material()
        return _MASTER_CACHE


def _derive_keys(mat: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", mat, _KDF_SALT, _KDF_ROUNDS, dklen=64)
    return dk[:32], dk[32:]


def _xor_stream(data: bytes, nonce: bytes, key: bytes) -> bytes:
    out = bytearray()
    ctr = 0
    while len(out) < len(data):
        out.extend(hmac.new(key, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest())
        ctr += 1
    return bytes(a ^ b for a, b in zip(data, out[:len(data)]))


def encrypt_api_key(plain: str) -> str:
    if not plain:
        return ""
    enc_key, mac_key = _derive_keys(_master_material())
    nonce = secrets.token_bytes(16)
    ct = _xor_stream(plain.encode("utf-8"), nonce, enc_key)
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    return _ENC_PREFIX + base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")


def _decrypt_with(blob: str, mat: bytes) -> str | None:
    try:
        enc_key, mac_key = _derive_keys(mat)
        raw = base64.urlsafe_b64decode(blob[len(_ENC_PREFIX):].encode("ascii"))
        if len(raw) < 48:
            return None
        nonce, tag, ct = raw[:16], raw[16:48], raw[48:]
        if not hmac.compare_digest(hmac.new(mac_key, nonce + ct, hashlib.sha256).digest(), tag):
            return None
        return _xor_stream(ct, nonce, enc_key).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None


def decrypt_api_key(blob: str) -> str:
    """解密 api_key_enc；兼容旧明文，失败返回空串。"""
    if not blob:
        return ""
    if not blob.startswith(_ENC_PREFIX):
        return blob
    got = _decrypt_with(blob, _master_material())
    if got is not None:
        return got
    return _decrypt_with(blob, _hw_material()) or ""


DEFAULT = {
    "llm": {
        "enabled": True,
        "base_url": "",
        "model": "",
        "api_key": "",
        "api_key_enc": "",
        "temperature": 0.3,
        "max_tokens": 0,
        "timeout": 0,
        "extra_headers": "",
        "fallback_builtin": False,
        "realtime_mode": "custom",
        "realtime_model": "",
        "updated_at": "",
    },
    "server": {
        # 默认 0.0.0.0：局域网内其它设备也能打开（http://<本机局域网IP>:8765/）；
        # 只想本机访问时改成 "127.0.0.1" 并重启引擎。
        "host": "0.0.0.0",
        "port": 8765,
        "open_browser": False,
        "quote_timeout": 25,
        "kline_limit": 500,
        "auto_refresh": True,
        "refresh_interval": 15,
        "cors_origins": "",
        "data_source": "ths",
        "updated_at": "",
    },
}

_HOST_CHOICES = ("127.0.0.1", "0.0.0.0", "localhost")


def _clip(v, lo, hi, default):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def _int(v, lo, hi, default):
    try:
        x = int(float(v))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _bool(v, default):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "是"):
        return True
    if s in ("0", "false", "no", "off", "否"):
        return False
    return default


def _load() -> dict:
    conf = copy.deepcopy(DEFAULT)
    try:
        raw = json.loads(CONF_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return conf
    if isinstance(raw, dict):
        for sec in ("llm", "server"):
            src = raw.get(sec)
            if isinstance(src, dict):
                conf[sec].update({k: v for k, v in src.items() if k in conf[sec]})
    llm = conf["llm"]
    llm["realtime_mode"] = "custom"
    llm["realtime_model"] = ""
    llm["fallback_builtin"] = False
    enc = str(llm.get("api_key_enc") or "")
    plain = str(llm.get("api_key") or "")
    if enc.startswith(_ENC_PREFIX):
        llm["api_key"] = decrypt_api_key(enc)
    elif plain:
        llm["api_key_enc"] = encrypt_api_key(plain)
        _save(conf)
    else:
        llm["api_key"] = ""
    return conf


def _save(conf: dict) -> None:
    """原子写入；只落盘 api_key_enc，绝不把 api_key 明文写进 settings.json。"""
    disk = copy.deepcopy(conf)
    llm = disk["llm"]
    plain = str(llm.get("api_key") or "")
    llm.pop("api_key", None)
    llm["api_key_enc"] = encrypt_api_key(plain) if plain else ""
    try:
        CONF_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONF_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(disk, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, CONF_FILE)
    except Exception:  # noqa: BLE001
        pass


_CONF = _load()


def reload_conf() -> None:
    """重新读取 settings.json（数据目录在运行时才确定时用）。"""
    global _CONF
    with _LOCK:
        _CONF = _load()


def config() -> dict:
    with _LOCK:
        return copy.deepcopy(_CONF)


def masked(conf: dict | None = None) -> dict:
    c = copy.deepcopy(conf if conf is not None else _CONF)
    llm = c["llm"]
    key = str(llm.get("api_key") or "")
    llm["has_key"] = bool(key)
    llm["key_tail"] = key[-4:] if len(key) >= 8 else ("****" if key else "")
    llm["api_key"] = ""
    llm["api_key_enc"] = ""
    return c


def _merge_llm(cur: dict, p: dict) -> dict:
    out = copy.deepcopy(cur)
    for k in ("enabled",):
        if k in p:
            out[k] = _bool(p[k], cur.get(k, True))
    if "realtime_mode" in p:
        out["realtime_mode"] = "custom"
    out["fallback_builtin"] = False
    out["realtime_model"] = ""
    for k in ("base_url", "model", "api_key", "extra_headers"):
        if k in p and p[k] is not None:
            val = str(p[k]).strip()
            if k == "api_key" and val == "":
                continue
            out[k] = val
    if p.get("clear_key") and not str(p.get("api_key") or "").strip():
        out["api_key"] = ""
        out["api_key_enc"] = ""
    if "temperature" in p:
        out["temperature"] = _clip(p["temperature"], 0.0, 2.0, cur.get("temperature", 0.3))
    if "max_tokens" in p:
        out["max_tokens"] = _int(p["max_tokens"], 0, 32000, cur.get("max_tokens", 0))
    if "timeout" in p:
        out["timeout"] = _int(p["timeout"], 0, 600, cur.get("timeout", 0))
    out["base_url"] = str(out.get("base_url") or "").strip()
    if out["base_url"] and not out["base_url"].lower().startswith(("http://", "https://")):
        raise ValueError("大模型接口地址须以 http:// 或 https:// 开头")
    return out


def _merge_server(cur: dict, p: dict) -> dict:
    out = copy.deepcopy(cur)
    if "host" in p:
        h = str(p.get("host") or "").strip()
        if h not in _HOST_CHOICES:
            raise ValueError("监听地址只能是 127.0.0.1 / localhost / 0.0.0.0")
        out["host"] = h
    if "port" in p:
        try:
            port = int(str(p["port"]).strip())
        except (TypeError, ValueError):
            raise ValueError("端口须为 1024–65535 的整数") from None
        if not (1024 <= port <= 65535):
            raise ValueError("端口须为 1024–65535 的整数")
        out["port"] = port
    for k in ("open_browser", "auto_refresh"):
        if k in p:
            out[k] = _bool(p[k], cur.get(k, True))
    if "refresh_interval" in p:
        out["refresh_interval"] = _int(p["refresh_interval"], 0, 3600, cur.get("refresh_interval", 15))
    if "quote_timeout" in p:
        out["quote_timeout"] = _int(p["quote_timeout"], 2, 300, cur.get("quote_timeout", 25))
    if "kline_limit" in p:
        out["kline_limit"] = _int(p["kline_limit"], 20, 5000, cur.get("kline_limit", 500))
    if "cors_origins" in p:
        out["cors_origins"] = str(p.get("cors_origins") or "").strip()
    if "data_source" in p:
        s = str(p.get("data_source") or "").strip()
        if s and s not in ("ths",):
            raise ValueError("默认行情数据源不在可选范围内")
        if s:
            out["data_source"] = s
    return out


def update(payload: dict) -> dict:
    global _CONF
    payload = payload or {}
    with _LOCK:
        cur = copy.deepcopy(_CONF)
        if isinstance(payload.get("llm"), dict):
            cur["llm"] = _merge_llm(cur["llm"], payload["llm"])
        if isinstance(payload.get("server"), dict):
            cur["server"] = _merge_server(cur["server"], payload["server"])
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(payload.get("llm"), dict):
            cur["llm"]["updated_at"] = now
        if isinstance(payload.get("server"), dict):
            cur["server"]["updated_at"] = now
        _save(cur)
        _CONF = cur
    return masked(_CONF)


def read_raw() -> dict:
    with _LOCK:
        return copy.deepcopy(_CONF)


def llm_cfg() -> dict:
    with _LOCK:
        return copy.deepcopy(_CONF["llm"])


def server_cfg() -> dict:
    with _LOCK:
        return copy.deepcopy(_CONF["server"])


# --------------------------------------------------------------------------- 大模型调用
def llm_candidates(cfg: dict | None = None) -> list[str]:
    c = cfg or llm_cfg()
    url = str(c.get("base_url") or "").strip().rstrip("/")
    if not url:
        return []
    if url.endswith("/chat/completions"):
        return [url]
    if url.endswith("/v1"):
        return [url + "/chat/completions"]
    out = [url + "/chat/completions"]
    v1 = url + "/v1/chat/completions"
    if v1 not in out:
        out.append(v1)
    return out


def llm_headers(cfg: dict | None = None) -> dict:
    c = cfg or llm_cfg()
    hdr = {"Content-Type": "application/json"}
    key = str(c.get("api_key") or "").strip()
    if key:
        hdr["Authorization"] = "Bearer " + key
    for line in str(c.get("extra_headers") or "").splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k:
            hdr[k] = v
    return hdr


def realtime_cfg(cfg: dict | None = None) -> dict:
    """全项目唯一模型通道：自定义大模型接口，实时计算与回测解读共用。"""
    c = cfg or llm_cfg()
    base = copy.deepcopy(c)
    base["enabled"] = True
    model = str(c.get("model") or "").strip()
    return {
        "mode": "custom",
        "model": model,
        "cfg": base,
        "custom_ready": (bool(str(base.get("base_url") or "").strip())
                         and bool(model)
                         and bool(str(base.get("api_key") or "").strip())),
        "builtin_models": [],
        "effective": (model + "（自定义接口）") if (str(base.get("base_url") or "").strip() and model
                                                   and str(base.get("api_key") or "").strip()) else "",
    }


def llm_ready(cfg: dict | None = None) -> tuple[bool, str]:
    c = cfg or llm_cfg()
    if not c.get("enabled", True):
        return False, "用户大模型接口未启用（沿用内置通道）"
    if not str(c.get("base_url") or "").strip():
        return False, "未填写大模型接口地址"
    if not str(c.get("model") or "").strip():
        return False, "未填写模型名称"
    if not str(c.get("api_key") or "").strip():
        return False, "未填写 API Key"
    return True, "已配置"


def _extract_chat(data: dict) -> tuple[str, str]:
    ch = (data.get("choices") or [{}])[0] or {}
    msg = ch.get("message") or {}
    c = msg.get("content") or ""
    if isinstance(c, list):
        c = "".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return str(c).strip(), str(ch.get("finish_reason") or "")


def call_llm(messages: list[dict], max_tokens: int = 0, timeout: float = 0.0,
             temperature: float | None = None, cfg: dict | None = None) -> tuple[dict, str]:
    """用用户配置的大模型接口（OpenAI chat/completions 兼容）做一次推理。"""
    c = cfg if cfg is not None else llm_cfg()
    ok, why = llm_ready(c)
    if not ok:
        raise RuntimeError(why)
    cands = llm_candidates(c)
    body = {
        "model": str(c["model"]).strip(),
        "messages": messages,
        "stream": False,
        "temperature": float(c["temperature"]) if temperature is None else float(temperature),
    }
    mt = int(max_tokens or c.get("max_tokens") or 0)
    if mt > 0:
        body["max_tokens"] = mt
    tmo = float(timeout or c.get("timeout") or 150.0)
    hdr = llm_headers(c)
    errs: list[str] = []
    for url in cands:
        req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers=hdr, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=tmo) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:200]
            except Exception:  # noqa: BLE001
                pass
            errs.append(f"{url} HTTP {e.code} {detail}".strip())
            if e.code in (401, 403):
                break
            continue
        except Exception as e:  # noqa: BLE001
            errs.append(f"{url} {type(e).__name__} {str(e)[:80]}")
            continue
        content, finish = _extract_chat(data)
        if not content:
            ch = (data.get("choices") or [{}])[0] or {}
            rsn = str((ch.get("message") or {}).get("reasoning_content") or "")
            if rsn and finish == "length":
                errs.append(f"{url} 空响应（推理模型思考 token 占满 max_tokens，请把 max_tokens 设为 0 或调大）")
            else:
                errs.append(f"{url} 空响应（finish_reason={finish}）")
            continue
        return ({"id": f"user:{body['model']}", "name": f"{body['model']}（用户配置）",
                 "source": "settings.json（Key 加密保存）", "url": url}, content)
    raise RuntimeError("用户大模型接口调用失败（" + "；".join(errs or ["无可用端点"]) + "）")


def probe(payload: dict | None = None, timeout: float = 20.0) -> dict:
    """按草稿（未保存的表单内容）探活大模型接口。不落盘、不改全局配置。"""
    cur = copy.deepcopy(_CONF)
    draft = payload or {}
    try:
        d = draft.get("llm") if isinstance(draft.get("llm"), dict) else draft
        if isinstance(d, dict):
            cur["llm"] = _merge_llm(cur["llm"], d)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    ok, why = llm_ready(cur["llm"])
    if not ok:
        return {"ok": False, "error": why}
    try:
        t0 = time.time()
        model, content = call_llm(
            [{"role": "user", "content": "只回复两个字：可用"}],
            max_tokens=0, timeout=min(timeout, float(cur["llm"].get("timeout") or timeout)),
            cfg=cur["llm"])
        return {"ok": True, "detail": f"可用：{model.get('name')}（{time.time() - t0:.2f}s）",
                "reply": content[:60], "model": model}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:300]}
