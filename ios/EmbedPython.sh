#!/bin/sh
# 把 Python.xcframework 的标准库 + 扩展模块组装进 .app（beeware Python-Apple-support 流程）
# 用法：EmbedPython.sh <AppBundlePath> <iphoneos|iphonesimulator> <ARCHS>
set -e
APP="$1"
PLATFORM="$2"
ARCHS="${3:-arm64}"
SRC="$PROJECT_DIR/Python.xcframework"
PYVER="python3.15"
PLIST_TEMPLATE="$SRC/build/iOS-dylib-Info-template.plist"

# Xcode 传进来的 EFFECTIVE_PLATFORM_NAME 是 "-iphonesimulator"（带前导短横），
# 旧判断 = "iphonesimulator" 不匹配，导致模拟器构建误走真机 .fwork 分支。
PLATFORM="${PLATFORM#-}"
if [ "$PLATFORM" = "iphonesimulator" ]; then
    SLICE="$SRC/ios-arm64_x86_64-simulator"
    if echo "$ARCHS" | grep -q "arm64"; then
        DYN="$SLICE/lib-arm64/$PYVER/lib-dynload"
        SLICE_LIB="$SLICE/lib-arm64/$PYVER"
    else
        DYN="$SLICE/lib-x86_64/$PYVER/lib-dynload"
        SLICE_LIB="$SLICE/lib-x86_64/$PYVER"
    fi
    INCLUDE_DYNLOAD=1
else
    SLICE="$SRC/ios-arm64"
    DYN="$SLICE/lib-arm64/$PYVER/lib-dynload"
    SLICE_LIB="$SLICE/lib-arm64/$PYVER"
    INCLUDE_DYNLOAD=0   # 真机：扩展模块必须走 Frameworks/xxx.framework（iOS 不允许 dlopen 普通 .so）
fi

DEST="$APP/python"
rm -rf "$DEST"
mkdir -p "$DEST/lib/$PYVER"
# 与官方 utils.sh 一致：先拷共享 lib（有的话），再拷 slice 的 lib（lib-dynload 并进来）；
# 不要 libpython*.dylib —— 那是链接期产物，App 里已经有 Python.framework
if [ -d "$SRC/lib/$PYVER" ]; then
    rsync -au "$SRC/lib/$PYVER/" "$DEST/lib/$PYVER/" \
        --exclude 'libpython*.dylib' --exclude 'lib-dynload' --exclude '__pycache__' \
        --exclude 'test' --exclude 'idlelib' --exclude 'tkinter' --exclude 'turtledemo' \
        --exclude 'lib2to3' --exclude 'ensurepip' --exclude 'venv' --exclude 'pydoc_data' \
        --exclude 'unittest' 2>/dev/null || true
fi
if [ -d "$SLICE_LIB" ]; then
    rsync -au "$SLICE_LIB/" "$DEST/lib/$PYVER/" \
        --exclude 'libpython*.dylib' --exclude 'lib-dynload' --exclude '__pycache__' \
        --exclude 'test' --exclude 'idlelib' --exclude 'tkinter' --exclude 'turtledemo' \
        --exclude 'lib2to3' --exclude 'ensurepip' --exclude 'venv' --exclude 'pydoc_data' \
        --exclude 'unittest' 2>/dev/null || true
fi
echo "[EmbedPython] stdlib -> $(du -sh "$DEST/lib/$PYVER" | cut -f1)"

if [ "$INCLUDE_DYNLOAD" = "1" ]; then
    mkdir -p "$DEST/lib/$PYVER/lib-dynload"
    cp "$DYN"/*.so "$DEST/lib/$PYVER/lib-dynload/" 2>/dev/null || true
    echo "[EmbedPython] dynload(sim): $(ls "$DEST/lib/$PYVER/lib-dynload" | wc -l | tr -d ' ') modules"
else
    # 真机：把扩展模块做成 Frameworks/xxx.framework/xxx，并在 lib-dynload 放 .fwork 占位
    # （与 Python.xcframework/build/utils.sh 的 install_dylib 完全一致：
    #   1) 拷 iOS-dylib-Info-template.plist 并用 plutil 填 CFBundleExecutable / CFBundleIdentifier
    #   2) <mod>.origin 记录 .fwork 在包内的相对路径（官方是 <install_base>/<mod>....fwork）
    #   3) lib-dynload/<name>.so.fwork 内容写 "Frameworks/<mod>.framework/<mod>"（官方写法；
    #      ctypes 的 _load_library 会读 .fwork 内容并拼 dirname(sys.executable)，空文件会让它拼出空路径）
    mkdir -p "$DEST/lib/$PYVER/lib-dynload" "$APP/Frameworks"
    BUNDLE_PREFIX="com.kefans.nichou"
    SIGN_ID="${EXPANDED_CODE_SIGN_IDENTITY:-}"
    for so in "$DYN"/*.so; do
        [ -e "$so" ] || continue
        name=$(basename "$so" .so)
        mod=$(echo "$name" | cut -d. -f1)
        fw="$APP/Frameworks/$mod.framework"
        rm -rf "$fw"; mkdir -p "$fw"
        cp "$so" "$fw/$mod"
        if [ -e "$PLIST_TEMPLATE" ]; then
            cp "$PLIST_TEMPLATE" "$fw/Info.plist"
            plutil -replace CFBundleExecutable -string "$mod" "$fw/Info.plist"
            plutil -replace CFBundleIdentifier -string "$(echo "$BUNDLE_PREFIX.$mod" | tr '_' '-')" "$fw/Info.plist"
        fi
        printf 'python/lib/%s/lib-dynload/%s.so.fwork\n' "$PYVER" "$name" > "$fw/$mod.origin"
        printf 'Frameworks/%s.framework/%s\n' "$mod" "$mod" > "$DEST/lib/$PYVER/lib-dynload/$name.so.fwork"
    done
    n_fw=$(ls "$APP/Frameworks" | grep -c '\.framework$' | tr -d ' ')
    echo "[EmbedPython] dynload(device) -> $n_fw frameworks"
    # 有签名身份时对每个 framework 单独签名（与 utils.sh 一致；无签名身份时跳过，留给用户自签）
    if [ -n "$SIGN_ID" ] && [ "$SIGN_ID" != "-" ] && [ "$SIGN_ID" != "" ]; then
        for fw in "$APP"/Frameworks/*.framework; do
            [ -e "$fw" ] || continue
            /usr/bin/codesign --force --sign "$SIGN_ID" ${OTHER_CODE_SIGN_FLAGS:-} -o runtime --timestamp=none \
                --preserve-metadata=identifier,entitlements,flags --generate-entitlement-der "$fw" || true
        done
        echo "[EmbedPython] signed frameworks with $SIGN_ID"
    fi
fi
