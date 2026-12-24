# 33项数据采集器统一验收契约（CONTRACT-v1）

本门禁只读本地artifact，不发网络请求、不调用数据源、不启动正式采集。它是33个数据域共用的准入标准；门禁脚本通过不等于任何数据域通过。URL检查只做语法与危险目标拦截，不发起DNS/HTTP请求。C1会校验入口脚本的文件存在性、SHA-256与Python语法；C2会校验预期证券/年份单元账本与哈希绑定的官方宇宙快照一致；C6会校验source_public_at与raw记录中明确指定的时间字段一致。仍不能仅凭本地文件独立证明快照真实来自官方服务器、官方页面内容未被伪造或source_url当前可达。

## C1–C7 必需证据

| 条款 | 必需内容 | 阻断条件 |
|---|---|---|
| C1 真实采集器 | \`collector_entrypoint\`必须是含相对\`path\`和\`sha256\`的文件引用；入口文件必须存在、哈希匹配、为非空且语法有效的Python源码；另需真实来源标识 | 仅字符串路径、空文件、哈希不符或语法错误 |
| C2 全历史与续采 | \`time_window\`、\`coverage\`、\`pagination\`、持久checkpoint；expected/observed账本逐项对账；另需SHA-256绑定的\`longxing.official-universe-snapshot.v1\`，其unit_id/year/entity_id必须与expected账本完全一致 | 日期/证券宇宙不完整；缺官方宇宙快照；快照与expected账本不一致；无跨run断点；未证明强制中断后恢复 |
| C3 状态化结果 | \`tasks\`逐任务状态；\`counts.failed\`、\`counts.empty_unverified\` | 失败、空响应未核实、部分页丢失 |
| C4 双层归档 | \`files.raw\`与\`files.normalized\`，各自路径和SHA-256 | 只有单层JSONL或缺少hash |
| C5 可复现manifest | dataset/run ID、采集器入口、创建时间、source、parameters、time_window、逐任务与计数 | 缺参数、时间窗、来源、计数或文件hash |
| C6 严格PIT | normalized每行必须分开保存\`report_period\`、\`source_public_at\`、\`known_at\`、\`captured_at\`；source_public_at证据须声明raw_timestamp_field，且与对应raw记录字段解析后的时间一致 | 首次公开/当时可知时间未知；raw记录无对应时间字段；证据时间与raw时间不一致；或用抓取时间冒充公开时间 |
| C7 实测恢复 | 单测run、真实API run、强制kill后跨run resume证据；严格CLI通过GitHub API逐个核验三个run id在指定仓库真实存在、状态completed/conclusion=success、仓库/URL/head SHA一致 | 只有单测或普通成功运行，没有强杀恢复证据；run id伪造、不存在、失败或属于其他仓库 |

## Manifest结构

- \`dataset_id\`：必须与Issue #174的33个数据域键完全一致。
- \`run_id\`、\`collector_entrypoint\`、\`created_at\`。
- \`source.name\`、\`parameters\`、\`time_window.start/end\`。
- \`tasks\`：逐任务状态；允许的成功状态为 acquired、acquired_unverified、candidate_rows_acquired、completed。
- \`counts\`：至少包含failed、empty_unverified，二者必须为0。
- `coverage.complete=true`，并提供结构化 `longxing.coverage-reconciliation.v1` 证据：请求起止日必须与manifest一致；哈希绑定的 expected_units_file 与 observed_units_file 必须逐个 unit_id 对账、无缺失/多余/重复，且覆盖至少两个年份和两个实体；cursor须证明多页及end-of-stream，full_dump须证明dump_complete。仅有哈希文件、计数或complete=true不构成覆盖证明。
- \`pagination.mode\`、\`pagination.resumed=true\`、\`pagination.resume_verified=true\`及checkpoint文件/hash。
- \`files.raw\`、\`files.normalized\`：相对manifest目录的路径与SHA-256。
- \`tests.unit_tests_passed\`、\`unit_test_run_id\`、\`live_api_passed\`、\`live_run_id\`、\`forced_kill_resume_passed\`，各run id须为真实数字型GitHub Actions run id；另须提供 \`forced_kill_resume_run_id\` 和哈希绑定的 \`longxing.forced-resume-evidence.v1\` 文件，核验强杀、恢复、前后checkpoint哈希及零重复主键。
- \`strict_pit_ready=true\`；validator逐行检查normalized JSONL中的四个PIT字段，且source_public_at、known_at、captured_at不得为UNKNOWN/空值。report_period字段必须存在，但非财务事件允许为null。

## 使用与退出码

\`\`\`bash
GITHUB_REPOSITORY=owner/repo GITHUB_TOKEN=$GITHUB_TOKEN python scripts/validate_collector_artifact.py path/to/manifest.json
\`\`\`

退出码：0=PASS；2=BLOCKED。路径越界、文件缺失、SHA不匹配、空数据、PIT字段缺失、coverage不完整、checkpoint未恢复、测试证据不足均阻断。

## 红线

- 候选公告行不是已核实公司事实；空响应不是零事件。
- report_period、source_public_at、known_at、captured_at必须独立，不得互相代替。
- 不得仅凭任务无报错或声明字段为true就认定全历史覆盖。
- 33项必须逐域使用真实来源和真实artifact验收；不得用一个域的样本替代其他域。
- 未全部通过前，不得将任何策略标记为可实盘，不得合并main或部署生产。


严格验收必须提供只读GitHub Actions权限（`actions:read`）的 `GITHUB_TOKEN`，以及 `GITHUB_REPOSITORY=owner/repo`。缺少任一项时，run真实性验证失败，CLI退出BLOCKED。单元测试可关闭网络核验以测试纯本地规则，但这不构成严格验收PASS。\n\n## 已知独立认证边界（不得误报PASS）

- C1入口源码的存在、哈希和语法可核，但这不等于在隔离环境中完成真实采集执行。
- C2的宇宙快照与expected ledger一致性可机械核验；快照本身的官方来源真实性仍需域级源响应、采集日志或独立对账证明。
- C6的source_public_at可绑定raw记录内的时间字段；若数据源没有官方发布时间字段，必须标UNKNOWN并保持strict_pit_ready=false。不能由证据JSON自填时间。
- C7严格CLI会在线查询GitHub Actions API，核验run id、仓库、URL、completed/success结论和head SHA；它仍不替代对具体job步骤、数据采集日志和artifact内容的域级复核。
