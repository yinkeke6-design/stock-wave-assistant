# 基座范围（只建这个，禁止考古）

## 基座有什么
- 统一目录：raw / normalized / checkpoints / logs / manifest.json
- 状态：success / empty_unverified / failed（空 ≠ 零事件）
- checkpoint 断点续采（按 key 跳过已完成）
- manifest + SHA256
- PIT 字段模板：无官方时间必须 UNKNOWN，禁止用 trade_date/captured_at 冒充 source_public_at
- contract_pass 默认 false

## 基座没有什么（禁止 GPT 在基座阶段做）
- 官方全历史证券宇宙考古
- 为 C2/C6 改口「通过」
- 新开 33 域研究叙事 PR
- 主升浪模型、全市场正式回填

## 采集（交给 GPT）
仅允许：固定小窗（日期起止 + 证券列表或单日）跑已有采集器，产出落盘 + manifest。
禁止：扩大范围前的「先把历史名册研究透」无限循环。
