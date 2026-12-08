# A股历史数据采集与验收（独立研究流程）

本流程与线上 Pages 前端隔离，不改动现有行情接口、页面或 Cloudflare 部署。

## 数据采集口径

- 沪深股票来源：BaoStock Python SDK 公共行情接口；北交所另用 Eastmoney 公共行情接口；严格筛选当前北交所证券，并逐股采集日线，输出独立数据文件和错误清单。
- BaoStock 证券主表测试返回 5,568 条沪深股票资料，其中 5,224 条 status=1、344 条 status=0；已验证两只历史退市样本。BaoStock SDK 0.9.4 没有 query_terminated_stocks 方法，不能依赖该方法。
- 日线：1990-12-19 起，原始不复权 OHLCV（adjustflag=3）。
- 复权：复权因子单独保存，不把前复权价格冒充真实成交价。
- 输出：daily.csv.gz、adjust_factors.csv.gz、securities.csv、manifest.json、errors.json。

## 第一步：先跑小样本（必须）

1. 合并本分支后，工作流会自动运行一次 smoke 小样本测试；也可以打开仓库 GitHub → Actions。
2. 选择 Historical A-share data audit → Run workflow。
3. 第一次保持 smoke，日期范围保持默认，启动。
4. 打开运行结果，下载 baostock-smoke-shard-0。
5. 检查 manifest.json 中的 security_master_rows、delisted_smoke_codes_present、daily_rows、errors 和 warnings。

小样本包含历史退市代码探针，并检查完整证券主表。另运行 Eastmoney 北交所严格筛选名单与逐股日线采集；名单分页、逐股日线均写入 manifest。北交所历史退市股名单仍需单独核验，不能把当前名单当成完整历史证券池。

## 第二步：全市场分片采集

只有小样本登录成功、历史数据正常、退市样本通过，且北交所数据探针成功后，再运行 full。工作流把股票代码分成20片，最多4片并发。每片独立上传一个90天有效的 Actions Artifact；20片全部成功后，工作流会自动合并为 baostock-full-dataset，避免把大型行情文件提交到 Git 仓库。

## 数据验收标准（回测前必须通过）

- 证券主表包含股票代码、名称、上市日期、退市日期、上市状态；退市股票不能只用当前股票列表代替。
- 每只股票的首条/末条日线与上市/退市日期合理匹配；对停牌日不能误判为数据缺失。
- 按交易日历检查缺口，并抽样与 chenditc/investment_data 最终行情表交叉验证。
- OHLC、成交量、成交额、复权因子分别核对；不能混用前复权价格和真实成交价。
- 还需独立补齐历史涨跌停价、ST变更、板块制度变化、停复牌、退市整理期、历史交易费用等，才可以进行可信回测。

## 重要边界

本流程目前是采集与审计工具，不是已经完成的数据仓库，也不是策略回测结果。BaoStock 可用性、历史退市股覆盖率、接口限流和全量采集耗时，必须由第一次运行的真实产物决定。工作流不自动运行、不自动部署 Pages，也不写入生产行情。
