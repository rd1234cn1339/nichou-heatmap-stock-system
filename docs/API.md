# 本地引擎 HTTP API

默认基址 `http://127.0.0.1:8765`（端口被占顺延）。请求/响应均为 JSON（`/api/export.csv` 除外）。成功返回含 `ok: true`（或对应数据体），失败返回错误信息。

## GET

| 路由 | 说明 |
|---|---|
| `/` | 托管 `web/自选股全量清单_2026-12-28.html` |
| `/api/info` | 引擎信息（`engine`, `version`, `port`, `lan_url` 等） |
| `/api/state` | 当前内存状态与自选概览 |
| `/api/heatmap` | 热力图数据（指数含 `amount` 成交额、涨跌家数、个股）；支持 `?force=1` 强制刷新，服务端 45 秒节流 |
| `/api/offline` / `/api/offline/item` | 离线快照读取 |
| `/api/lookup` | 名称/代码/拼音检索 |
| `/api/datasource` | 数据源配置读取 |
| `/api/settings` | 设置读取（密钥仅返回加密态） |
| `/api/quote` | 单只实时行情 |
| `/api/intraday` | 分时数据 |
| `/api/kline` | 日 K 线 |
| `/api/indicator` | 七策略指标与信号 |
| `/api/chip` | 筹码分布 |
| `/api/realtime` | 实时计算（七策略当前信号 + 逐笔回测） |
| `/api/backtest` | 回测统计与逐笔明细（支持 `?code=`） |
| `/api/margin` / `/api/margin/collateral` | 两融与担保数据 |
| `/api/items` | 自选清单列表 |
| `/api/export.csv` | 导出自选清单 CSV |

## POST

| 路由 | 说明 |
|---|---|
| `/api/items` | 新增自选；`/api/items/<code>` 删除或修改 |
| `/api/backtest` | 触发回测计算 |
| `/api/ai-review` | 大模型解读（离线种子优先 → 内存缓存 → 自配 OpenAI 兼容接口，不回退内置通道） |
| `/api/realtime-ai` | 实时计算大模型结论 |
| `/api/offline/refresh` / `/api/offline/clear` | 刷新或清空离线快照 |
| `/api/datasource` / `/api/datasource/test` | 更新或测试数据源 |
| `/api/settings` / `/api/settings/test` | 更新或测试设置 |

## 自检

```bash
cd desktop/engine
python3 -c "from engine import selftest; selftest.run_selftest()"
```
