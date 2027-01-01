# 架构说明

## 分层

| 层 | 目录 | 职责 |
|---|---|---|
| 引擎核心 | `ios/engine/engine/`、`desktop/engine/engine/` | 纯 Python 标准库实现：行情抓取、日K/分时、筹码分布、七策略信号与回测、大模型解读、设置与密钥管理、HTTP 服务 |
| 网页 UI | `ios/engine/web/自选股全量清单_2026-12-28.html` | 单文件前端：热力图树图、指数资金条、行情弹窗、K 线与指标、逐笔明细、模型特性区；由引擎直接托管 |
| iOS 客户端 | `ios/NiChou/` | SwiftUI 原生界面 + 内嵌 CPython 3.15（`PyEmbed/`）+ WKWebView 全屏网页版 |
| 桌面客户端 | `desktop/main.js` | Electron 主进程：spawn Python 引擎、解析实际监听端口、加载 `http://127.0.0.1:<port>/` |

`ios/engine` 与 `desktop/engine` 内容保持一致（同步拷贝），确保四端指标与回测口径完全相同。

## 引擎启动与端口

1. `engine/__init__.py:start_engine(host="0.0.0.0", port=8765, wait=False)` 启动后台 `ThreadingHTTPServer`；若端口被占用则顺延至 8766..8774。
2. `engine/server.py` 在启动时执行 `_prepare_data()`（载入种子自选清单、检查日K与离线快照），并托管 `web/` 静态资源。
3. iOS 通过 `PyEmbed` 直接调用 `Py_InitializeFromConfig` 初始化内嵌 CPython，再用 `PyRuntimeListenPort()` 取真实端口。
4. Electron 通过 `child_process.spawn` 启动 `engine/server.py`，解析 stdout 中的监听地址与端口，并设置 `NICHOU_DATA_DIR` 与 `NICHOU_PYTHON`。

## 数据目录

`NICHOU_DATA_DIR` 指定运行时数据位置；未设置时按平台取应用数据目录：

| 平台 | 默认目录 |
|---|---|
| macOS | `~/Library/Application Support/nichou` |
| Windows | `%APPDATA%/nichou` |
| Linux | `$XDG_CONFIG_HOME/nichou` 或 `~/.config/nichou` |
| iOS | App Sandbox `Application Support/nichou` |

目录内 `offline/` 存行情与 AI 解读快照，`settings.json` 存自选与设置（大模型 `api_key` 仅以 `api_key_enc` 加密落盘）。这些数据均不纳入 git。

## 行情与计算链路

- 实时快照：腾讯（指数成交额、基础行情） + 同花顺（主行情/日K/分时） + 东方财富与官方两融（担保数据）；任一源失败时回退其它源或本地日K兜底。
- 策略计算：`system_versions7_pool.py` 以纯 Python 增量滚动实现 7 个版本信号与逐笔回测，`chip_core.py` 实现筹码分布。
- 对拍验证：`ios/parity_check.py` 对比纯 Python 引擎与 pandas 宿主版在同一份日K CSV 上的列、信号、逐笔与筹码结果。
