# 龙虎榜机构交易历史采集器

数据域：`lhb_institutional_trading_history`。

调用 AkShare `stock_lhb_detail_em(start_date, end_date)`，保存原始返回记录、
请求区间、抓取时间、任务状态和 SHA-256。

```bash
python scripts/collect_lhb_institutional_history.py --start-date 20200101 --end-date 20261223 --output-dir artifacts/lhb
```

## 尚未通过的验收项

- 供应商接口可用历史范围、分页完整性和交易所披露记录必须独立核验。
- 空结果标记为 `empty_unverified`，不代表当日没有龙虎榜。
- 抓取时间不等于原始披露时间；`first_public_at`、`known_at`为空，严格PIT未就绪。
- 营业部/机构席位分类、机构身份和买卖方向需要额外校验。
