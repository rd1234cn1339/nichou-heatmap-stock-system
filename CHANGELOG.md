# Changelog

本项目版本遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [1.0.4] - 2027-01-02

界面按 Apple Human Interface Guidelines（Apple HIG）全面改版，**DOM 结构与交互逻辑零改动**，仅调整样式与配色。

### 界面（UI）

- **语义化设计令牌**：原先约 130 个硬编码十六进制色值统一迁移为 `--a-*` 语义变量（`--a-bg` / `--a-bg-cell` / `--a-label` / `--a-label-2` / `--a-sep` / `--a-accent` / `--a-accent-text` / `--a-red` / `--a-green` 等），并保留旧变量名兼容。
- **浅色 / 深色双主题**：新增整套 `@media (prefers-color-scheme: dark)` 令牌（`#000` 分组底、`#1c1c1e` 卡片、系统红绿 `#ff453a` / `#30d158`），全部跟随系统外观自动切换；应用内不提供明暗开关。
- **Apple 风格组件层**：SF / 苹方系统字体栈；`:focus-visible` 3px 焦点环；分段控件（9px 圆角、2px 轨道，用于「日线图 / 分时图」与周期 / 大小切换）；22px 分组卡片、18px 弹窗圆角；填充式表单控件；胶囊 toast；悬停信息卡改为深色 popover；主按钮蓝底（`#0071ec`）与 tinted 次按钮。
- **热力图主页**：常暗底色修正为 Apple 深色语义色（`#000` / `#1c1c1e` / 系统红绿），标题去掉金色渐变改用系统标题字重，顶部工具栏改为毛玻璃材质（`backdrop-filter: blur(24px) saturate(180%)`，`prefers-reduced-transparency` 时回落实色），热力图方块改为 3px 圆角、去描边（面积与涨跌颜色逻辑不变）。
- **图表画布主题化**：日线图 / 分时图 canvas 内写死的底色、栅格、坐标轴与 ▲买 / ▼卖 标记颜色改由 CSS 变量 `--chart-*` 读取，随浅 / 深色主题自适应；JS 调色板（`C` / `CHIP_C` / `IND_COLORS` / `IND_SELL`）改为读取 `getComputedStyle` 的 getter。
- **无障碍**：正文 15px；触屏 / 窄屏命中区提升到 44px；响应 `prefers-reduced-motion`（关闭动画）、`prefers-reduced-transparency`、`prefers-contrast: more`（提高次级文字与分隔线对比度）；次级文字对比度按 4.5:1 校核。
- **窄屏（≤560px）**：行情弹窗全屏贴边；8 格行情自选 5 列紧凑网格；图表标签恢复横向分段、说明文字独占一行、操作按钮自然换行（修复原窄屏下 `.qtabs` 内容被压成竖排的问题）；弹窗内边距不再被矮屏规则覆盖。

### 打包与版本

- 全平台客户端版本号升至 `1.0.4`（iOS `CFBundleVersion` 5）：桌面 `package.json` / `package-lock.json`、引擎 `__version__`、iOS `Info.plist` 与 Xcode 工程、页面内联 `APP_VER`；技能包 `version` 同步 `1.0.4`。

## [1.0.3] - 2027-01-01

修复「行情页只有『用大模型重新计算』稳定生效，『实时计算（模型名）』不一定有效」。

### 修复

- **根因**：`/api/realtime-ai` 在 `force=false` 时若离线文件 `offline/ai_<code>.json` 存在且「未判过期」就原样回传，不按最新报价重算七个指标交易，也不更新大模型结论；而过期判定只看日 K 文件 mtime、保存日期与模型名，盘中价格/成交变化一律不触发。且落盘时 `sig_src.model` 恒为空（取自 `{"realtime": r}` 取不到模型名），换模型也不会判过期。表现为同日重复点「实时计算」没有反应，只有强制重算才更新。
- **服务端 `realtime_ai_for` 语义重写**：`force` 与否都**总是**先按当前最新行情重算七个指标交易 / 逐笔 / 实时回测（返回 `recomputed: true`、`offline: false`，耗时约 0.3–2s）；`force=false` 时仅当离线大模型结论的输入事实签名 `ai_sig`（交易日、K 线根数、当前模型、冰点三态、各指标成交笔数 / 持仓 / 最近一笔日期价格原因）与本轮重算完全一致才沿用（`ai_reused: true`、附 `ai_saved_at`），否则自动调用大模型更新并落盘；`force=true` 无条件调用大模型。
- **模型调用失败兜底**：不覆盖离线文件；若离线有上次成功结论则沿用，并在 `ai_error` 中返回错误供前端提示（`ai_reused: true`）。
- **前端标签与状态行**：完成态区分「实时重算 · 大模型结论沿用」与「实时重算 · 大模型已更新」；失败沿用显示「（模型调用失败，已沿用上次结论）」；状态行显示重算耗时 `重算 X s` 与大模型耗时 `大模型 Y s`（或沿用结论的生成时间）；结论区标注沿用来源时间。

### 打包与版本

- **全平台客户端版本号统一为 `1.0.3`**（此前随 v1.0.1 / v1.0.2 / v1.0.3 多次重新打包时，各端版本号一直停留在 `1.0.0`）：桌面端 `desktop/package.json` → `1.0.3`（安装包文件名随之变为 `NiChou-1.0.3-*`，macOS Info.plist 同步为 `1.0.3`）；iOS `Info.plist` 的 `CFBundleShortVersionString` → `1.0.3`、`CFBundleVersion` → `4`，Xcode 工程 `MARKETING_VERSION` / `CURRENT_PROJECT_VERSION` 同步；引擎 `__version__` → `1.0.3`，`/api/info` 的 `version` 改为返回该值（另保留 `api_version: "2.0.0"`）；页面「设置 → 关于」新增「版本」区显示客户端版本与引擎版本。
- **防再次漂移**：新增 `scripts/bump_version.sh <版本> [build]` 一条命令同步所有位置；`scripts/release_check.sh` 增加第 4 步版本一致性校验（CHANGELOG 顶部 / `package.json` / `package-lock.json` / 两处引擎 `__version__` / iOS `Info.plist` / Xcode `MARKETING_VERSION` / 两处页面 `APP_VER` 必须全部相等）。

## [1.0.2] - 2027-01-01

修复「K 线图上的买入/卖出点与大模型算出来的每笔交易对不上」。

### 修复

- **日线图只加载最近 140 根**：`/api/kline` 默认被裁到 140 根，即使点「全部」也只能看到最近 140 根；而策略回测/实时计算用的是本地全周期日K（562500 为 1212 根）。导致大模型逐笔明细里的 4 笔交易（2022-04-07 / 2025-03-26 / 2025-10-17 / 2026-06-12）在图上只出现最近 1 个买点。新增 `/api/kline?all=1`，直接取与回测同源的全周期日K（本地 daily CSV + 当日实时 bar），K 线根数、日期、价格与逐笔成交 100% 同一序列。
- **窗口比持仓跨度短时自动放大**：首次打开弹窗若所选窗口（默认 120 日）内一个 ▲/▼ 都没有（最近一笔持仓 135 根 > 120 根），自动放大到能覆盖「最近一笔入场→最新」的最小档位（60/120/250/全部）；手动选 60日/120日 后不会被反复改回。
- **状态行口径透明**：同时显示「本窗口可见 ▲买/▼卖」与「全部历史 N 笔（▲买/▼卖·持仓中）」，窗口外还有几笔、去哪里看都写明。
- **逐笔明细「图上定位」**：每一行都可点击（或点行尾「图上定位」按钮），日线图自动滚到该笔交易并保证 ▲买 / ▼卖 / 持仓红条同时可见；持仓跨度超过当前窗口时自动放大到能装下整笔的档位。
- 图内「近 N 根 / 全部 N 根」标注随所选周期切换（此前全部也写成「近」）。

## [1.0.1] - 2027-01-01

恢复并更新全部四端客户端（iOS / macOS / Windows / Linux），修复 iOS 内嵌引擎在真机上的启动失败与实时信号同步问题。

### 修复

- **iOS 内嵌引擎「failed to read thread state」**：CPython 3.15 在未 `Py_FinalizeEx()` 的情况下被 Swift 重复调用 `Py_InitializeFromConfig`，进入 `pyinit_core_reconfigure` 后读不到当前线程状态，且覆盖首次真实错误。改为专用常驻 `nichou-python` NSThread 承载全部 Python C API；一个进程内 `Py_InitializeFromConfig` 最多调用一次，重试只在同线程恢复已有 GIL；首次错误保留并追加落盘 `py_runtime.log`。
- **iOS 后台回收误报崩溃**：新增 `background.flag` 区分「进入后台后被系统回收（iOS 正常生命周期）」与真正崩溃信号；设置页「上次运行（崩溃诊断）」同时展示 Python 日志尾部。
- **本地网络权限拒绝导致引擎起不来**：`engine/server.py` 的 `0.0.0.0` 绑定失败时自动回退 `127.0.0.1`，保证 App 内引擎可用（仅局域网访问不可用）。
- **实时计算后 K 线买卖信号与决策面板不同步**：引入 `Q.indRealtime` 实时态锁与单一真源，旧 `/api/indicator`、`/api/backtest` 在途请求不得回退实时信号；今日实时 bar 幂等合并进 K 线。

## [1.0.0] - 2027-01-01

首个 GitHub 标准发布版本（macOS / Windows / Linux 三桌面端，含内嵌引擎）。iOS 端因存在待修复问题暂未随本版发布。

### 新增

- **模型特性介绍区**：行情弹窗指标按钮下方展示当前模型定位、买卖条件、核心思想、持有逻辑、风险特征、适用场景；点击指标按钮实时联动。SP-1 按公开战法「二次启动·三破七入」扩展为 7 行完整说明。
- **首页指数资金条**：上证 / 深证成指 / 创业板指 / 科创50 各自成交额 + 两市合计成交额 + 涨跌家数。
- **主页自动刷新**：打开页面强制刷新一次，引擎模式每 60 秒、直连模式每 90 秒轮询；服务端 45 秒节流。
- **主页按涨幅排序**：热力图组内个股按当日涨幅降序、板块按加权涨幅降序。
- **逐笔明细合并**：点击指标表行展开/收起内嵌 mini 逐笔表，移除独立折叠区。
- **三平台桌面客户端**：macOS dmg、Windows 免安装版、Linux AppImage；Electron 自动启动内嵌 Python 引擎。
- **标准发布工程**：README / LICENSE / DISCLAIMER / docs / GitHub Actions 多平台构建与 Release 工作流 / Issue 与 PR 模板。

### 修复

- 实时计算按钮在弹窗关闭或切股票后请求晚返回导致 `rtBusy` 卡死、按钮静默失效的问题（finally 无条件复位，run 态保持可点）。
- 盈亏比口径由「总盈利÷总亏损」修正为「平均盈利÷平均亏损」；全赢显示 ∞。
- 最大回撤与逐笔「最大浮亏」数值不一致：统一为 `min(所有笔 mae)`，引擎与宿主版口径一致。
- 离线快照过期不自动重算、主页价格长时间不更新的问题。

### 技术说明

- 引擎为纯 Python 标准库实现，与 pandas 宿主版按同一口径对拍验证。
- 关键口径与验证记录见 [docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md) 与 [docs/RELEASE_ASSETS.md](docs/RELEASE_ASSETS.md)。
