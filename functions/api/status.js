export async function onRequestGet({env}) {
 return Response.json({
  ok:true,
  aiConfigured:!!(env.AI_API_KEY&&env.AI_MODEL),
  aiModelConfigured:!!env.AI_MODEL,
  telegramConfigured:!!(env.TELEGRAM_BOT_TOKEN&&env.TELEGRAM_CHAT_ID),
  dailyTriggerProtected:!!env.PUSH_SECRET,
  customAiEndpoint:!!env.AI_CHAT_COMPLETIONS_URL,
  deployCommit:env.CF_PAGES_COMMIT_SHA||null,
  deployBranch:env.CF_PAGES_BRANCH||null,
  deployUrl:env.CF_PAGES_URL||null,
  note:"仅返回配置是否存在，不返回任何密钥内容。"
 },{headers:{"cache-control":"no-store"}});
}
