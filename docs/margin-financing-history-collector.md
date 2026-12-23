# 历史融资融券明细采集器（首版）

本次新增独立采集器，目标数据域：`margin_financing_short_selling_history`。

## 执行前提
必须提供交易所核验过的交易日CSV，包含 `date` 列（YYYYMMDD 或 YYYY-MM-DD）。采集器不自行把自然日推断为交易日。

## 执行
```bash
python scripts/collect_margin_financing_history.py --calendar data/verified-trading-calendar.csv --output-dir artifacts/margin-financing
```

## 输出与边界
- `margin_financing_detail.jsonl`：逐日、逐交易所原始响应，保留来源函数与抓取时间。
- `manifest.json`：逐任务状态、行数、失败原因、SHA-256。
- 空响应标记 `empty_unverified`，不推断为余额为零。
- 当前只覆盖AkShare暴露的沪深两市融资融券明细接口；不能据此声称已覆盖北交所、证券出借完整历史或PIT。
- `strict_pit_ready=false`，采集时间不冒充原始披露时间。

此PR交付采集器代码与测试，不宣称已完成真实历史采集。真实批量运行必须另行提供并核验交易日历输入。
