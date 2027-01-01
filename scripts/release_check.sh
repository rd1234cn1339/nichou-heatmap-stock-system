#!/bin/bash
# 发布前自检：源码语法、引擎一致性、引擎自检、敏感信息扫描
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
echo "[1/4] 引擎目录完整性"
test -f desktop/engine/engine/server.py && test -f desktop/engine/web/自选股全量清单_2026-12-28.html
echo "  OK"
echo "[2/4] Python 语法检查"
python3 -m compileall -q desktop/engine/engine
find desktop -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
echo "  OK"
echo "[3/4] 内联 JS 语法检查"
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
echo "[4/4] 敏感信息扫描（真实密钥 / 本机路径）"
HITS="$(grep -rniE "gho_|sk-[A-Za-z0-9]{20,}|/Users/kefans" --exclude-dir=.git --exclude="release_check.sh" . | head -5 || true)"
if [ -n "$HITS" ]; then
  echo "$HITS"
  echo "  ⚠ 见上方命中；请确认不含真实密钥或本机路径"
else
  echo "  OK"
fi
echo "全部检查完成"
