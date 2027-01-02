# 大模型热力图选股系统（NiChou）

> 本地运行的 A 股 / ETF 自选股热力图 + 七策略回测 + 筹码峰分析 + 大模型解读客户端，覆盖 **iOS / macOS / Windows / Linux** 四端，共用同一套纯 Python 行情与回测引擎（iOS 端内嵌 CPython 3.15，无需电脑开服务）。

**重要声明**：本项目仅用于技术分析与量化研究学习，不构成任何投资建议。股市有风险，决策请自负。详见 [DISCLAIMER.md](DISCLAIMER.md)。

---

## 功能概览

| 模块 | 说明 |
|---|---|
| 大模型热力图选股系统 | 深色两级正方形树图（行业 → 个股），面积=总市值 √ 压缩、红涨绿跌，组内按当日涨幅降序、板块按加权涨幅降序 |
| 指数资金条 | 上证 / 深证成指 / 创业板指 / 科创50 点位涨跌 + 各自成交额 + 两市合计成交额 + 涨跌家数 |
| 七策略指标与回测 | V2-A 冰点伏击·无止损、V2-B 冰点伏击·带止损、V4-1/2/3 右侧确认三档、MGR-1 两融担保、SP-1 二次启动·三破七入 |
| 决策面板 | 指标表点击行展开逐笔明细；盈亏比=平均盈利÷平均亏损；最大回撤=最差单笔最大浮亏（与逐笔列同值）；大模型结论区 |
| 筹码与行情 | 筹码分布、全周期日 K（与回测同源，默认近 250 日窗口，可切 60/120/250 日或「全部」）、分时、量比 / 换手 / 成交额 / 市值、自选增删改查 |
| 买卖点对账 | 日线图 ▲买入 / ▼卖出 / 持仓红条与逐笔明细同一数据源；点逐笔明细任一行「图上定位」直接滚到该笔交易 |
| 实时计算两个按钮 | 「实时计算（模型名）」总是按最新行情重算七个指标交易 / 逐笔 / 回测，大模型结论仅在交易事实（签名 `ai_sig`）变化、缺失、跨日或换模型时自动更新并落盘，未变时沿用并标注生成时间；「用大模型重新计算」无条件重算并重新调用大模型；模型失败时沿用上次成功结论并提示 |
| 模型特性介绍 | 指标按钮下方随选中指标联动展示核心思想、买卖条件、持有逻辑、风险特征、适用场景 |
| 本地内嵌引擎 | 桌面端自动 spawn Python 引擎，无需另开服务器；默认监听 `0.0.0.0:8765`，端口被占顺延至 8766..8774，支持局域网访问 |
| 界面（Apple HIG） | 按 Apple 人机界面指南改版：语义化设计令牌、浅色 / 深色双主题（跟随系统）、分段控件、22px 分组卡片、毛玻璃工具栏、深色 popover 与 44px 触控命中区；图表画布随主题自适应；DOM 与交互逻辑不变 |

## 仓库结构

```
.
├── desktop/                 Electron 桌面客户端（macOS / Windows / Linux）
│   ├── main.js              主进程：启动内嵌引擎、解析端口、加载页面
│   ├── package.json         electron-builder 构建配置
│   └── engine/              本地行情 / 回测 / AI 引擎（纯 Python 标准库，自包含打包）
├── ios/                     iOS 原生客户端（SwiftUI + WKWebView + 专用线程内嵌 CPython 3.15）
│   ├── NiChou/              SwiftUI 页面、内嵌引擎启动器 PyEmbed/PyRuntime.m、崩溃诊断
│   ├── EmbedPython.sh       将标准库与 68 个扩展 framework 装入 .app
│   ├── engine/              与桌面端同源的行情 / 回测引擎
│   └── NiChou.xcodeproj/    Xcode 工程（构建需自备 Python.xcframework，见 docs/BUILD.md）
├── docs/                    架构、策略口径、API、构建与发布说明
├── scripts/                 校验与校验和生成脚本
├── .github/ISSUE_TEMPLATE/  Issue 与 PR 模板
├── docs/build-desktop.workflow.yml.example  三平台自动构建与 Release 发布工作流模板
└── CHANGELOG.md             版本变更记录
```

> 构建产物与用户数据不纳入 git。

## 快速开始

### 桌面端（macOS / Windows / Linux）

需要本机安装 **Python 3.9+**（可用 `NICHOU_PYTHON` 指定解释器路径）与 Node.js 20+。

```bash
cd desktop
npm install
npm start                 # 开发运行：自动拉起内嵌引擎并打开窗口
npm run dist:mac          # macOS arm64 → dmg + zip
npm run dist:win-portable # Windows x64 → 免安装版
npm run dist:linux        # Linux x64 → AppImage
```

也可直接从 [Releases](../../releases) 下载已构建好的客户端：

| 平台 | 资产 |
|---|---|
| iOS (arm64) | `NiChou-iOS-unsigned.ipa`（未签名，需自行签名安装；内嵌引擎已就绪需允许「本地网络」） |
| macOS (arm64) | `NiChou-1.0.4-mac-arm64.dmg` |
| Windows (x64) | `NiChou-1.0.4-win-x64-portable.zip`（免安装版） |
| Linux (x86_64) | `NiChou-1.0.4-linux-x86_64.AppImage` |
| 桌面构建源码 | `NiChou-Desktop-Source.zip`（含 `engine/`，在对应平台 `npm install && npm run dist:*`） |

> 各平台客户端版本号与 Release 标签一致（当前 `1.0.4`）：桌面端取自 `desktop/package.json`，iOS 取自 `Info.plist`（`CFBundleShortVersionString 1.0.4` / `CFBundleVersion 5`），引擎 `__version__` 与页面「设置 → 关于」同步显示。发版前用 `bash scripts/bump_version.sh <版本>` 统一改版本号，`scripts/release_check.sh` 会校验全部位置一致。

### iOS（iPhone / iPad）

直接下载 Release 中的 `NiChou-iOS-unsigned.ipa` 并用自己的 Apple 开发者证书重签名安装（IPA 未签名；重签时须包含 `Frameworks/` 下 69 个 framework，否则内嵌扩展模块无法加载）。首次启动请允许 iOS 的「本地网络」权限；默认连接内嵌引擎 `127.0.0.1:8765`，无需电脑。

从源码构建需要 Xcode 16+ 与 beeware Python-Apple-support 的 `Python.xcframework`（CPython 3.15，体积较大不纳入 git），放到 `ios/Python.xcframework/` 后执行：

```bash
cd ios
xcodebuild -project NiChou.xcodeproj -scheme NiChou -configuration Release \
  -sdk iphoneos -derivedDataPath build CODE_SIGNING_ALLOWED=NO build
```

详见 [docs/BUILD.md](docs/BUILD.md) 与 [ios/README.md](ios/README.md)。

### 直接运行引擎 + 浏览器访问

```bash
cd desktop/engine
python3 -c "from engine import start_engine; print(start_engine())"
# 浏览器打开 http://127.0.0.1:8765/
# 自检：python3 -c "from engine import selftest; selftest.run_selftest()"
```

引擎自带静态页面托管与全部 `/api/*` 路由，详见 [docs/API.md](docs/API.md)。

## 七策略口径（摘要）

| 版本 | 名称 | 核心逻辑 |
|---|---|---|
| V2-A | 冰点伏击·无止损 | 获利盘≤10% 且成交额<近一年最高额 1/3，冰点 + 筹码峰 + 量能 + 两融担保 + 二次启动；不设硬止损 |
| V2-B | 冰点伏击·带止损 | 同上，增加 -8% 止损 |
| V4-1 / 2 / 3 | 右侧确认三档 | 在冰点基础上叠加不同强度的右侧确认与止盈止损参数 |
| MGR-1 | 两融担保驱动 | 以官方两融担保数据变化作为情绪与资金确认 |
| SP-1 | 二次启动·三破七入 | 涨停开盘价作启动位，3 日内收盘跌破（三破），7 日内放量阳线站回（七入），信号日最低价×0.95 止损 |

统一执行口径：**T 日收盘确认买点 → 次日开盘买入**（次日开盘已 ≥ 目标价则放弃）；卖出触发后次日开盘或当日触及目标价成交。

**统计口径**：盈亏比 = 平均盈利 ÷ 平均亏损（全赢显示 ∞）；最大回撤 = 全部成交中最差单笔的「最大浮亏」，与逐笔明细同源同值。

完整规则与参数见 [docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md)。

## 数据与安全

- 行情来源：腾讯财经、同花顺、东方财富、官方两融公开接口；大模型解读支持用户在「设置」中自配 OpenAI 兼容接口，密钥在本机以加密形式存储（`api_key_enc`），**绝不写入公开仓库**。
- 引擎默认监听 `0.0.0.0:8765` 以便局域网访问；在不可信网络下请通过防火墙限制访问，或在设置中改为 `127.0.0.1`。
- 离线快照与用户自选清单保存在本机应用数据目录（`NICHOU_DATA_DIR` 可覆盖），不随源码提交。

## 许可

[MIT License](LICENSE) · 免责声明见 [DISCLAIMER.md](DISCLAIMER.md)
