# NiChou · 筹码峰 iOS 版（大模型热力图选股系统 + 全量指标引擎）

与 macOS 网页版 `自选股全量清单_2026-12-28.html`（服务 `watchlist_server.py`，8765 端口）同一套数据与口径的原生 SwiftUI 客户端。

**自 2026-12-30 起：iOS 版自带内嵌行情引擎**——App 内嵌 Python.xcframework（CPython 3.15，beeware Python-Apple-support）随时拉起本地行情服务（**默认监听 `0.0.0.0:8765`，被占顺延 8766..8774；同一 Wi-Fi 下手机/电脑浏览器可用 `http://本机IP:8765/` 访问**），直接联网抓腾讯行情 + 同花顺 + 东方财富 + 官方两融，不需要电脑开机、也不需要电脑开服务器。**2026-12-31 起引擎补齐 Mac 版全量能力**：7 指标实时计算与回测、筹码分布、AI 解读（离线种子）、官方两融担保数据、离线资料层、新版网页 UI（App 内 WKWebView 全屏打开）。**同日改造**：实时计算按钮离线过期自动重算、决策面板合并为单块（指标表 + 逐笔明细 + 大模型结论）、监听地址 0.0.0.0 局域网可访问。

## 功能

- **主页热力图**：深色底 + 暖黄渐变标题「明天会继续吗？」+ 指数条（上证/深证成指/创业板指/科创50 + 涨跌家数）+ 图例（面积=总市值 √压缩、红涨绿跌渐变条、自选数、更新时间）
- 两级正方形树图（行业 → 个股），面积权重与网页版一致（√市值压缩，指数/板块用成交额，无数据灰格）
- 触摸格子：显示信息卡（现价 / 昨收 / 市值 / 当前涨幅 / 3日涨幅 / 量比 / 成交额 + 行业）
- 手势：单指拖动平移、双指捏合缩放（1×–12×）、双击进入行情详情
- **自选清单**：搜索名称/代码/行业、按类型/交易所筛选、仅可交易开关、点行打开行情
- **行情详情**：现价/涨跌/今开最高最低昨收、成交额/量/换手/量比/市值、最近 90 根日 K 线（红涨绿跌）
- **说明 / 行情统计** 弹窗：板块合计、涨跌家数、口径说明
- **设置**：行情服务地址（默认 `127.0.0.1:8765`，即内嵌引擎）、端口、测试连接、保存并重连；「引擎状态」一栏显示当前地址、**局域网访问地址（`lan_url`，同一 Wi-Fi 下的手机/电脑浏览器打开）**与内嵌引擎状态
- **网页版**（首页顶栏「网页版」按钮）：全屏 WKWebView 加载内嵌引擎托管的 `自选股全量清单_2026-12-28.html` 与 `/backtest` 回测报告；顶栏可切换「自选清单 / 回测报告」，支持刷新、返回手势、下拉收起键盘
- 离线时降级为本地内嵌清单（66 只）灰格显示，不白屏

## 内嵌行情引擎（App 自带服务器）

启动流程（`AppModel.startup()` → `PyRuntimeStart()`）：

1. 后台线程调 `PyRuntimeStart()`，它用 `Py_InitializeFromConfig` 初始化 App 内的 CPython 3.15；
2. `sys.path` 依次加入 `app/python/lib/python3.15/lib-dynload`、`.../lib/python3.15`、`app/python/lib`、`app/engine`；
3. `import engine` → 调 `engine.start_engine()`（无参，默认 `wait=False`，后台线程跑 `ThreadingHTTPServer` 立即返回 `(host, chosen_port)`）；**默认监听 `0.0.0.0`（局域网可访问）**，同一 Wi-Fi 下的其它设备（手机/电脑浏览器）打开 `http://<本机局域网IP>:<端口>/` 即可；本机与 App 内的网页版仍走 `127.0.0.1:<端口>`；
4. Swift 轮询 `GET /api/info`（`engine=="nichou-embedded"`），就绪后顶部状态条显示「● 内嵌引擎已就绪」；8765 被占用时引擎顺延 8766..8774，Swift 通过 `PyRuntimeListenPort()` 取真实端口；随后再读一次 `/api/settings` 的 `runtime.lan_url` 存到 `lanURL`，在「设置 → 引擎状态」里展示「局域网访问地址」。
   - 首次打开时 iOS 会弹「本地网络」权限（`Info.plist` 的 `NSLocalNetworkUsageDescription`），需允许才能被局域网其它设备访问。
   - 桌面/宿主版 `watchlist_server.py` 同步：`settings.json` 的 `server.host` 默认 `0.0.0.0`（`--host` 可覆盖，`--port` 不变 8765），启动日志与 `/api/settings` 的 `runtime` 同样给出 `lan_ip`/`lan_url`。

### 引擎模块（`engine/engine/`）

| 模块 | 作用 |
|---|---|
| `__init__.py` | 包入口：`start_engine(host, port, wait)` / `main(argv)`（`--selftest`） |
| `server.py` | HTTP 服务 `ThreadingHTTPServer`、全部 `/api/*` 路由、HTML 托管、错误码、`_prepare_data()`、`last_listen()` |
| `market.py` | 热力图（离线优先 + 腾讯/同花顺/东财抓取）、单只行情/日K/分时（同花顺主 + 腾讯回退 + 本地日K兜底）、`lookup`、自选增删导出、设置读写、数据源配置、`engine_info`；转发 `indicator/chip/realtime/backtest/margin/ai` |
| `analytics.py` | 7 指标计算（`indicator_for`）、回测（`backtest_for`）、筹码（`chip_for`）、实时计算（`realtime_for`）、`ensure_daily_seed()`、日K兜底 `_quote_from_last_bar` |
| `ai.py` | 大模型解读：`ai_review_for` / `realtime_ai_for`（离线种子优先 → 300s 内存缓存 → 调自定义大模型接口；不回退内置通道）；仅成功且非空才落盘 `offline/ai_<code>.json` |
| `system_versions7_pool.py` | 七版策略（V2-A/V2-B/V4-1/V4-2/V4-3/MGR-1/SP-1）信号与回测核心（`_roll` 为增量均值实现，与 pandas 在 59 只×6 策略 19065 信号中仅 1 处 ULP 边界差） |
| `chip_core.py` | 筹码分布核心（300 日衰减 + 120 格价格区间） |
| `margin.py` | 官方两融：市场平均维持担保比例（csdata 官网）、担保股票统计缓存、按票担保资格 |
| `offline.py` | 离线资料层：`offline_read/write/clear/manifest/seed_offline`、`_offline_list_sig()`、`_offline_ai_src/_offline_ai_stale` |
| `settings.py` | 配置读写（`settings.json`，受保护字段 `enc:v1:` 加密存储）、大模型配置/探活 `llm_cfg/llm_ready/call_llm/probe/realtime_cfg`、服务器配置 `server_cfg` |
| `datasource.py` | 数据源选择（`ths` 同花顺 v6 / `qq` 腾讯行情）、`status/test_config/current/set_config` |
| `ths.py` / `tencent.py` / `eastmoney.py` | 三个行情/数据抓取通道（同花顺 v6、腾讯行情、东财涨跌家数） |
| `store.py` | 自选清单（种子 66 条 `seed_watchlist.json`/`watchlist.json` + 用户增删，落 `<数据根>/watchlist.json`） |
| `constants.py` | 版本标签、板块别名、指数代码、交易所推断等常量 |
| `netutil.py` | 带超时/重试的 HTTP 工具与本地缓存 |
| `selftest.py` | `--selftest` 自检：依赖导入、清单、种子解压、指标/回测/筹码/两融/离线/AI/设置/数据源/HTML 存在性；网络项仅提示不 gate |

### 数据包与种子（打包进 App，随 `engine` 目录一起拷）

| 路径 | 内容 | 首次启动落点 |
|---|---|---|
| `engine/engine/seed_data/ths_watchlist.zip` | 59 只 `daily_*.csv`（2,087,391 B） | 解压到 `<数据根>/ths_watchlist/`（仅补缺失或空文件） |
| `engine/engine/seed_data/margin_{guarantee,csdata,collateral_cache}.json` | 官方两融缓存 | `<数据根>/`（不覆盖已有） |
| `engine/engine/offline_seed/*.json` | `ai_588170.json` 等 7 只的 `ai_review`+`realtime_ai` 结论（2026-12-30 生成）+ `heatmap.json` | `<数据根>/offline/`（不覆盖已有） |
| `engine/web/自选股全量清单_2026-12-28.html` | 网页版主页（224,675 B） | 由 `server.py` 直接读，不落盘 |
| `engine/web/自选62只可交易品种_同花顺日K_保留4版回测.html` | 回测报告（1,057,481 B） | 同上 |

数据根 = `~/Library/Application Support/nichou`（桌面调试可用 `NICHOU_DATA_DIR=/tmp/x` 覆盖）。

### 接口（与 Mac 版 `watchlist_server.py` 同口径，字段名/中文键/数值单位一致）

**GET**

| 路由 | 说明 |
|---|---|
| `/`、`/index.html`、`/<自选股全量清单_2026-12-28.html>` | 网页版主页 HTML |
| `/backtest`、`/backtest.html`、`/<回测报告文件名>` | 回测报告 HTML |
| `/api/info` | `{engine:"nichou-embedded", version:"2.0.0", items, sources, features}`（就绪探测用） |
| `/api/state` | 自选清单（种子 66 条 + 用户增删）+ `offline` 清单摘要 |
| `/api/items` | 同 `/api/state`（`{ok, source, updated_at, items}`） |
| `/api/offline` | 离线资料清单 `{ok, count, updated_at, items:[{code, kind, saved_at, stale, ...}]}` |
| `/api/offline/item?code=` | 单只离线资料 `{ok, code, data:{ai_review?, realtime_ai?}}`（无则 `data:{}`） |
| `/api/heatmap[?force=1]` | 热力图快照：非 force 且离线种子 `list_sig` 匹配 → 返回离线快照（`offline:true`）；否则抓取腾讯批量 + 同花顺板块 + 东财涨跌家数 + 指数条并写离线 |
| `/api/quote?code=&type=&source=` | 单只实时快照（同花顺 v6 主；失败回退腾讯；再失败本地日K兜底；`source` 回传实际来源） |
| `/api/intraday?code=&type=` | 分时（同花顺 `ths_intraday`） |
| `/api/kline?code=&type=&source=` | 日K（同花顺 140 根；失败回退腾讯前复权 160 根取末 140）；不再接受 `limit` 参数，按 `server_cfg()["kline_limit"]` 裁剪 |
| `/api/lookup?code=` | 6 位代码 → 名称/类型/交易所/可交易 |
| `/api/indicator?code=` | 7 版指标：`{ok, code, bars, as_of, last, signals, signal_counts, trades, trade_counts, positions, pending, ...}` |
| `/api/chip?code=` | 筹码分布：`{ok, code, days_n, alpha, as_of, src, quote_time, grid[120]{p05,p15,p50,p85}, ...}` |
| `/api/realtime?code=` | 实时计算：`{ok, code, bars, as_of, realtime, today_added, quote, source, source_label, ...}` |
| `/api/backtest?code=` | 7 版回测：`{ok, code, start, end, bars, params, versions[7], last, ...}` |
| `/api/margin[?force=1]` | 官方两融：市场平均维持担保比例（csdata 官网最新日）+ 担保统计 |
| `/api/margin/collateral?code=` | 单只担保资格/折算率（官方全市场统计；`row:null` 为正常，附提示以券商名单为准） |
| `/api/datasource` | 数据源配置与探测状态 |
| `/api/settings` | 脱敏配置 + runtime（pid/port/host/url/**lan_ip/lan_url**/restart_required/python/cwd）+ 数据源 + 大模型状态 + 实时通道 + `embedded:true`。`host` 为 `0.0.0.0`/空时 `url` 显示局域网地址（取不到退回 `127.0.0.1`） |
| `/api/export.csv` | 导出自选清单 CSV（UTF-8 BOM） |
| `/favicon.ico` | 204 |

**POST**（JSON body）

| 路由 | 说明 |
|---|---|
| `/api/items` `{code}` | 加自选（6 位数字校验；名称由同花顺取） |
| `/api/backtest` `{code}` | 同 GET `/api/backtest` |
| `/api/ai-review` `{code, force?}` | 7 版回测 AI 解读：离线种子 → 缓存 → 调大模型（未配置返回 `ok:false` 提示，不回退内置通道） |
| `/api/realtime-ai` `{code, force?}` | 实时计算 AI 解读：同上，`content` 为买卖结论、`bt_content` 为回测结论 |
| `/api/offline/refresh` `{code?, kind?}` | `kind` ∈ `ai_review|realtime_ai|heatmap|all`（默认 all）；重算并写离线；缺 code 且 kind 需要 code → 400 `重算大模型结论需要 6 位标的代码` |
| `/api/offline/clear` | 清空离线目录（返回新 manifest；下次进入会重新 seed 或重新抓取） |
| `/api/datasource` `{data_source}` | 设置数据源（非法 → 400） |
| `/api/datasource/test` `{}` | 探活数据源（默认用首个可交易标的） |
| `/api/settings` `{...}` | 保存设置（含 `server.data_source` 同步到数据源配置）；返回脱敏视图 + `saved_at` |
| `/api/settings/test` `{llm:{...}}` 或 `{realtime:true, llm:{...}}` | 按表单草稿探活大模型 / 实时通道（不落盘） |

**DELETE**

| 路由 | 说明 |
|---|---|
| `/api/items?code=` 或 `/api/items/<code>` | 从自选删除（不存在 → 404；中文错误信息） |

错误约定：`DataError`/`RuntimeError` → 200 `{ok:false, error}`；`ThsError` → 502 `{ok:false, error}`；其他 → 500 `服务内部错误：{e}`（记日志）；未知路径 → 404 `{ok:false, error:"not found"}`；`OPTIONS` → 204。CORS 响应头仅当 `server_cfg()["cors_origins"]` 配置了才下发（`*` 全开；否则 Origin 在列表才回，且带 `Vary: Origin`）；默认不开。

## 离线资料层与 AI 结论

- App 内置离线种子（`engine/engine/offline_seed/`）：`ai_588170.json` 等 7 只标的的 `ai_review` + `realtime_ai` 结论（2026-12-30 生成），以及 `heatmap.json`（一份完整热力图快照，`list_sig` 与当前 66 只清单一致）。
- 打开 App 后：热力图非 force 请求直接展示离线快照（`offline:true`）；AI 解读与实时 AI 结论先读离线种子（`offline:true, cached:true`，`stale` 标记种子是否过期/模型不一致）。
- 用户想生成新结论：网页版或设置里填自定义大模型接口（`base_url / model / api_key`，或「实时计算」独立通道），点探活「可用」后重算；**只会调用户自填的自定义接口，不回退任何内置通道**。
- **「实时计算（模型名）」按钮的行为**（2026-12-31 修复）：点它先读离线资料（`POST /api/realtime-ai {force:false}`）；若返回 `offline:true && stale:true`（离线资料跨日或模型切换后过期），**自动再发一次 `force:true` 用实时行情重算并请大模型更新**，状态显示「离线资料已过期，正在用实时行情重算并请大模型更新…」；未过期则直接秒回离线结论。请求进行中按钮禁用并有进度条，重复点击会 toast「实时计算进行中，请稍候…」；请求结束（含切股票/关弹窗导致的中途放弃）在 `finally` 里复位 `Q.rtBusy`，不再出现「按钮点了没反应」。旁边的「用大模型重新计算」始终走 `force:true`。
- **决策面板只有一块**：`#rtBody` 自上而下 = 七个指标实时交易与回测统计表 → 各版逐笔明细（`<details>`）→ 大模型结论；标题统一为「七个指标实时交易与回测统计 · 逐笔明细 · 大模型结论」。旧的 `#qbtBody` 第二块面板已删除，`renderQuoteBacktest()` 只转发 `renderRealtime()`；`/api/ai-review` 的结果暂存 `Q.aiRev` 后由同一块面板渲染（优先级：实时计算结论 → ai-review → loading 文案）。
- 离线落盘：`<数据根>/offline/ai_<code>.json`（含 `ai_review` / `realtime_ai` 两键）与 `heatmap.json`；只有成功且内容非空才写。`/api/offline/clear` 清空后，下次读取会重新从种子恢复或联网重抓（`_prepare_data` 在 serve 时已再 seed 一次）。

## 网页版（WKWebView 内嵌）

- 首页顶栏「网页版」按钮 → `.fullScreenCover` 全屏 `WebViewer`（`WebView.swift`）。
- 顶栏：关闭、`自选清单`（path=`/`）、`回测报告`（path=`/backtest`）、当前地址（如 `http://127.0.0.1:8765/`）、刷新。
- 页面内 `API_ORIGIN` 写死 8765，但 HTML 的 `bootstrap()` 会优先 probe 同源地址（`""`），所以即使引擎端口顺延到 8766，WKWebView 加载 `http://127.0.0.1:<实际端口>/` 后所有 `fetch("/api/...")` 自动走当前端口。
- 局域网：引擎监听 `0.0.0.0` 后，同一 Wi-Fi 的设备（含手机自带浏览器）直接开 `http://<本机局域网IP>:<端口>/` 即可，页面同源、无需改任何配置；加载的是 `engine/web/自选股全量清单_2026-12-28.html` 同款（2026-12-31 版，含合并面板与实时计算自动重算）。
- 未就绪显示「内嵌行情引擎启动中…」；启动失败显示「内嵌引擎启动失败：<原因>」+ 重试；页面加载失败显示错误 + 重试。`#if DEBUG` 下 `isInspectable = true`（可 Safari 远程调试）。
- 回测报告页通过 `fetch('/api/state')` 显示连接状态，同源可用。

## 桌面调试引擎（不经 Xcode）

```bash
cd NiRenYongChouMaFeng/iOS/engine
NICHOU_DATA_DIR=/tmp/nichou_dev python3 -m py_compile engine/*.py
NICHOU_DATA_DIR=/tmp/nichou_dev python3 -c "import engine,sys; sys.exit(engine.main(['--selftest']))"   # 自检
NICHOU_DATA_DIR=/tmp/nichou_dev python3 -c "import engine; print(engine.start_engine())"                # 前台起服务
```

`--selftest` 期望输出：`imports OK / store items=66 / daily seed csv=59 / indicator ... bars=421 / backtest versions=7 / chip days=300 bins=120 / margin ok latest=... / offline count=13 / datasource ok / settings ok / ai_review offline=True / html=True backtest_html=True`，末尾 `[selftest] PASS in ~5s`；网络项（heatmap/quote/kline）仅提示不 gate。

## 构建

```bash
cd NiRenYongChouMaFeng/iOS
xcodebuild -project NiChou.xcodeproj -scheme NiChou -configuration Release \
  -sdk iphoneos -destination 'generic/platform=iOS' \
  -derivedDataPath build CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
```

- 产物：`build/Build/Products/Release-iphoneos/NiChou.app`（47MB，arm64；含 Python.xcframework 真机 slice + 69 个扩展 framework + 标准库 + 引擎源码/种子/HTML）。
- 工程最低部署版本 iOS 16.0，仅 iPhone / iPad。需要 `SWIFT_OBJC_BRIDGING_HEADER = NiChou/NiChou-Bridging-Header.h`（Swift 才能看到 `PyRuntime.h` 的 `PyRuntimeStart/PyRuntimeLastError/PyRuntimeListenPort`）。
- `engine` 是 folder reference（`path = engine`），整个目录自动拷进 App 的 `engine/`；新增 `engine/web/`、`engine/engine/seed_data/`、`engine/engine/offline_seed/`、`ai.py` 等无需改 pbxproj。打包前建议清掉源目录 `engine/engine/__pycache__`（打包 `app` 时已清）。

### Python.xcframework 的 `.fwork` 机制（构建时由 `EmbedPython.sh` 处理）

- 标准库 → `Payload/NiChou.app/python/lib/python3.15/`（rsync 掉 test/idlelib/tkinter 等）；
- 每个扩展 `.so` → `Frameworks/<mod>.framework/<mod>` + `Info.plist`（模板 `Python.xcframework/build/iOS-dylib-Info-template.plist`，`plutil` 填 `CFBundleExecutable`/`CFBundleIdentifier`）+ `<mod>.origin`；原位置留 `<name>.so.fwork` 空占位。解释器启动时 `AppleFrameworkLoader` 读 `.fwork` 用 dlopen 加载；
- 有签名身份（`EXPANDED_CODE_SIGN_IDENTITY` 非空）时每个 framework 单独 `codesign -o runtime`；无身份（`CODE_SIGNING_ALLOWED=NO`）时跳过，留给用户自签。

### 桌面调试引擎（不经 Xcode）

```bash
cd NiRenYongChouMaFeng/iOS/engine
python3 -m py_compile engine/*.py
python3 -c "import engine,sys; sys.exit(engine.main(['--selftest']))"   # 自检：依赖/清单/热力图/行情/日K
python3 -c "import engine; print(engine.start_engine())"                # 前台起服务（8765 被占顺延）
```

可用 `NICHOU_DATA_DIR=/tmp/x` 指定数据目录（不污染本机 `~/Library/Application Support/nichou`）。

## 数据来源（旧版说明，保留）

修改设置里的服务器地址后，仍可改连电脑/局域网上的 `watchlist_server.py`；默认 `127.0.0.1:8765` 连 App 内嵌引擎。宿主 `watchlist_server.py` 同步默认监听 `0.0.0.0:8765`（`settings.json` 的 `server.host`，`--host` 可覆盖），同一 Wi-Fi 的设备用 `http://<电脑局域网IP>:8765/` 打开网页版；`/api/settings` 的 `runtime.lan_url` 与页面设置弹窗的「局域网访问」一行显示该地址。

## 打包 / 签名说明

- 桌面 `~/Desktop/NiChou-unsigned.ipa` 是**未签名**包（`Payload/NiChou.app`，arm64，约 11MB，含内嵌 Python 引擎）。未签名 IPA **不能直接安装到未越狱的 iPhone**。
- 真机安装需用自己的 Apple ID 签名：Xcode 打开 `NiChou.xcodeproj` → Signing & Capabilities 选 Team（免费个人账号 7 天有效期），或 Sideloadly / AltStore 注入证书重签。重签时注意 `Frameworks/*.framework` 也会被一并签名。
- 本机 `security find-identity` 无可用签名身份、无描述文件，所以这里只能产出未签名包。

## 目录

```
NiRenYongChouMaFeng/iOS/
├── NiChou.xcodeproj          # Xcode 工程
├── EmbedPython.sh            # 构建阶段：把 Python.xcframework 组装进 app（.fwork / framework / Info.plist）
├── Python.xcframework/       # beeware Python-Apple-support CPython 3.15（真机 + 模拟器切片）
├── engine/
│   ├── engine/               # 内嵌行情引擎（纯标准库；18 个 .py）
│   │   ├── __init__.py       # start_engine / last_listen / main
│   │   ├── constants.py  netutil.py  ths.py  tencent.py  eastmoney.py
│   │   ├── store.py  market.py  server.py  selftest.py
│   │   ├── analytics.py  chip_core.py  system_versions7_pool.py  ai.py
│   │   ├── margin.py  offline.py  settings.py  datasource.py
│   │   ├── seed_data/        # ths_watchlist.zip + 3 个两融 json
│   │   ├── offline_seed/     # ai_<code>.json ×7 + heatmap.json
│   │   └── seed_watchlist.json / watchlist.json
│   └── web/                  # 自选股全量清单_2026-12-28.html + 回测报告.html
├── NiChou/
│   ├── NiChouApp.swift       # 入口
│   ├── Models.swift          # 模型 + JSON 解码（兼容混合类型字段）
│   ├── API.swift             # ApiClient + 格式化
│   ├── AppModel.swift        # 连接状态、内嵌引擎生命周期、热力图加载、离线兜底
│   ├── TreeMap.swift         # 面积口径 + squarified 树图 + 命中测试
│   ├── HomeView.swift        # 主页：树图 Canvas + 手势 + 信息卡 + 状态条
│   ├── Sheets.swift          # 清单 / 行情详情（含K线）/ 说明 / 设置（含引擎状态）
│   ├── WebView.swift         # 网页版 WKWebView 全屏容器（自选清单 / 回测报告切换）
│   ├── PyEmbed/PyRuntime.h   # 内嵌 Python 启动接口（C 头）
│   ├── PyEmbed/PyRuntime.m   # Py_InitializeFromConfig + import engine + start_engine
│   ├── NiChou-Bridging-Header.h
│   ├── watchlist.json        # 内嵌 66 只自选（离线兜底）
│   ├── Info.plist
│   └── Assets.xcassets
└── build/                    # iphoneos Release 产物
```

## 已验证 / 未验证（如实说明）

- ✅ **2026-12-31 深夜（本轮 6）SP-1 战法参考资料完善 + 改名 + 四平台客户端**：HTML 292,003 → **293,156 B**，宿主 calibration 副本同步，iOS IPA **14,480,807 B**：
  1. **「二次启动·三破七入」模型特性对齐公开战法**：`IND_FEAT['SP-1']` 由 4 行扩为 7 行（核心逻辑破底翻 / 三破口径名义价+开盘位 / 七入确认量价 / 质量与形态首板二板优先·排除三连板提示 / 持有与止损 / 适用环境 / 核心风险），定位 tag 改「形态动量型 · 涨停破底翻二次启动」；`indRule('SP-1')` 买入文案补「非一字板、非涨停日」。引擎 `signals_sanpo` 可执行口径与此前保持一致（开盘价启动位、3 日破位、7 日放量阳线收回、≤涨停收盘×1.02、信号日最低价×0.95 止损），未因参考资料擅自改动历史回测信号。真机 DOM 验证点击第 7 个指标介绍区 7 行全部联动 ✓。
  2. **改名**：主页 `hmDate`、HTML `<title>`、iOS `HomeView.swift` 顶部栏、README 标题统一为「大模型热力图选股系统」。
  3. **桌面端新工程 `../desktop/`**：Electron + 内嵌 Python 引擎（`engine/` 自包含副本 5.3 MB），主进程启动 `engine/server.py` 并加载 `/`，与 iOS 共用同一套 HTML/引擎。实测启动后引擎在 8766 端口就绪（8765 被开发引擎占用时自动顺延）。
  4. **四平台产物（汇总于 `~/Desktop/NiChou-Clients/`）**：iOS `NiChou-iOS-unsigned.ipa` 14.5 MB；macOS `NiChou-1.0.0-mac-arm64.dmg` 130 MB（+ zip 114 MB，Apple Silicon 未签名）；Windows `NiChou-1.0.0-win-x64-portable.zip` 154 MB（免安装版，Mac 上以 `signAndEditExecutable=false` 构建故未写图标/元数据，Windows 上用 `npm run dist:win` 可出带图标 NSIS 安装包）；Linux `NiChou-1.0.0-linux-x86_64.AppImage` 122 MB；`NiChou-Desktop-Source.zip` 2.6 MB（自包含桌面工程源码，Windows/Linux 解压后 `npm install && npm run dist:win|dist:linux`）。
  5. **如实说明**：macOS/Windows 客户端二进制未做代码签名（本机无 Developer ID / Windows 证书），首次打开需系统允许；Linux `.deb` 在本机因 fpm/gtar xz 失败未产出，AppImage 已成功；桌面端需本机安装 Python 3（macOS/Linux `python3`，Windows `python`），可用 `NICHOU_PYTHON` 指定路径。

- ✅ **2026-12-31 深夜（本轮 5）模型特性介绍 + 主页涨幅排序 + 浮亏回撤统一 + 指数栏资金量**：用户截图 4 项反馈，HTML 282,763 → **292,003 B**，宿主 calibration 副本已同步：
  1. **模型指标下方特性介绍**：新增 `IND_FEAT` 常量（7 模型 × 定位 tag + 核心思想/持有逻辑/风险特征/适用场景 4 行）与 `indFeatHTML(v)`（动态拼 `indRule` 买卖条件，参数随标的自动变），挂进 `renderIndLegend` 在指标按钮行下方随当前选中指标联动。真机验证：588170 弹窗 V2-A ↔ V2-B 点击切换，介绍区同步更新 ✓。
  2. **主页按涨跌幅排列**：`hmBuildGroups` 组内 rows 按 pct 降序（无数据沉底、同 pct 按市值兜底），板块间按加权涨幅 wPct 降序；treemap 面积仍按市值 √ 压缩不变，只改排布顺序；图例补「排列=涨幅降序」。
  3. **最大浮亏 = 最大回撤口径统一**（用户指出两处数值不一致）：mdd 改为 **min(所有笔 mae)**，与逐笔明细「最大浮亏」列同源同值；删除 iOS sv7 整段逐日权益曲线旧口径（realized×close/成本 因峰值含前期盈利与单笔 MAE 必然不一致）；宿主 sv7 同步。注意 mae 已是百分数，return 不再 ×100。端到端对账 588170 七指标 **7/7 OK**：V2-A -25.84 / V2-B -10.52 / V4-1 -6.09 / V4-2 -0.84 / V4-3 -0.84 / MGR-1·SP-1 None（与逐笔列逐值一致）。
  4. **指数栏加入资金量**：引擎 `idx_rows` 加 amount（腾讯快照 37 位，万元→元），前端 `hmRenderIndexes` 每只指数后显金色成交额（如 上证指数 3610.97 +0.76% **6041.22亿**），上证+深证都取到时追加「**两市 1.31万亿**」合计；实测 6041/7053/3102/705 亿；直连模式 idxRows 同步带 amount；缺 amount 自动隐藏。CSS `.ix .amt` / `.br.amt-sum b` 金色。
  5. 验证：py_compile×3 PASS；selftest 10.2s PASS；无头单元 10 项全过（/tmp/unit_test7.mjs：IND_FEAT 完整性/indFeatHTML 渲染/hmBuildGroups 排序/hmRenderIndexes 资金量）；HTTP API mdd 对账 7/7；真机 DOM CUA 验证特性区渲染与联动。离线 heatmap.json 已带 amount 落盘；引擎重启加载新代码。
- ✅ **2026-12-31 深夜（本轮 4）按钮卡死 + 明细合并 + 盈亏比口径 + 主页自动刷新**：用户 4 项反馈一次修复，HTML 280,210 → **282,763 B**，宿主 calibration 副本已同步：
  1. **「实时计算」按钮失效（按钮1点不动、按钮2正常）**：根因是 `runRealtime` 的 `finally` 复位挂在 `seq === Q.seq && Q.open` 条件下——实时计算请求在弹窗关闭/切股票后才返回时不复位，`Q.rtBusy` 卡 true 且 `RT_STATE` 卡 run（旧 `rtBtnRender` run 态 `disabled=true`，点击静默失效）；按钮2 无 disabled 逻辑只会 toast，所以「还正常」。修复：① `rtBtnRender` run 态不再 disabled（保持可点，点击由开头 rtBusy 守卫 toast「实时计算进行中，请稍候…」）；② `finally` **无条件复位** `Q.rtBusy=false`（无论请求是否已被切股/关弹窗作废）；③ 无头验证复现老 bug 序列（点实时计算→请求挂起→切股票→旧请求返回）下 rtBusy 正确回 false、按钮回 idle。
  2. **逐笔明细并入指标行**：移除 `rtDetailsHTML()` 里 7 个独立 `<details>` 区（只留大模型结论），指标表行加 `bt-row`/`data-ver`/caret▶ + 点击展开行 `bt-detail`（colspan=10 内嵌该指标逐笔 mini 表，标题「XX 逐笔明细（共 N 笔，显示最近 N 笔）」）；事件委托绑 `#rtBody`，`Q.rtExpand` 存展开态（再点收起、切股票重置）。真机验证：点 V2-A 行 → 展开「冰点伏击·无止损 v0.1 逐笔明细（共 4 笔）」→ 再点收起 ✓。
  3. **盈亏比口径修正**：旧口径=总盈利/总亏损（profit factor，V2-B 显 26.2「离谱」、全赢显 --）；改为中文交易语境的**平均盈利/平均亏损**（iOS `summarize_v7`：`pf=round(avg_w/abs(avg_l),2)`；宿主 pandas 版同步 `w.ret.mean()/abs(l.ret.mean())`）。全赢 pf=None → 前端显 **∞**（`s.win===s.n` 判定）、全亏/无成交显 --；`ai.py` 新增 `_pf_txt()` 大模型文案 None 时区写「∞（全赢无亏损）」。修复后 588170：V2-B **6.55**（49.33/7.53，5 笔含实时笔）、V4-1 **2.85**、V2-A/V4-2/V4-3 **∞**。⚠️ 旧 `offline/ai_*.json` 快照是旧口径存档，已删除 11 个让引擎自动重算（force=false 首次访问即重算落盘）。
  4. **主页价格自动刷新**：旧逻辑引擎模式 `hmLoad()` 只读离线快照永不更新（「打开以后没有取得最新」的根因）。修复：① `bootstrap()` 成功后 `hmLoad(true)` 强制刷一次（绕过快照）+ `startHomePolling()`（引擎模式 60s / 直连 90s，`document.hidden`/`Q.open` 跳过）；② 服务端 `market.heatmap_for(force=True)` 加 **45s 节流**（窗口内回最近抓取副本 + `throttled:true`，防多端轮询打爆腾讯）。实测时间戳递进 22:42:37（旧快照）→ 23:00:08（打开页面强制刷）→ 23:01:09（60s 轮询自触发）✓。
  5. 验证：HTML 内联 JS node --check PASS；py_compile 3 文件 PASS；selftest PASS 10.1s（heatmap 65/66 priced）；无头单元 17 项断言全过（按钮状态机/runRealtime finally 复位/行展开模板/pf ∞ 与 6.55）；真实浏览器（WorkBuddy Browser + 引擎 8765 深链 ?code=588170）端到端：实时计算完整执行（12.97s 大模型结论刷新，无卡死）、行展开/收起、盈亏比 6.55/2.85 出现在大模型结论。Release `** BUILD SUCCEEDED **` → IPA 重打 **14,438,085 B**，`unzip -p` 核验 HTML（rtExpand/bt-row/startHomePolling/caret）与 sv7/ai/market 四文件全命中。
- ✅ **2026-12-31 晚（本轮 3）最大回撤口径修复**：用户截图反馈「最大回撤 0% 是不对的」（588170 七指标表 5 行 0.00%）→ 两类根因都修：
  1. **0 笔交易伪 0.00%**：`summarize_v7` 空 trades 时 `mdd=None`（前端 btPct(null)="—"、btCls(null)=flat），不再显示 0.00%。
  2. **只按成交时点算回撤**：旧口径权益曲线只在每笔成交时跳变，V2-A 三笔全赢 → 回撤 0；但其中 2026-10-22 入场那笔持仓期间账面最深 -25.84%（MAE 证实）。修复后 `summarize_v7(trades, d, p)` 构建**逐日权益曲线**（空仓段平坦、持仓段每日 `realized×close/入场成本` 浮动、出场日按 ret 结转），持仓期间深跌计入回撤。`_pack` 逐笔新增内部字段 `_e/_x/_ep_cost`（不进前端/离线快照）；过程中自查修正兜底分支 mdd 双重 ×100 bug（旧兜底口径会显 -753% 这类错值）。
  3. 修复后 588170：V2-A **-24.81%**（原 0.00）/ V2-B **-20.03%**（原 -7.53）/ V4-1 **-12.80%**（原 -6.08）/ V4-2 **-10.45%**（原 0.00）/ V4-3 **-10.45%**（原 0.00）/ MGR-1、SP-1 **--**（原 0.00%）。回归 513290/159529/512480 逐日口径 ≥ 逐笔口径绝对值；离线验证构造数据 -20.0% 与手算一致；selftest PASS 4.4s；UI 端到端（点实时计算）回撤列全对、无 pageerror。
  4. 同步：宿主 `09_交易系统/code/system_versions7_pool.py`（备份 .bak_20261231_mdd）与 calibration HTML 副本（280,210 B）；Release 11.2s SUCCEEDED → IPA 重打 **14,436,272 B**（.app 内 sv7 含 `_ep_cost`、HTML 含新 btCls 均核验）。⚠️ 离线快照 `offline/ai_*.json` 里的回测统计是旧口径存档，点「用大模型重新计算」或跨日自动重算后刷新。
- ✅ **2026-12-31 深夜（本轮 2）网页版「直连公网行情」模式**：用户反馈手机上打开页面只看到 127.0.0.1 服务器地址无法使用 → 新增 DIRECT 模式（`自选股全量清单_2026-12-28.html` 247,124 → **280,153 B**），HTML 从 247,124 B → **280,153 B**，宿主 `倪仁勇筹码峰跟庄体系资料库/09_交易系统/calibration/` 副本已同步：
  1. **可行性实测**：腾讯 `qt.gtimg.cn`（批量快照 GBK）、`web.ifzq.gtimg.cn`（日K/分时）响应带 `Access-Control-Allow-Origin:*` ✅；东财 `push2ex`（涨跌家数）CORS ✅、`push2his`（板块）JSONP ✅；**同花顺 `d.10jqka.com.cn` 403+无 CORS，浏览器无法直连** ❌ → 直连数据源定为「腾讯（主）+ 东财（板块/涨跌家数）」。
  2. **实现**：`getJSON()` 统一拦截 `/api/*` 路由到直连实现（`directQqBatch`/`directKline`/`directIntraday`/`directBkQuote`/`directQuote`/`directHeatmap`/`directLookup`/`directUnsupported`）；`bootstrap()` 探测引擎失败 → `DIRECT=true` 走直连，清单用内嵌 66 只种子 + localStorage（`wl_direct_items_v1`）；`hmLoad` 守卫修正（`!DIRECT && (!online || API_BASE===null)` 才回退灰格）；自选增删、行情弹窗、热力图、数据源/设置面板均有直连分支与说明文案；`fetchIndicator`/`fetchChip`/`fetchQuoteBacktest` DIRECT 早退并显示「需要本地引擎计算」；直连禁用自动轮询（手动刷新）。
  3. **关键坑**：① `ifzq.gtimg.cn` 对高频浏览器请求触发腾讯 WAF 501 拦截页 → 改走 `web.ifzq.gtimg.cn`，且 `fqkline/get` 端点也被 WAF 长期拦截（连续 40 次触发后即使冷却 4 分钟不解）→ `directKline` 实现**双端点回退**（fqkline 失败自动切 `kline/kline` 不复权端点，行格式一致，涨跌幅不受影响）；② 热力图 3 日涨幅一次并发 40 个日K请求会触发限流 → 改分批每批 6 个；③ 本机 TUN 代理（fake-IP 198.18.x DNS）间歇性拦截 `push2*` 东财域名——仅本机环境问题，手机浏览器不受影响。
  4. **验证（引擎停止 + 无头 Chrome file:// 打开）**：DIRECT=true、connPill「直连公网行情」、66 只热力图 63 只有价、4 指数条（上证 3610.97）、涨跌家数 4644/645、3 日涨幅覆盖 41/40 只；行情弹窗 quote 1.992 + 分时 267 点 + 日K 140 根（qq）；指标/筹码/实时计算显示「直连模式无XX（需要本地引擎计算）」；设置/数据源面板显示直连说明且不可改；无 pageerror。880471 银行 / 880472 光通信板块直连在本机因 TUN 拦东财未取到（手机上正常）；588799 腾讯+东财均无行情（该代码本身查不到，missing 标记正确）。
  5. **引擎模式回归**（引擎 serve 页面 + LAN `http://192.168.2.245:8765/` iPhone 尺寸模拟）：DIRECT=false、指标 ok、筹码加载、THS 数据源、65 只有价——完全不变。⚠️ `file://` 直开页面时引擎的 CORS 头未开启（`cors_origins` 为空），即使引擎运行也会走直连——这是预期行为（App 内与 LAN 访问都是引擎同源 serve，不受影响）。
  6. Release `** BUILD SUCCEEDED **`（13.3s），`.app` 内 HTML 280,153 B 与源 `cmp` 一致；IPA 重打 **14,435,103 B**，`unzip -p` 核验含 `directHeatmap`/`直连公网行情`/`web.ifzq` 共 12 处命中。
- ✅ **2026-12-31 深夜（本轮 1）网页版 iPhone 画幅适配**：`自选股全量清单_2026-12-28.html` 从 226,790 B → **247,124 B**（单文件，~15KB 全为新增 CSS/JS），宿主 `倪仁勇筹码峰跟庄体系资料库/09_交易系统/calibration/` 副本已同步：
  1. **视口与安全区**：`viewport-fit=cover`、`theme-color=#0b0d0c`、`apple-mobile-web-app-capable`、`black-translucent` 状态栏；`env(safe-area-inset-*)` 应用到 `.wrap` 内边距、弹窗 padding、`.toast` 底部、`height:100vh→100dvh`（Safari 地址栏收起/展开自适应）。
  2. **断点体系（新写 4 段，放在 `</style>` 前）**：`@media (max-width:560px)` 主规则 → `(max-width:400px)` 行情格 5 列 + `.qv` 允许折行（`white-space:normal;overflow-wrap:anywhere`，解决 390 宽下「市值/市盈」等长值 `95>62` 被省略号截断） → `(max-width:360px)` 小屏字号 → `(max-height:500px) and (max-width:900px)` iPhone 横屏（弹窗退化成卡片、`.mhead` 静态、`qbig 34px`）。`--tbl-min` 在 ≤560 直接 0，列表表格改 `min-width:760px` 横向滚动（名称列不再被压扁）。
  3. **弹窗全屏抽屉化（≤560）**：`.mask{align-items:stretch;padding:0}`、`.modal{width:100%;min-height:100%;border:0;border-radius:0;padding:calc(10px + safe-top) 12px calc(22px + safe-bottom)}`；`.mhead` sticky 顶栏（`top:0;z-index:6`）、`.xbtn 36×36`；`.qbig 44px`、`.qdelta 17px`、`.qtabs`/`.chips`/`.hm-legend` 横向滚动不换行；设置弹窗 `.setgrid2` 单列、`.setrow>label flex:1 1 100%`、输入框 100%；清单抽屉 `#drawer` 全屏；详情内 `qbttable` 640px / `bttable.mini` 560px 各自在 `.bt-scroll`/`.trades` 内横向滚动。
  4. **热力图触屏手势（新 `hmInitTouch()`，`TOUCH_UI` 常量做功能门控）**：单指点按方格 → 信息卡（`hmPlaceTip` 夹在视口内，卡片底部提示「再点一次方格进入行情 / 轻点信息卡收起 · 双指捏合缩放 · 单指拖动平移」）+ `.hm-tile.on` 高亮（触屏无 hover，用 brightness+outline 替代）；320ms 内同格再点 → `openQuote(code)`；双指捏合 → 以两指中点缩放（1..14）；单指拖动 → 平移并 `hmClampPan`；点空白 → 清 tip + 复原视图；另有 `dblclick` 空白复原。`pointerdown` 时记 `drag.t/code`（iOS 的 `pointerup` target 是 `hm-scroll` 不是 tile）、**不监听 `pointerleave`**（iOS 触摸时会给子元素/容器派发 pointerleave，会把点按误判成抬手）；桌面 `mousemove` 悬停逻辑在 coarse/touch 指针下直接 return，桌面行为不变。`resize` 改 120ms 防抖 + 尺寸未变不重绘，新增 `orientation: portrait` 变化 350ms 后 `hmRenderAll()`。全局 `pointerdown` 对按钮/方格 `navigator.vibrate(8)` 轻震（支持才调）。
  5. **验证（无头 Chrome + iPhone 18 模拟 context：viewport 390×844/3x/is_mobile/has_touch/iPhone UA）**：`docSW=390=docCW`（首页、行情全屏、设置全屏、抽屉均无横向溢出）；首页 `.hm-top h=59`、`#hmTitle y=70`、`#hmScroll y=223 h=580`、`.hm-foot bottom=840`；触摸手势：单点 tip 显示（x136 y337 w248 h241）+ `on=1`、点空白复原 `zoom=1`、双指 pinch `zoom=2.2`、单指 pan `tx -200→-288 / ty -200→-244`、同格双击 140ms 打开行情 `Q.row.代码=588170/688825`；行情弹窗 `.qgrid 5列`、`#qBT` 表 746px 在 364px 容器横滚（预期设计）、`#rtBody` `.dec-h` 折行、details=7、`.bt-ai` 364×112；设置 `.setgrid2:344px` 单列、mask scrollHeight 1792；320×568 / 360×640 / 375×667 亦 `docSW==vw`；390 下 `clipped: []`（最后一次复测，`bad` 只剩 `qbttable:13-759` 这类设计内横向滚动）；无 console/pageerror。
  6. **桌面 1440×900 回归**：`docSW=docCW=1440`、`#hmScroll{14,174,1412,691}`、tiles 66、`TOUCH_UI=false`、`.lg-hint` 桌面文案、`.qmodal w980 x230 h2094`、`#qGrid` 8 列、`mheadPos=static`、mask padding `18px 14px`、`.drawer-panel w620 x820`、`tblW 782`、`.setmodal w760`、`.setgrid2: 342px 342px` —— 与适配前一致。
  7. 真机 Release `** BUILD SUCCEEDED **`（7.9s），`.app/engine/web/自选股全量清单…html` 247,124 B 与源文件 `cmp` 一致；IPA 重打 **14,426,041 B**（清 `__pycache__`），`unzip -p` 内 HTML 含 `hmInitTouch`/`viewport-fit=cover` 共 3 处命中。⚠️ 真机 Safari 的 100dvh/安全区/捏合缩放仍待实机确认（桌面 Chrome 模拟已覆盖逻辑）。
- ✅ **2026-12-31 下午（上一轮）桌面无头 Chrome 端到端 + 真机构建实测**：
  1. 实时计算按钮：模型名配置下按钮文本 `实时计算（deepseek-v4.1-flash-1017）`；点按钮 → 中间态 `state=run` 文案「离线资料已过期，正在用实时行情重算并请大模型更新…」→ 结束 `state=done, offline=false, ai_error=false, 耗时 17.67s`（真实调大模型成功并更新 `offline/ai_588170.json`）；同日再点秒回 `offline:true, stale:false`；`用大模型重新计算` 同样能结束并复位；`Q.rtBusy=true` 时点按钮 toast「实时计算进行中，请稍候…」。
  2. 面板合并：`#qbtBody` 不存在；`#rtBody` 内 `.dec-h` 只 1 个、`details`=7、`.bt-ai` 存在、`#rtTitle` = 「七个指标实时交易与回测统计 · 逐笔明细 · 大模型结论」；无 console/pageerror。
  3. 局域网：内嵌引擎 `start_engine()` 默认 `0.0.0.0`，`lsof` 显示 `TCP *:8765 (LISTEN)`；`/api/settings` runtime = `{host:'0.0.0.0', url:'http://192.168.2.245:8765/', lan_ip:'192.168.2.245', lan_url:'http://192.168.2.245:8765/'}`；`curl http://192.168.2.245:8765/api/info` 200、`/` 200（226790 B）、`/api/state` 200、loopback 200；无头 Chrome 打开 `http://192.168.2.245:8765/?code=588170`：同源 `apiBase=""`、online、open、details=7；宿主 `watchlist_server.py --no-open --port 8901` 同样 `*:8901 LISTEN` + LAN 200。
  4. `--selftest` PASS in 5.1s；真机 Release `** BUILD SUCCEEDED **`（`.app` 内 `lanURL` 8 次、中文串 1 次、Info.plist 新文案生效）；IPA 重打 14,420,463 B。
  5. ⚠️ 本轮未重跑模拟器端到端（只改了 Swift 少量新增代码 lanURL 读取与 Info.plist 文案，`probeLocalEngine` 仍 probe `127.0.0.1` 与 `0.0.0.0` 监听兼容，macOS 上回环访问 0.0.0.0 监听已实测 200）。
- ✅ **2026-12-31 模拟器（iPhone 18 Pro / iOS 27.3）端到端实测通过**：把 `build-sim` 版装进模拟器启动，App 内嵌 Python 3.15 引擎真正跑起来了 → `stage.txt` = `内嵌引擎已就绪，端口 8765`，首页 OCR 显示「● 内嵌引擎已就绪•腾讯行情＋同花顺」+ 指数条 + 66 只热力图；宿主 curl 模拟器内引擎全部通过（`/` 224675B、`/backtest` 1057481B、`/api/state` 66 项、`/api/heatmap` 离线 66 项、`/api/indicator` 421 bars、`/api/backtest` 7 版、`/api/chip` 300 天 120 格、`/api/margin` 245.612/3390、`/api/ai-review` 与 `/api/realtime-ai` 离线种子、`/api/quote`、`/api/kline` 140 根）。模拟器数据根内 `ths_watchlist` 59 个 CSV、`offline` 8 个 json 均正确解压/落盘。
- 🔧 2026-12-31 模拟器实测发现并修复 3 个真 bug（均影响真机）：
  1. **`PyRuntime.m` 用 `PyObject_Call(fn, NULL, NULL)` 在 CPython 3.15 iOS 上段错误 SIGSEGV**（`start_engine` 调用阶段）。改 `PyObject_CallNoArgs(fn)` 后不再崩。
  2. **GIL 未释放 → 引擎后台线程永远拿不到 GIL**：`start_engine(wait=False)` 返回后，调用线程（Swift `Task.detached`）仍持有 GIL 且不再触碰 Python API，导致 `_run_httpd` 线程不跑：端口 LISTEN 但 HTTP 无响应，Swift 探测 10s 超时「内嵌引擎启动失败：超时」。修复：`PyRuntimeStart` 成功后 `g_saved_tstate = PyEval_SaveThread()` 释放 GIL（此后本线程只读 C 缓冲，不再调 Python API）。
  3. **`AppModel.base` 端口插值成 `8765.0`**：`savedPort` 是 `@AppStorage` 的 `Double`，`"http://\(savedHost):\(savedPort)"` 变 `http://127.0.0.1:8765.0` → URL 非法 → `/api/state` 报 `notConnected` → 首页显示「内嵌行情引擎未就绪」+ 离线灰格。修复：`Int(savedPort)`。另在 `bootstrap` 的 catch 里写 `CrashLog.stage("bootstrap /api/state 失败：…")` 便于真机诊断。
  4. **`EmbedPython.sh` 平台名判断**：Xcode 传 `EFFECTIVE_PLATFORM_NAME = -iphonesimulator`（带前导短横），旧判断 `= "iphonesimulator"` 不匹配 → 模拟器构建误走真机 `.fwork`/`Frameworks` 分支（模拟器上 dlopen 失败/崩溃）。修复：`PLATFORM="${PLATFORM#-}"` 后再判断；模拟器分支现在产出 68 个 `.so` 到 `lib-dynload`、`Frameworks` 只剩 `Python.framework`。
- ✅ 2026-12-31 引擎桌面全量验证：`NICHOU_DATA_DIR=/tmp/... python3 -m py_compile engine/*.py` 通过；`--selftest` **PASS in 4.8s**（imports OK、items=66、daily seed csv=59、indicator 588170 bars=421、backtest 7 版、chip days=300 bins=120、margin ok latest=2026-12-29 245.612 count=3390、offline count=13、datasource ok、settings ok、ai_review offline=True、html=True backtest_html=True；网络项 heatmap 65/66 priced、quote ok、kline 140 bars）。
- ✅ 2026-12-31 HTTP 全路由 curl 实测（`engine.start_engine(port=8876, wait=False)`）：`/` 200 224675B、`/backtest` 200 1057481B、`/api/state`（items=66 + offline count 13）、`/api/offline`、`/api/offline/item?code=588170`、`/api/heatmap` 离线分支 `offline:true` 66 项、`/api/heatmap` 在 clear 后联网抓取 65/66 有价、`/api/lookup`、`/api/datasource`(GET/POST/test)、`/api/settings`(GET/POST)、`/api/settings/test`（空草稿→`ok:false 未填写大模型接口地址`；`realtime:true` 空草稿→probe 未填全）、`/api/quote`、`/api/intraday`、`/api/kline`、`/api/indicator`、`/api/chip`、`/api/realtime`、`/api/backtest`(GET+POST)、`/api/margin`、`/api/margin/collateral`、`/api/items`(GET/POST/DELETE，非法 code 400、不存在 404)、`/api/info`(engine=nichou-embedded)、`/api/export.csv`(200 3951B)、`/api/ai-review`(POST 离线 ok len=962)、`/api/realtime-ai`(POST 离线 content 435 / bt_content 488)、`/api/offline/refresh`(缺 code kind=ai_review→400 `重算大模型结论需要 6 位标的代码`)、`/api/offline/clear`(count→0，之后 heatmap 走网络)、404、OPTIONS 204、默认无 CORS 头，全部符合预期。
- ✅ `xcodebuild` 模拟器 Release（13s）与真机 Release（9s）均 `BUILD SUCCEEDED`；`.app` 内 `engine/engine/*.py` 18 个、`engine/web/` 2 份 HTML、`seed_data/` 4 项、`offline_seed/` 8 个、`Frameworks/zlib.framework`、`python/lib/python3.15`（12M）、69 个 framework（含 Info.plist）齐全；未签名 IPA `~/Desktop/NiChou-unsigned.ipa` 14.4MB（`Payload/NiChou.app`，arm64，已清 `__pycache__`）。
- ✅ 此前（2026-12-30）已验证：同一套 `PyConfig` 初始化流程在 macOS 上用真实 CPython 3.15 跑通 `_thread / zlib / _socket / _ssl / sqlite3 / socket / ssl / http.server / urllib.request` 导入（注意不能设 `use_system_logger=1`，否则 stdout 丢失且 `PyRun_SimpleString` 返回 -1）。
- 🔧 2026-12-30 真机闪退修复（用户反馈后排查）：① `EmbedPython.sh` 真机分支的 `else` 被误粘到上一行 `echo` 尾部导致整段真机框架安装被跳过（上一版 app 内**没有 68 个 framework / `.fwork`**）——已修；② 真机 slice 专属 `_sysconfigdata__ios_arm64-iphoneos.py` 等 3 个文件此前没拷进 app——已补（先拷共享 `lib/python3.15`，再拷 `ios-arm64/lib-arm64/python3.15`）；③ `PyRuntime.m` 显式给 `cfg.program_name`、`PyConfig_SetBytesArgv` 设 argv[0]、`install_signal_handlers=0`；④ `engine.__init__.start_engine` / `server._run_httpd` 线程异常保护（异常不再触发 Py_FatalError abort）；⑤ 启动各阶段加 `NSLog(@"[PyRuntime] …")` 诊断；⑥ `.fwork` 内容改为与官方 `utils.sh` 一致的 `Frameworks/<mod>.framework/<mod>`，`<mod>.origin` 也改为官方相对路径。
- ⚠️ 本机无 iOS 模拟器运行时（`xcrun simctl list runtimes` 为空）、无签名身份，**内嵌 Python 在 iPhone 真机上的实际启动（dlopen `.fwork` framework、端口监听、联网抓行情）、WKWebView 加载网页版、离线种子展示尚未实机验证**——需你签名安装后在真机确认；首次启动若失败，顶部状态条会显示「内嵌引擎启动失败：具体错误」，设置页「引擎状态」也会显示原因；也可用 Mac 的「控制台.app」/ `idevicesyslog` 看 `[PyRuntime]` 开头的日志（`res=…` / `pyHome exists=1` / `ERROR: …`）定位卡在哪一步。
- ⚠️ 已知限制：大模型接口不内置默认 Key，AI 解读在未配置时返回 `ok:false` 提示（离线种子结论可正常展示）；`system_versions7_pool._roll` 增量均值版与 pandas 在 `('515880','V4-1')` i=277 差 1 处 ULP 边界（已接受）；`/api/kline` 不再解析 `limit` 查询参数（按 `server_cfg()["kline_limit"]` 裁剪）；`/api/heatmap` 非 force 一律读离线（无 20 秒内存缓存命中分支）；`settings_view().runtime.restart_required` 因 Swift 端 `start_engine()` 不传 host/port、`SERVER_STATE.port` 可能为顺延端口而显示 `true`（与 Mac 行为一致）；`market.quote_for`/`kline_for` 的 `source` 参数被忽略（iOS 只有 ths 通道 + 腾讯回退），响应 `src`/`source` 回传实际来源；`/api/margin/collateral?code=588170` 返回 `row:null`（附 note 提示以券商名单为准，官方数据现状）。
- 服务端 `880670 光通信` 无同花顺行情，是灰格「—」，与网页版一致。
- App 内 `880472 证券` 偶尔缺（腾讯/同花顺该代码当次无返回），与 Mac 版同源同逻辑；引擎有缓存与回退，刷新即可恢复。

## 真机日志怎么拿 / 闪退诊断（2026-12-30 加）

- **无电脑也能看**：App 每次启动会在 `Application Support/nichou/stage.txt` 写阶段快照、装崩溃信号处理器（写 `crash.txt`）。若上次异常退出，进 App → 设置 → 「上次运行（崩溃诊断）」一栏会显示「上次异常退出（崩溃 / 被系统杀）+ 崩溃信号 + 最后阶段」。把这段文字截图即可定位卡在哪一步（PyConfig 配置 / PyInitializeFromConfig / import engine / start_engine / 引擎就绪）。
- **连电脑时**：
  - 已安装 `pymobiledevice3` 时：`pymobiledevice3 syslog live | grep -i nichou`（USB 连接、信任电脑后）。
  - 「控制台.app」→ 左侧选 iPhone → 搜索框 `PyRuntime` 或 `nichou`。
  - Xcode → Window → Devices and Simulators → Open Console。
  - 系统崩溃报告：iPhone 设置 → 隐私与安全性 → 分析与改进 → 分析数据，搜 `NiChou`。
- **闪退第一嫌疑仍是签名**：ipa 是未签名的（`codesign -dv` 报 `not signed at all`）。自签工具必须重签**所有** `Frameworks/*.framework`（69 个），只签主二进制会被 iOS 在 dlopen 时杀掉，表现就是秒闪退、无 Python 日志。
