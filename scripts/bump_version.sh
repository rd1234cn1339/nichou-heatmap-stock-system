#!/bin/bash
# 统一修改全平台客户端版本号（唯一真源 = engine/__init__.py 的 __version__）
# 用法：bash scripts/bump_version.sh 1.0.4 [build号，默认沿用或 +1]
# 同时更新：desktop/package.json、desktop/package-lock.json(根)、
#          desktop/engine 与 ios/engine 的 __init__.py、iOS Info.plist 与 MARKETING_VERSION、
#          页面内联 APP_VER。
set -e
VER="${1:?用法: bump_version.sh <版本如 1.0.4> [build号]}"
BUILD="${2:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

IOS_DIR=""
for d in ios iOS; do [ -d "$d" ] && IOS_DIR="$d" && break; done
[ -n "$IOS_DIR" ] || { echo "未找到 ios/iOS 目录"; exit 1; }

if [ -z "$BUILD" ] && [ -f "$IOS_DIR/NiChou/Info.plist" ]; then
  CUR="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$IOS_DIR/NiChou/Info.plist" 2>/dev/null || echo 0)"
  BUILD=$((CUR + 1))
fi
BUILD="${BUILD:-1}"

python3 - "$VER" "$BUILD" "$IOS_DIR" <<'PY'
import json, pathlib, re, sys
ver, build, ios = sys.argv[1], sys.argv[2], sys.argv[3]

def sub_text(p, pairs, count=None):
    p = pathlib.Path(p)
    s = p.read_text(encoding='utf-8')
    for old, new in pairs:
        if old not in s:
            raise SystemExit(f"未找到待改文本: {p} :: {old}")
        s = s.replace(old, new) if count is None else s.replace(old, new, count)
    p.write_text(s, encoding='utf-8')
    print(f"  updated {p}")

# 1) 引擎版本（唯一真源）
for p in ("desktop/engine/engine/__init__.py", f"{ios}/engine/engine/__init__.py"):
    sub_text(p, [(re.search(r'__version__\s*=\s*"[^"]+"', pathlib.Path(p).read_text(encoding='utf-8')).group(0),
                  f'__version__ = "{ver}"')])

# 2) 桌面 package.json / package-lock 根版本
p = pathlib.Path("desktop/package.json")
s = p.read_text(encoding='utf-8')
s = re.sub(r'("version":\s*")[^"]+(")', rf'\g<1>{ver}\g<2>', s, count=1)
p.write_text(s, encoding='utf-8')
print(f"  updated {p} -> {json.loads(s)['version']}")
p = pathlib.Path("desktop/package-lock.json")
if p.exists():
    # 只改根项目两处（顶层 version 与 packages[""].version），不动依赖树里的 "version"
    lines = p.read_text(encoding='utf-8').split('\n')
    done_root = done_pkg = False
    for i, ln in enumerate(lines):
        if re.match(r'^  "version": "[^"]+",$', ln) and not done_root:
            lines[i] = f'  "version": "{ver}",'
            done_root = True
        elif re.match(r'^      "version": "[^"]+",$', ln) and done_root and not done_pkg:
            lines[i] = f'      "version": "{ver}",'
            done_pkg = True
            break
    if not (done_root and done_pkg):
        raise SystemExit("package-lock.json 根版本定位失败")
    p.write_text('\n'.join(lines), encoding='utf-8')
    print(f"  updated {p} -> {ver}")

# 3) iOS Info.plist
plist = pathlib.Path(ios) / "NiChou" / "Info.plist"
s = plist.read_text(encoding='utf-8')
s = re.sub(r'(<key>CFBundleShortVersionString</key>\s*<string>)[^<]+(</string>)', rf'\g<1>{ver}\g<2>', s)
s = re.sub(r'(<key>CFBundleVersion</key>\s*<string>)[^<]+(</string>)', rf'\g<1>{build}\g<2>', s)
plist.write_text(s, encoding='utf-8')
print(f"  updated {plist} -> {ver} ({build})")

# 4) Xcode 工程 MARKETING_VERSION / CURRENT_PROJECT_VERSION
pbx = pathlib.Path(ios) / "NiChou.xcodeproj" / "project.pbxproj"
s = pbx.read_text(encoding='utf-8')
s = re.sub(r'MARKETING_VERSION = [^;]+;', f'MARKETING_VERSION = {ver};', s)
s = re.sub(r'CURRENT_PROJECT_VERSION = [^;]+;', f'CURRENT_PROJECT_VERSION = {build};', s)
pbx.write_text(s, encoding='utf-8')
print(f"  updated {pbx}")

# 5) 页面内联版本常量
for h in ("desktop/engine/web/自选股全量清单_2026-12-28.html",
          f"{ios}/engine/web/自选股全量清单_2026-12-28.html"):
    p = pathlib.Path(h)
    if not p.exists():
        continue
    s = p.read_text(encoding='utf-8')
    s2 = re.sub(r'(const APP_VER = ")[^"]+(")', rf'\g<1>{ver}\g<2>', s, count=1)
    if s2 == s:
        raise SystemExit(f"未替换到 APP_VER: {p}")
    p.write_text(s2, encoding='utf-8')
    print(f"  updated {p}")
PY

echo "版本号已统一为 ${VER} (build ${BUILD})。记得同步 CHANGELOG 并重新打包五端。"
