# Changelog

本项目版本遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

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
