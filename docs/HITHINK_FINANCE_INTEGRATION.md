# 同花顺金融数据接入（研究分支）

## 目的

通过官方 Hithink Finance REST API，为公司成长档案和主升浪研究补充行情、公司行动、财务、估值、标的目录、行业/概念板块和龙虎榜数据。

## 安全

- GitHub Actions 只从仓库 Secret `HITHINK_FINANCE_API_KEY` 读取密钥。
- Key 不得写入代码、配置文件、日志或数据产物。
- 当前工作流仅手动触发，不设置定时任务，不向 Cloudflare Pages 部署。

## 已接入的数据域（首轮探针）

| 数据域 | API | 用途 | 重要限制 |
|---|---|---|---|
| A股标的目录 | `/api/meta/tickers/list` | 当前证券代码表、上市日期 | 当前快照不能代替历史股票池，退市覆盖需审计 |
| 历史日K | `/api/a-share/prices/historical` | 长电科技历史走势与事件窗口 | 单次最多10年；原始价格单独保存 |
| 公司行动 | `/api/a-share/corporate-actions/adjustment-factors` | 分红送转事件、复权核对 | 返回事件流，不是预计算复权因子 |
| 三大财报 | `/api/a-share/financials/*-statements` | 收入、利润、资产负债、现金流 | 必须按 report_date_ms 做可得性过滤；修订历史仍需核验 |
| 财务指标 | `/api/a-share/financials/indicators` | 成长、盈利、偿债、营运、现金流 | 按报告期请求；原始字符串和空值保留 |
| 估值 | `/api/a-share/valuations/snapshot` | 最新 PE/PB/PS/PCF | 仅最新快照，不是历史估值 |
| 交易日历 | `/api/a-share/calendar/trading-days` | 最近一年交易日对账 | 仅近一年 |
| 行业/概念指数目录 | `/api/a-share-index/catalog/ths-index-list` | 行业与概念映射入口 | 成分历史是否可用需另行核验 |
| 龙虎榜 | `/api/a-share/special-data/dragon-tiger-list` | 资金/机构行为辅助证据 | 文档限制为近一年，不能替代长期历史库 |\n| 个股公告 | `/api/news/notice/list` | 公司公告时间线、标题与原文链接 | 分页游标原样保留；详情按 `seq` 选择性获取 |\n| 个股新闻 | `/api/news/stock/timeline-list` | 公司相关资讯与新闻摘要 | 首轮只取首屏，历史分页后续扩展 |\n| A股快讯 | `/api/news/flash/list` | 政策/产业/市场快讯辅助线索 | 首轮只取首屏；不等于完整历史新闻库 |

## 启动

GitHub → Actions → **Hithink Finance data integration probe** → Run workflow。默认标的是长电科技 `600584.SH`，默认历史起点为2013-01-01。

工作流产物为原始响应 JSON 和 `integration_summary.json`，保留30天；不会自动提交大型数据文件到 Git。

## 自动触发\n\n合并到研究分支后，采集器或工作流文件发生变更时会触发一次数据探针；PR阶段仅做编译检查。\n\n## 研究使用约束

1. 事件发生日、报告期末、公告披露日必须分别存储。财务数据的 `report_date_ms` 才是最早可公开使用时间的候选字段；必须确认时区、修订版和历史回填行为后才能用于严格 PIT。
2. 不得把当前成分股、当前估值、当前行业归属倒灌到历史日期。
3. 日K保存原始 `adjust=none`，公司行动事件另存；前/后复权仅作展示或交叉核验，不得混用回测口径。
4. 首轮仅对长电科技做连通性与字段核验。API Key 权限、限频、历史覆盖和费用以账号实际授权为准。
5. 本接入不代表策略通过验证；现有严格验收门槛不变。
