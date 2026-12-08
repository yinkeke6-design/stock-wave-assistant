const SOURCES=[
 {id:"sina",name:"新浪财经",url:"https://rss.sina.com.cn/roll/finance/hot_roll.xml",kind:"rss"},
 {id:"cctv",name:"央视财经",url:"https://finance.cctv.com/",kind:"html"},
 {id:"cctv_xwlb",name:"央视新闻联播",url:"https://tv.cctv.com/lm/xwlb/",kind:"html"},
 {id:"ths",name:"同花顺",url:"https://news.10jqka.com.cn/",kind:"html"},
 {id:"dzh",name:"大智慧",url:"https://www.gw.com.cn/",kind:"html"},
 {id:"eastmoney",name:"东方财富",url:"https://finance.eastmoney.com/",kind:"html"},
 {id:"taoguba",name:"淘股吧",url:"https://www.taoguba.com.cn/",kind:"html"},
 {id:"xueqiu",name:"雪球",url:"https://xueqiu.com/",kind:"html"}
];
const HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Accept":"text/html,application/rss+xml,application/xml;q=0.9,*/*;q=0.8"};
const FINANCE=/股市|A股|沪指|深成指|创业板|科创板|证券|金融|财经|经济|产业|政策|央行|证监会|交易所|上市公司|人工智能|半导体|机器人|新能源|汽车|消费|医药|地产|房地产|国资|国企|制造业|外贸|出口|投资|资本市场|涨停|跌停|板块|资金|市场|债券|基金|期货|宏观|财政|货币|IPO|并购|重组|分红|业绩|订单/;
const BAD=/查看详情|下载客户端|手机版|电脑版|开户|广告|推广|登录|注册|专题|专栏|直播|视频|财经新观察|金融新解/;
function clean(s){return String(s||"").replace(/<!\[CDATA\[|\]\]>/g,"").replace(/<script[\s\S]*?<\/script>/gi," ").replace(/<style[\s\S]*?<\/style>/gi," ").replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/g," ").replace(/&amp;/g,"&").replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&#(\d+);/g,(_,n)=>String.fromCharCode(Number(n))).replace(/\s+/g," ").trim()}
function absolute(h,b){try{return new URL(h,b).href}catch{return""}}
function dateFromText(s){if(!s)return"";const m=String(s).match(/(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})/);if(m){const d=new Date(Date.UTC(+m[1],+m[2]-1,+m[3]));return Number.isNaN(+d)?"":d.toISOString()}const d=new Date(s);return Number.isNaN(+d)?"":d.toISOString()}
function dateFromUrl(url){const u=String(url);let m=u.match(/\/(20\d{2})\/(\d{2})\/(\d{2})\//)||u.match(/[?&](?:date|time)=(20\d{2})[-/]?(\d{2})[-/]?(\d{2})/);if(m)return dateFromText(m[1]+"-"+m[2]+"-"+m[3]);m=u.match(/(?:ARTI|VID)[A-Za-z0-9_-]*?(\d{6})(?:\.shtml|\.html|$)/i)||u.match(/(20\d{6,8})/);if(m){let v=m[1];if(v.length===6)v="20"+v;return dateFromText(v.slice(0,4)+"-"+v.slice(4,6)+"-"+v.slice(6,8))}return""}
function articleUrl(source,url){try{const u=new URL(url),p=u.pathname.toLowerCase();if(!["http:","https:"].includes(u.protocol))return false;switch(source.id){case"cctv":return /\/20\d{2}\/\d{2}\/\d{2}\/(?:arti|vide)/i.test(p);case"eastmoney":return /\/a\/20\d{12,}/i.test(p);case"dzh":return /\/(?:news|article|stock|finance)\//i.test(p)&&!/(pay|mall|download)/i.test(p);case"ths":return /\/(?:news|article|flash|stock|market)\//i.test(p)||/news\.10jqka\.com\.cn\/(?:\d{8}|\w+\/)/i.test(u.href);case"taoguba":return /\/(?:new|article|topic|blog)\//i.test(p);case"xueqiu":return /\/(?:\d+|[A-Z]{1,6})\//i.test(p)&&!/^\/(?:$|today|hot|status)/i.test(p);case"sina":return /finance\.sina\.com\.cn|stock\.sina\.com\.cn/i.test(u.hostname)&&/\/(?:20\d{2}|roll|stock|market)\//i.test(p);default:return p.length>8}}catch{return false}}
function makeItem(title,url,publishedAt,source){return{title,url,publishedAt:publishedAt||dateFromUrl(url),source:source.name,sourceId:source.id}}
function parseRss(xml,source){const out=[],blocks=xml.match(/<(item|entry)\b[\s\S]*?<\/(?:item|entry)>/gi)||[];for(const b of blocks){const title=clean((b.match(/<title[^>]*>([\s\S]*?)<\/title>/i)||[])[1]);const link=clean((b.match(/<link[^>]*>([\s\S]*?)<\/link>/i)||[])[1]||(b.match(/<link[^>]*href=["']([^"']+)/i)||[])[1]);const raw=(b.match(/<(?:pubDate|published|updated|dc:date)[^>]*>([\s\S]*?)<\/(?:pubDate|published|updated|dc:date)>/i)||[])[1];const url=absolute(link,source.url);const publishedAt=dateFromText(clean(raw))||dateFromUrl(url);if(title.length<8||!FINANCE.test(title)||BAD.test(title)||!articleUrl(source,url))continue;out.push(makeItem(title,url,publishedAt,source))}return out}
function parseHtml(html,source){const out=[],seen=new Set(),re=/<a\b[^>]*href=["']([^"'#]+)["'][^>]*>([\s\S]*?)<\/a>/gi;let m;while((m=re.exec(html))!==null){const title=clean(m[2]),url=absolute(m[1],source.url);if(title.length<12||title.length>100||!FINANCE.test(title)||BAD.test(title)||!articleUrl(source,url)||seen.has(url))continue;seen.add(url);const context=html.slice(Math.max(0,m.index-900),Math.min(html.length,re.lastIndex+900));const dateMatch=context.match(/20\d{2}[-年/]\d{1,2}[-月/]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{2})?/);out.push(makeItem(title,url,dateFromText(dateMatch?.[0])||dateFromUrl(url),source))}return out.slice(0,30)}
async function fetchSource(source){const r=await fetch(source.url,{headers:HEADERS,signal:AbortSignal.timeout(9000)});if(!r.ok)throw new Error("HTTP "+r.status);const body=await r.text();const items=source.kind==="rss"?parseRss(body,source):parseHtml(body,source);if(!items.length)throw new Error("未提取到符合条件的新闻文章（已过滤广告、首页导航和非文章链接）");return items}
export async function onRequestGet(){
 const settled=await Promise.all(SOURCES.map(async s=>{try{const items=await fetchSource(s);return{source:s.name,ok:true,count:items.length,items}}catch(e){return{source:s.name,ok:false,count:0,error:e?.message||"采集失败",items:[]}}}));
 const all=settled.flatMap(x=>x.items),now=Date.now(),fresh=all.filter(x=>!x.publishedAt||now-Date.parse(x.publishedAt)<=8*86400000);
 const seen=new Set(),items=[];for(const x of fresh){const key=x.title.replace(/[\s\p{P}]/gu,"");if(seen.has(key))continue;seen.add(key);items.push(x)}
 items.sort((a,b)=>(b.publishedAt||"").localeCompare(a.publishedAt||""));
 const okCount=settled.filter(x=>x.ok).length;
 return Response.json({ok:true,items:items.slice(0,60),sources:settled.map(({source,ok,count,error})=>({source,ok,count,error:error||""})),updatedAt:new Date().toISOString(),note:"已过滤推广、导航和非文章链接；晚间版应在北京时间20:00后刷新，并纳入央视新闻联播公开报道与晚间公告。优先保留近8天新闻；只有日期而无时分的条目不补造发布时间。此接口只采集公开页面可见标题，不代表完整栏目；网站反爬或改版会导致单站失败。",availableSources:okCount,totalSources:SOURCES.length},{headers:{"cache-control":"no-store, no-cache, must-revalidate"}});
}
