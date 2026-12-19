# 龙行天下研究审计检查点 — 2026-12-15

## 本轮核验范围
- 仓库：`yinkeke6-design/stock-wave-assistant`
- 仅审阅分支：`research/rigorous-wave-v4`
- 当前分支 HEAD：`6072bcc7446a84da1a688734b06e9bcc1d0046ea`
- 上一检查点：`research/reports/checkpoint-2026-12-14-linkage.md`
- 本轮为只读代码/Actions审计；未修改任何代码、未触发长时间采集、未触碰 main 或 Cloudflare。

## Actions 与产物复核
- 运行 `49253326259`，提交 `adbf75a478b05b0a844ff7f8506ebb9034acf91e`：success。编译/单测、数据下载与校验、链接构建、上传均完成。
- 运行 `49253368874`，提交 `717211d0e292e05bdaafeba04ec810b72efd110d`：success。相同步骤均完成。
- 最新链接产物：artifact `16735595378`，`MAIN-WAVE-LINKAGE-001-49253368874`，5,521 bytes，未过期。
- 分支目前仍停在检查点提交 `6072bcc...`；本轮未发现该分支有更新的研究提交或更新的链接运行。

## 财务 PIT 采集器审计发现
文件：`scripts/collect_baostock_financial_pit.py`（blob `fbd004c69715a3b88e26fae392c2b968650f32a5`）

1. 默认只采集 2025–2026：`start_year=2025,end_year=2026`，工作流也把参数固定为 2025–2026。
2. 采集输出直接以 `gzip.open(...,"wt")` 覆盖写入；没有请求级持久化检查点。进程中断后重跑会从头开始，且已有部分结果会被覆盖。
3. 当前重试仅在单次请求内进行；重试失败计数进 summary，但不能从失败请求恢复。
4. 对成功返回的空结果只计作 successful request；这代表接口请求成功，不代表该公司该期报表完整存在。
5. 合并器按 `(table,code,pubDate,statDate)` 查重，但没有请求覆盖矩阵（每个 code/year/quarter/table 是否已成功），无法证明历史覆盖完整。
6. 工作流 `.github/workflows/main-wave-financial-pit.yml` 的手动触发默认 linkage_run_id 仍是 `49151782676`，不是当前最新链接运行；手动重跑前必须显式传入正确且仍保留的链接产物运行 ID。
7. 财务 PIT 只能按 `pubDate <= decision_date` 使用；不能用 `statDate` 代替披露日。还需单独审计更正/重述记录的版本选择规则。

## 研究结论与阻塞
- 当前历史财务数据不能称为全市场历史覆盖；之前 17 家样本的 2007–2026 探针仅是接口可行性抽样。
- 现阶段不应把财务特征接入正式策略回测。
- 公司受益仍缺订单/产品/客户/收入贡献等可核验证据；公告代码匹配只是发行人身份关联。
- 可靠机构/账户资金流仍未连接；日线成交额加权收盘位置只能保留为价格行为代理。
- 严格回测仍需先完成复权连续性、停牌、涨跌停、T+1、交易成本/滑点、退市样本和样本外边界审计。

## 下一步工程顺序
1. 将财务采集重构为请求级可恢复存储（建议 SQLite/WAL 或逐请求 JSONL），完成后再导出压缩 CSV；每条记录带唯一 request key、状态、尝试次数、行数和错误摘要。
2. 重启时跳过已成功请求，只重试失败请求；输出完整覆盖矩阵，并区分“接口成功但空结果”与“有财务记录”。
3. 增加中断恢复、重复请求、原子导出、PIT pubDate 过滤和错误率阈值测试。
4. 修正工作流 linkage_run_id 参数校验，禁止静默使用过期/不匹配的数据批次。
5. 只有采集质量门槛通过后才扩大年份和股票范围；避免一次启动全市场长任务。

## 边界
本次没有新增策略实验，也没有产生收益/回撤/样本外结果。构建成功不等于策略有效。所有工作继续限制在研究分支，不改 `main`，不部署 Cloudflare。


## 2026-12-19 follow-up: merger failure and correction

- Run `50287211790` (commit `7d695fc7`) collected and uploaded all 8 shard artifacts successfully; merge failed.
- Exact failure: `scripts/merge_baostock_financial_pit.py:15`, `KeyError: 'requests'`. The merger expected the old summary schema (`requests`, `failed_requests`), while collector schema v2 emits `requests_expected`, `requests_attempted_this_run`, `requests_skipped_from_checkpoint`, and `request_states`.
- Shard artifacts: 8/8 present; artifact IDs 17225626021, 17225150930, 17225097669, 17225003098, 17224726718, 17224139680, 17223954906, 17223853410. The merge did not produce a validated combined dataset.
- Fix commits: `5ac1156d9ba00297c645c2d9aace3c2188e6a9a1` updates merger to collector schema v2, adds atomic output, year-range/shard checks and PIT-key duplicate rejection; `b9af0c0a5eb21625b7c101127b47e1d6eec0fe19` adds merger regression tests; `4051f6bf294de923f46dde4ad89459b95218c1a6` compiles merger in workflow before collection.
- New runs: `50480117140` (merger fix push) queued; `50480129068` (tests push) pending at inspection. Final workflow-file commit `4051f6bf` is expected to trigger the latest run; completion not yet observed.
- Important remaining limitation: shard SQLite checkpoints are uploaded only after a shard job finishes. They persist within a job but are not yet downloaded/restored across separate GitHub runner executions. Therefore cross-run resume is not implemented.
- Do not treat shard upload success as full historical PIT completion. Await merger success and inspect merged summary; empty API responses remain unknown coverage, not proof of no filings.
