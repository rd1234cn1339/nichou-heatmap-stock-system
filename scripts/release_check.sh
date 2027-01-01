#!/bin/bash
# 发布前自检：引擎目录完整性、源码语法、全平台版本号一致性、引擎自检、敏感信息扫描
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
echo "[1/5] 引擎目录完整性"
test -f desktop/engine/engine/server.py && test -f desktop/engine/web/自选股全量清单_2026-12-28.html
echo "  OK"
echo "[2/5] Python 语法检查"
python3 -m compileall -q desktop/engine/engine
find desktop -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
echo "  OK"
echo "[3/5] 内联 JS 语法检查"
python3 - <<'PY'
import re, subprocess, sys
p = "desktop/engine/web/自选股全量清单_2026-12-28.html"
js = "\n;\n".join(s for s in re.findall(r"<script[^>]*>(.*?)</script>", open(p, encoding="utf-8").read(), re.S) if s.strip())
open("/tmp/_nichou_release_check.js", "w", encoding="utf-8").write(js)
r = subprocess.run(["node", "--check", "/tmp/_nichou_release_check.js"], capture_output=True, text=True)
if r.returncode:
    print(r.stderr); sys.exit(1)
PY
echo "  OK"
echo "[4/5] 全平台版本号一致性（CHANGELOG / 桌面 package.json / 引擎 / iOS / 页面）"
python3 - <<'PY'
import json, pathlib, re, sys
root = pathlib.Path(".")

def grab(pattern, path, flags=0):
    s = pathlib.Path(path).read_text(encoding="utf-8")
    m = re.search(pattern, s, flags)
    return m.group(1) if m else None

ios = next((d for d in ("ios", "iOS") if (root / d).is_dir()), None)
if ios is None:
    print("  ✗ 未找到 ios/ 目录"); sys.exit(1)
found = {
    "CHANGELOG 顶部版本": grab(r"^## \[([0-9]+\.[0-9]+\.[0-9]+)\]", "CHANGELOG.md", re.M),
    "desktop/package.json": json.loads(pathlib.Path("desktop/package.json").read_text(encoding="utf-8")).get("version"),
    "desktop/package-lock.json": json.loads(pathlib.Path("desktop/package-lock.json").read_text(encoding="utf-8")).get("version"),
    "desktop engine/__init__.py": grab(r'__version__\s*=\s*"([^"]+)"', "desktop/engine/engine/__init__.py"),
    "ios engine/__init__.py": grab(r'__version__\s*=\s*"([^"]+)"', f"{ios}/engine/engine/__init__.py"),
    "iOS Info.plist": grab(r"<key>CFBundleShortVersionString</key>\s*<string>([^<]+)</string>", f"{ios}/NiChou/Info.plist"),
    "桌面页面 APP_VER": grab(r'const APP_VER = "([^"]+)"', "desktop/engine/web/自选股全量清单_2026-12-28.html"),
    "iOS 页面 APP_VER": grab(r'const APP_VER = "([^"]+)"', f"{ios}/engine/web/自选股全量清单_2026-12-28.html"),
}
mv = set(re.findall(r"MARKETING_VERSION = ([^;]+);", pathlib.Path(f"{ios}/NiChou.xcodeproj/project.pbxproj").read_text(encoding="utf-8")))
found["Xcode MARKETING_VERSION"] = ",".join(sorted(mv))
bad = False
for k, v in found.items():
    print(f"  {k}: {v}")
if len(set(found.values())) != 1 or None in found.values() or "," in found["Xcode MARKETING_VERSION"]:
    print("  ✗ 版本号不一致，请先运行 bash scripts/bump_version.sh <版本>"); bad = True
if bad:
    sys.exit(1)
print("  OK 全部一致")
PY
echo "[5/5] 敏感信息扫描（真实密钥 / 本机路径）"
HITS="$(grep -rniE "gho_|sk-[A-Za-z0-9]{20,}|/Users/kefans" --exclude-dir=.git --exclude="release_check.sh" . | head -5 || true)"
if [ -n "$HITS" ]; then
  echo "$HITS"
  echo "  ⚠ 见上方命中；请确认不含真实密钥或本机路径"
else
  echo "  OK"
fi
echo "全部检查完成"
