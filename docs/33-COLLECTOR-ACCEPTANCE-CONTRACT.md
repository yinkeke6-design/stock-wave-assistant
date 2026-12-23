# 33项数据采集器统一验收契约

本契约是只读验收门禁，不执行网络请求、不调用数据源、不启动采集。

## 每个数据域的 manifest 必须提供
- `dataset_id`：与Issue #174中的33个键完全一致。
- `tasks`：逐任务状态清单；不得只给总数。
- `counts`：至少包含 `failed`、`empty_unverified`。
- `coverage_complete: true`：必须有可复核的范围与来源证据支撑，不能因为任务无报错就设为true。
- `strict_pit_ready: true`：必须验证首次公开时间/当时可知时间；抓取时间、报告期、事件发生日不能替代。
- `data_file`、`data_sha256`：相对manifest目录的数据文件及其SHA-256。

## 通过规则
- 每个任务状态必须是明确成功状态；failed、empty_unverified、partial_failed、partial_pages_pending均阻断。
- failed和empty_unverified计数必须为0。
- 覆盖完整性与严格PIT必须同时为true。
- 数据文件必须存在且SHA-256一致。
- 任何字段缺失均为BLOCKED，不推断通过。

## 使用
```bash
python scripts/validate_collector_artifact.py path/to/manifest.json
```

退出码：0=通过；2=阻断。工具只校验现有文件，不采集数据。

注意：当前已有采集器manifest未必符合本契约；必须逐域适配并用真实证据证明覆盖/PIT后，才能计入33项验收。该工具自身通过测试不代表任何数据域通过。
