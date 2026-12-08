# Cloudflare Pages 启用说明（手机操作版）

本项目代码已提交到 GitHub。以下配置需要在你自己的 Cloudflare、Telegram 和 AI 服务账号中完成；密钥不要发到聊天或写进仓库。

## 一、配置 Cloudflare Pages 环境变量

1. 用手机浏览器打开 Cloudflare 控制台。
2. 进入 **Workers & Pages** → **Pages** → **stock-wave-assistant**。
3. 打开 **Settings** → **Variables and Secrets**。
4. 在 **Production** 环境添加下列变量（名称必须完全一致）：

| 变量名 | 是否必需 | 用途 |
|---|---|---|
| PUSH_SECRET | 自动日报必需 | 外部定时器调用接口的访问密钥；自行生成长随机字符串 |
| TELEGRAM_BOT_TOKEN | Telegram推送必需 | 从 BotFather 获取的机器人 Token |
| TELEGRAM_CHAT_ID | Telegram推送必需 | 接收日报的个人或群组 Chat ID |
| AI_API_KEY | AI分析可选 | OpenAI 或兼容服务的 API Key |
| AI_MODEL | AI分析可选 | 兼容服务支持的模型名称 |
| AI_CHAT_COMPLETIONS_URL | 可选 | 完整 Chat Completions 地址；不填默认使用 OpenAI 地址 |

5. 保存后，回到 **Deployments**，对最新的 main 部署执行 Retry / Redeploy（若自动部署已经开始，等它完成即可）。

注意：ChatGPT订阅不等于API额度。AI API是否收费、价格和余额以你选择的模型服务商为准。不配置AI时，网站仍会生成规则版报告。

## 二、检查线上部署和数据源

部署完成后打开：

https://stock-wave-assistant.pages.dev

在首页 **AI 综合研判报告** 区域：

1. 点 **检查AI/推送配置**。会显示AI、Telegram、自动日报密钥是否配置，以及Cloudflare部署分支和提交号；不会显示密钥本身。
2. 点 **检查数据源**。逐项查看公开行情、新闻、龙虎榜、盘中异动和机构调研接口的HTTP状态、返回结构和记录数。
3. 点 **生成今日综合研判**。配置AI后显示AI模型报告；未配置AI或模型服务异常时自动退回规则版报告。

如果部署提交号没有更新到 GitHub main 最新提交，说明 Pages 还没有部署到最新版本，先不要判断新功能失效。

## 三、设置外部定时器推送 Telegram

在你已有的外部定时器中新建一个 HTTP 请求：

- 方法：POST
- 地址：https://stock-wave-assistant.pages.dev/api/daily
- 请求头：x-push-secret: 你在Cloudflare设置的PUSH_SECRET
- 请求体：留空
- 建议时间：北京时间工作日 20:30（UTC 12:30），晚间新闻更新后

接口会自动采集新闻、政策、涨停池、龙虎榜、主力资金、箱体候选和机构调研；概念板块最多扫描600个，并报告扫描失败或分页不完整。若当天没有当日涨停池（休市或数据未更新），会跳过推送，避免重复发送上一交易日内容。

若没有配置 Telegram Token / Chat ID，接口只生成报告，不会推送。不要把 PUSH_SECRET 放进URL参数或公开日志，使用请求头。

## 四、当前提醒功能的边界

- 首页自选股提醒保存在当前浏览器，只在页面打开时每分钟检查；手机关闭网页后不会继续盯盘。
- Telegram自动日报由外部定时器触发，不需要VPS，也不依赖GitHub Actions定时。
- 盘中自选股的后台Telegram推送尚未接入；不要把浏览器通知误认为后台推送。
- 本工具只做研究筛选，不自动下单；行情与公告以交易所和券商终端为准。
