# 四套 A 股数据源统一接入（研究分支）

## 当前目标

把 CNEquity、a-hist-dataset、tdx2db、同花顺官方 API 放进同一个可追溯的数据底座。先统一原始数据落库和来源台账，再逐个完成字段映射、质量对账和 PIT 验收；未验收的数据不能进入主升浪回测。

## 四个来源的分工

| 来源 | 定位 | 首选接入方式 | 当前状态 |
|---|---|---|---|
| [CNEquity](https://github.com/rootSunc/CNEquity) | 历史数据湖主底座：证券主表、日线、复权、财报、公告、退市与历史成分 | 导出 Parquet 后导入 | 已定义文件导入适配入口；尚未下载或导入真实数据 |
| [a-hist-dataset](https://huggingface.co/datasets/limpidautumn/a-hist-dataset) | 全市场日行情独立补充与交叉核对 | 下载数据集文件后导入 CSV/Parquet | 已定义文件导入适配入口；文件格式、覆盖、复权口径和许可仍待核验 |
| [tdx2db](https://github.com/jing2uo/tdx2db) | 通达信行情独立数据库与行情/复权交叉核对 | 只读附加 DuckDB 数据库 | 已实现只读表复制入口；需要用户已有的通达信历史数据包和生成的 DuckDB 文件 |
| [同花顺官方 Financial API](https://github.com/Hithink-Tech-Org/Financial-API) | 财务、公告/资讯、估值、公司行动、行业概念及行情补充 | 现有 Actions 采集器输出 JSON | 采集代码已在本分支；真实 API 探针仍待首次成功运行 |

## 已新增的统一接入代码

- `config/data_sources.unified.json`：来源登记、数据域、统一字段契约和各来源限制。
- `scripts/build_unified_data_lake.py`：将 CNEquity / a-hist 的 CSV、Parquet，tdx2db DuckDB 表，以及同花顺 JSON 原始响应，导入统一 DuckDB staging 库。
- `source_files` 台账记录来源、文件路径、目标表、导入状态、文件大小和导入时间。
- 导入器保留原始字段和原始 JSON，不擅自把来源字段改写成“标准事实”；tdx2db 以 READ_ONLY 方式附加。

## 运行方式

先安装依赖：

```bash
python -m pip install duckdb
```

把四个来源各自准备好的文件放在本地目录后执行（目录可按实际情况调整）：

```bash
python scripts/build_unified_data_lake.py \
  --cnequity-dir ./input/cnequity \
  --a-hist-dir ./input/a-hist-dataset \
  --tdx2db-db ./input/tdx.db \
  --hithink-dir ./ths-output \
  --database ./unified-data/staging.duckdb
```

某个来源暂时没有文件时，可以省略对应参数。手机端无需手工运行；后续可由 GitHub Actions 执行已准备好的数据工件导入。

## 统一口径（不可省略）

1. 证券代码统一为 `NNNNNN.SH/SZ/BJ`，同时保留原始代码和来源。
2. 交易日期统一为交易所本地日期（Asia/Shanghai），不能把毫秒时间戳直接截断而忽略时区。
3. 日线原始价、前复权、后复权必须分列标记；真实成交模拟只能使用原始价和正确公司行动处理。
4. 财报至少保留报告期、首次公开披露时间、修订披露时间、采集时间；报告期末不能代替可知时间。
5. 事件必须分别记录实际发生日期、首次公开日期、来源链接/公告编号和证据等级。
6. 行业成分、证券状态、ST、上市/退市和交易制度必须有有效起止日期；当前快照不能回填历史。
7. 每个数据点保留 source、source_symbol、observed_at、data_version；冲突先并存并生成差异报告，不覆盖。

## 重要限制与验收门槛

- 目前新增代码只完成“原始数据统一暂存”，不等于四套数据已经下载、字段已经全部统一或数据完整。
- CNEquity 的 PIT、修订版本、历史退市覆盖和上游数据许可必须按其实际配置与数据集逐项核验。
- a-hist-dataset 必须先确认数据文件、字段、时间跨度、股票池、复权口径和许可证。
- tdx2db 需要真实通达信数据包；项目 README 明确股票代码变更历史不处理，不能单独充当历史证券主表。
- 同花顺权限、历史范围和限频由账号授权决定；API 返回的披露时间字段不能未经验证就视为严格 PIT。
- staging 数据不得直接进入策略回测。完成字段映射、覆盖率、重复/缺失、价格/复权交叉核对、PIT 和退市样本审计后，才允许接入主升浪模型。
- 本分支不修改生产 main，不触发 Cloudflare Pages 部署。
