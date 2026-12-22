# 全A股历史数据源实测报告（2026-12-22）

状态：基于真实 HTTP/SDK 请求；不是计划文档。
GitHub 写权限与 Hugging Face 权限：报告提交者环境中 GitHub 写入返回 403，HF 数据集 API 返回 401；未索取密钥。

## 1. 仓库已有基础

研究分支 `research/cninfo-announcement-api-probe-20261222` 已有证券主表、公告日索引、财报、BaoStock 日线采集器及分片断点模式。不要重复造轮。

| 脚本 | 作用 | 实测问题 |
|---|---|---|
| `scripts/collect_security_master.py` | AkShare 沪/深/北在市名单 + 沪深退市名录 | 深市列表偶发 Connection reset；北交所退市名录未覆盖 |
| `scripts/collect_all_company_announcements.py` | 东方财富日度公告索引 | 仅日期，无精确首次披露时刻；空日标记 empty_unverified |
| `scripts/collect_financial_statement_history.py` | 新浪三表历史 | AkShare 1.20.88 签名已变化，需 symbol + indicator |
| `scripts/collect_baostock_history.py` | BaoStock 日线+复权因子 | 本次环境 login 持续超时；不能据此否定源本身 |
| `scripts/probe_cninfo_announcement_api.py` | 巨潮按日 page1 探针 | 未使用 CODE,orgId 单票参数 |

## 2. 证券历史名录

AkShare 免费、无需 Key。本次真实结果：
- 沪市主板在市：1,700 行，含上市日期。
- 沪市退市：163 行，含暂停上市日期。
- 深市退市：214 行，含终止上市日期。
- 北交所在市：360 行。
- 深市A股列表：Connection reset，需重试。
- BaoStock query_stock_basic：本环境 login 超时；仓库设计包含 status=0 退市样本。

缺口：更名/代码变更链、北交所退市、转板前后身份、统一 issuer_id 生命周期均未建立。

## 3. 公告：巨潮 CNINFO

已实测接口：
- 查询：POST `https://www.cninfo.com.cn/new/hisAnnouncement/query`
- orgId：POST `https://www.cninfo.com.cn/new/information/topSearch/query`，传 `keyWord=600584`，解析 `orgId=gssh0600584`。
- 单票 stock 参数必须为 `600584,gssh0600584`。
- 长电科技 2014 全年：totalAnnouncement=113，已实采113条。
- `announcementTime` 为 epoch 毫秒，可作披露时间候选；大量记录为16:00 UTC（次日00:00北京时间），需审计盘后披露语义。
- PDF：`https://static.cninfo.com.cn/{adjunctUrl}`，实测HTTP 200、application/pdf、文件头 `%PDF-`。
- 全市场按日：2014-05单月 totalAnnouncement约17,791，可分页。
- 北交所 column=bjse 本次返回HTML 500，不稳定。
- 分页陷阱：`totalpages` 可能少报；应持续请求至空页，并与 totalAnnouncement 对账。

东方财富 AkShare `stock_notice_report`：2024-03-20实测2,311条；只有日期无精确时刻，适合补洞索引，不可单独支撑严格PIT。

样本产物由报告提交者保存在本地目录 `/home/workdir/artifacts/cninfo-600584-sample/`，包括压缩JSONL、manifest和真实PDF样本；这些本地文件尚未随本报告提交。

## 4. 历史财报

新浪 AkShare 正确签名：
```python
ak.stock_financial_report_sina(symbol="sh600584", indicator="利润表")
```
长电利润表返回100行，含报告日、公告日期、更新日期、是否审计、数据源；但不等于完整更正版本链，strict PIT仍为false。

东方财富报告期报表接口成功，含 NOTICE_DATE / UPDATE_DATE / REPORT_DATE。退市公司应验证 `*_delisted_em` 接口。

**仓库修复记录：** 本分支已将调用改为 `symbol=stock, indicator=report`，并抽取 `fetch_sina_statement()` 供测试。修复提交：
- `9715602309125fa77098b2c05d1a55eed963ebb1`
- `ff4cabbd2a31377d1f1745d65e580a37de483d49`
- `17806b1e4d3691d2ce371617da8e6c216dfd650b`

须以Actions测试结果为准，不能仅凭代码提交认定运行通过。

## 5. 日线行情

BaoStock 管线已有日线、复权因子、分片和断点设计；本环境登录超时。退市覆盖、停牌状态、涨跌停制度历史、ST时点仍需在Actions真实数据中核验。

## 6. 覆盖缺口与可执行方案

| 数据域 | 已验证起点 | 未完成项 |
|---|---|---|
| 证券名录 | 沪深在市/部分退市、北交所在市 | 更名、代码复用、北交所退市、转板、issuer_id |
| 公告 | 巨潮单票+PDF样本、东财日索引 | 多年全市场回填、BSE稳定性、更正撤回关系、正文附件解析 |
| 财报 | 新浪/东财在市样本 | 退市全覆盖、修订版本链、首次披露时间 |
| 日线 | BaoStock采集器设计 | Actions实跑、退市样本和历史制度审计 |
| 产业/机构等 | 仓库存在实时接口 | 多年历史PIT大多未建立 |

建议：
1. 证券名录每日snapshot + 退市registry进入observation层；另建issuer_id生命周期表。
2. 公告全市场按自然日分页；重点票按 CODE,orgId 深挖。每批manifest记录total、实采数、失败页、时间和来源。
3. 财报修复API签名，扩展退市接口；NOTICE_DATE仅作known_at候选，版本链未验证不得标PIT通过。
4. 按票/按日原子文件、checkpoint、去重、增量更新。
5. 不跨源无source_id混写；空结果不得解释为无公告；报告期不得冒充首次披露日。

## 7. 验收结论

已由真实样本打通：巨潮公告查询与PDF、部分AkShare名录/退市名单、东财公告日索引、新浪/东财在市财报。
仓库具备可扩展采集骨架；BaoStock本次环境未联通。
**全A股历史可追溯底座尚未建成。** 退市全覆盖、修订版本链、严格PIT、全市场多年公告回填仍未完成。
