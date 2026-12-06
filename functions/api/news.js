const SOURCES=[
 {id:"sina",name:"新浪财经",url:"https://rss.sina.com.cn/roll/finance/hot_roll.xml",kind:"rss"},
 {id:"cctv",name:"央视财经",url:"https://finance.cctv.com/",kind:"html"},
 {id:"ths",name:"同花顺",url:"https://news.10jqka.com.cn/",kind:"html"},
 {id:"dzh",name:"大智慧",url:"https://www.gw.com.cn/",kind:"html"},
 {id:"eastmoney",name:"东方财富",url:"https://finance.eastmoney.com/",kind:"html"},
 {id:"taoguba",name:"淘股吧",url:"https://www.taoguba.com.cn/",kind:"html"},
 {id:"xueqiu",name:"雪球",url:"https://xueqiu.com/",kind:"html"}
];
const HEADERS={"User-Agent":"Mozilla/5.0 (compatible; AShareDailyBrief/1.0)","Accept":"text/html,application/rss+xml,application/xml;q=0.9,*/*;q=0.8"};
const FINANCE=/股市|A股|沪指|深成指|创业板|科创板|证券|金融|财经|经济|产业|政策|央行|证监会|交易所|上市公司|人工智能|半导体|机器人|新能源|汽车|消费|医药|地产|房地产|国资|国企|制造业|外贸|出口|投资|资本市场|涨停|跌停|板块|资金|市场|债券|基金|期货|宏观|财政|货币/;
function clean(s){return String(s||"").replace(/<!\[CDATA\[|\]\]>/g,"").replace(/<script[\s\S]*?<\/script>/gi," ").replace(/<style[\s\S]*?<\/style>/gi," ").replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/g," ").replace(/&amp;/g,"&").replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&#(\d+);/g,(_,n)=>String.fromCharCode(Number(n))).replace(/\s+/g," ").trim()}
function absolute(h,b){try{return new URL(h,b).href}catch{return""}}
function parseDate(s){if(!s)return"";const d=new Date(s);return Number.isNaN(+d)?"":d.toISOString()}
function parseRss(xml,source){
 const out=[],blocks=xml.match(/<(item|entry)\b[\s\S]*?<\/(?:item|entry)>/gi)||[];
 for(const b of blocks){const title=clean((b.match(/<title[^>]*>([\s\S]*?)<\/title>/i)||[])[1]);const link=clean((b.match(/<link[^>]*>([\s\S]*?)<\/link>/i)||[])[1]||(b.match(/<link[^>]*href=["']([^"']+)/i)||[])[1]);const raw=(b.match(/<(?:pubDate|published|updated|dc:date)[^>]*>([\s\S]*?)<\/(?:pubDate|published|updated|dc:date)>/i)||[])[1];const publishedAt=parseDate(clean(raw));if(title.length<8||!FINANCE.test(title))continue;out.push({title,url:absolute(link,source.url),publishedAt,source:source.name,sourceId:source.id})}
 return out;
}
function parseHtml(html,source){
 const out=[],seen=new Set(),re=/<a\b[^>]*href=["']([^"'#]+)["'][^>]*>([\s\S]*?)<\/a>/gi;let m;
 while((m=re.exec(html))!==null){const title=clean(m[2]),url=absolute(m[1],source.url);if(title.length<12||title.length>90||!FINANCE.test(title)||!url||!/^https?:/.test(url)||seen.has(url))continue;seen.add(url);out.push({title,url,publishedAt:"",source:source.name,sourceId:source.id})}
 return out.slice(0,30);
}
async function fetchSource(source){
 const r=await fetch(source.url,{headers:HEADERS,signal:AbortSignal.timeout(9000)});if(!r.ok)throw new Error("HTTP "+r.status);const body=await r.text();const items=source.kind==="rss"?parseRss(body,source):parseHtml(body,source);if(!items.length)throw new Error("页面未提取到可核验的财经标题");return items;
}
export async function onRequestGet(){
 const settled=await Promise.all(SOURCES.map(async s=>{try{const items=await fetchSource(s);return{source:s.name,ok:true,count:items.length,items}}catch(e){return{source:s.name,ok:false,count:0,error:e?.message||"采集失败",items:[]}}}));
 const all=settled.flatMap(x=>x.items);
 const seen=new Set(),items=[];
 for(const x of all){const key=x.title.replace(/[\s\p{P}]/gu,"");if(seen.has(key))continue;seen.add(key);items.push(x)}
 items.sort((a,b)=>(b.publishedAt||"").localeCompare(a.publishedAt||""));
 const okCount=settled.filter(x=>x.ok).length;
 return Response.json({ok:true,items:items.slice(0,60),sources:settled.map(({source,ok,count,error})=>({source,ok,count,error:error||""})),updatedAt:new Date().toISOString(),note:"这是各网站公开页面标题级汇总，不代表完整抓取全部栏目。没有明确发布时间的条目会标记“时间未显示”；请点原文核对正文。站点反爬、页面改版或访问限制会导致单站采集失败。",availableSources:okCount,totalSources:SOURCES.length},{headers:{"cache-control":"public, max-age=300"}});
}
