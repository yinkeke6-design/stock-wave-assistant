# 证券退市观察采集器迁入记录（2026-12-23）

## 本次实际交付范围

本分支新增：
- `scripts/collect_delisted_universe.py`：沪深北退市/在市观察数据采集与规范化脚本。
- `tests/test_collect_delisted_universe.py`：离线样例测试，检查市场语义不混淆。
- `.github/workflows/delisted-universe-collector.yml`：PR自动测试；手动触发时调用AkShare并上传原始快照、规范化结果和manifest。

本PR只交付退市观察采集器这一块，不代表33项数据域完成，也不代表证券身份体系迁入完成。

## 本地验证证据

在迁移包目录执行：

```text
pytest -q tests/test_build_issuer_identity.py tests/test_collect_delisted_universe.py
5 passed in 0.33s
```

以上是迁移包内两个测试文件的本地离线结果；不是GitHub Actions结果，也不是本次新增PR在GitHub上的CI结果。

## 迁移包快照的口径审计

迁移包中可见：
- SSE AkShare登记：163行、157个证券代码；字段为“暂停上市日期”，不能直接视为终止上市证明。
- SZSE AkShare终止上市登记：214行。
- BSE AkShare在市名单：360行；明确是“在市”，不得计入退市数。
- BSE终止上市决定HTML种子：2份；不是北交所完整历史退市登记。
- 深市全称变更：1,773行；简称变更：7,522行。
- 身份主表中的永久主体确认数：0；issuer_id保持UNRESOLVED。

离线重建审计曾出现 security_history 9,674行与重建9,672行、issuer_relationships 143行与重建123行的差异；2份北交所终止上市HTML证据也未由重建脚本完整还原。差异未解释前，不得覆盖或宣称迁移包快照已完整重建。

## 明确未完成的缺口

- 沪市暂停上市登记与正式终止上市决定的逐证券对账。
- 北交所完整历史终止上市名录。
- 全国股转系统（NEEQ）摘牌历史。
- 转板、重新上市、退市整理期的事件链。
- 沪市、北交所完整更名历史。
- 基于统一社会信用代码、工商主体、交易所承继文件或重组交割证据的永久issuer_id确认。
- 全市场历史覆盖完整性与PIT验收。

## 数据状态红线

本采集器生成的是带来源标签的观察记录。SSE暂停上市记录和BSE在市记录均不能当作已确认退市；所有issuer_id仍为UNRESOLVED。离线fixture测试通过不等于在线API采集成功，更不等于全历史覆盖。工作流手动触发后的真实采集结果必须检查Artifact、源行数、哈希、失败数和市场覆盖后另行验收。
