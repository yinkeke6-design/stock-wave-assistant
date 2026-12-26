# CNINFO更正公告与财报重述候选采集器

## 数据源与定位

上市公司公告主源为巨潮资讯（CNINFO）。本采集器用更正、补充、修订及会计差错更正等关键词发现候选公告，并归档原始PDF。候选发现不等于完整更正历史，也不等于已建立原始报告与更正版本的版本链。

## 采集与恢复

- 按市场使用CNINFO查询列：深市szse、沪市sse、北交所bjse；plate留空。
- 分页持续到真实空页终止，不以totalpages或短页提前判断结束。
- 每个成功页立即归档原始响应并更新tasks.jsonl checkpoint。
- 失败或PDF下载失败时保留next_page，重跑从失败页恢复；成功下载的PDF按(dataset_id, announcement_id)去重。
- 区分candidate_rows_acquired、empty_unverified、failed、partial_pages_pending。
- 输出候选JSONL、原始页面JSONL、PDF、逐页任务checkpoint和SHA-256 manifest。
- 只将CNINFO明确返回的announcements=null且totalRecord/totalRecordNum=0、totalpages=0识别为空结果；其他null/异常结构均视为失败。

## 时间与覆盖边界

- 保留source_published_at_raw，但first_public_at和known_at保持UNKNOWN/null，直到时间语义及原始证据绑定经过独立验证。
- query_tasks_complete仅表示所请求的关键词×市场×日期窗口均完成到终止空页，不代表更正/重述历史覆盖完整。
- coverage_complete在版本链和历史覆盖未验证前固定为false。
- 空查询记录为empty_unverified，不代表没有更正公告。
- 仍需按证券主体、报告期、原公告ID和更正公告ID建立版本链，比较原文与更正值，并完成财务报表重述字段提取及严格PIT。

## 验收定位

本域属于T1_CORE_FACTS。当前采集器只能提供候选公告与PDF原件，不能宣称T1通过；待版本链、报告期映射、首次公开时间证据、全历史覆盖和真实恢复证据齐全后再验收。
