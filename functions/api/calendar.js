const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
const COUNTRY={US:"美国",CN:"中国",EU:"欧元区",GB:"英国",JP:"日本",AU:"澳大利亚",CA:"加拿大",KR:"韩国",CH:"瑞士",NZ:"新西兰"};
const TITLE={
 "Non-Farm Employment Change":"非农就业人数","Unemployment Rate":"失业率",
 "CPI y/y":"CPI同比","CPI m/m":"CPI环比","Core CPI y/y":"核心CPI同比","Core CPI m/m":"核心CPI环比",
 "Inflation Rate YoY":"通胀率同比","Inflation Rate MoM":"通胀率环比","Core Inflation Rate YoY":"核心通胀率同比","Core Inflation Rate MoM":"核心通胀率环比",
 "Interest Rate":"利率决议","Existing Home Sales":"成屋销售",
 "PPI m/m":"PPI环比","GDP q/q":"GDP季率","GDP y/y":"GDP同比",
 "Retail Sales m/m":"零售销售环比","Retail Sales y/y":"零售销售同比",
 "ISM Manufacturing PMI":"ISM制造业PMI","ISM Services PMI":"ISM服务业PMI",
 "Jobless Claims":"初请失业金人数","Fed Interest Rate Decision":"美联储利率决议",
 "FOMC Statement":"FOMC声明","FOMC Press Conference":"美联储主席新闻发布会",
 "ECB Interest Rate Decision":"欧洲央行利率决议","BoE Interest Rate Decision":"英国央行利率决议",
 "BoJ Interest Rate Decision":"日本央行利率决议","China CPI y/y":"中国CPI同比",
 "China GDP y/y":"中国GDP同比","China Retail Sales y/y":"中国零售销售同比",
 "China Industrial Production y/y":"中国工业增加值同比"
};
function beijingToday(){return new Date(Date.now()+8*3600000).toISOString().slice(0,10)}
function addDays(day,count){
 const [year,month,date]=day.split("-").map(Number);
 return new Date(Date.UTC(year,month-1,date+count)).toISOString().slice(0,10);
}
function partsInChina(timestamp){
 const dateParts=Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(timestamp)).map(part=>[part.type,part.value]));
 const time=new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date(timestamp));
 return {date:dateParts.year+"-"+dateParts.month+"-"+dateParts.day,time};
}
function clean(value){return String(value??"").replace(/<[^>]*>/g," ").replace(/&nbsp;/gi," ").replace(/&amp;/gi,"&").replace(/\s+/g," ").trim()}
async function fetchTradingView(start,end){
 const from=new Date(start+"T00:00:00+08:00").toISOString();
 const to=new Date(end+"T23:59:59+08:00").toISOString();
 const params=new URLSearchParams({from,to,countries:"CN,US,EU,GB,JP,AU,CA,KR"});
 const response=await fetch("https://economic-calendar.tradingview.com/events?"+params.toString(),{
  headers:{"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Origin":"https://www.tradingview.com","Referer":"https://www.tradingview.com/","Accept":"application/json"},
  signal:AbortSignal.timeout(15000),cf:{cacheTtl:300}
 });
 if(!response.ok)throw new Error("TradingView日历 HTTP "+response.status);
 const payload=await response.json();
 if(payload?.status!=="ok"||!Array.isArray(payload.result))throw new Error("TradingView日历响应结构异常");
 const items=[];
 for(const event of payload.result){
  const timestamp=Date.parse(event.date||"");
  if(!Number.isFinite(timestamp))continue;
  const local=partsInChina(timestamp);
  if(local.date<start||local.date>end)continue;
  const importance=Number(event.importance??0);
  if(importance<1)continue;
  const currency=String(event.country||"").toUpperCase();
  const country=COUNTRY[currency]||currency||"全球";
  const rawTitle=clean(event.title||"");
  if(!rawTitle)continue;
  let title=(TITLE[rawTitle]||rawTitle);if(currency==="CN"&&rawTitle==="Inflation Rate YoY")title="CPI同比";
  const actual=clean(event.actual||""),forecast=clean(event.forecast||""),previous=clean(event.previous||"");
  const details=[];
  if(previous)details.push("前值 "+previous);
  if(forecast)details.push("预期 "+forecast);
  if(actual)details.push("实际 "+actual);
  if(!details.length)details.push("待公布");
  items.push({
   date:local.date,dateLabel:local.date,timeLabel:local.time,publishedAt:new Date(timestamp).toISOString(),
   country,title,type:"经济指标",importance,
   importanceLabel:importance>=2?"高":"中",star:importance>=2?4:3,
   actual,consensus:forecast,previous,unit:clean(event.unit||""),
   details:details.join(" / "),source:"TradingView经济日历",
   sourceId:"tradingview_calendar",url:event.url||"https://www.tradingview.com/economic-calendar/"
  });
 }
 return items;
}
export async function onRequestGet({request}){
 const url=new URL(request.url);
 const start=(url.searchParams.get("date")||beijingToday()).slice(0,10);
 if(!/^20\d{2}-\d{2}-\d{2}$/.test(start))return json({ok:false,error:"日期格式应为 YYYY-MM-DD",items:[],sources:[]},400);
 const end=addDays(start,1);
 try{
  const items=await fetchTradingView(start,end);
  const unique=[...new Map(items.map(item=>[item.date+"|"+item.timeLabel+"|"+item.country+"|"+item.title,item])).values()];
  unique.sort((a,b)=>a.date.localeCompare(b.date)||a.timeLabel.localeCompare(b.timeLabel)||b.importance-a.importance);
  return json({
   ok:true,source:"TradingView公开经济日历",dateRange:{start,end},
   items:unique.slice(0,40),totalItems:unique.length,
   sources:[{source:"TradingView经济日历",ok:true,count:unique.length,error:""}],
   note:"查询北京时间今日及次日，覆盖中国、美国、欧元区、英国、日本、澳大利亚、加拿大和韩国；只展示中高重要性事件。实际值/预期值为空表示尚未公布，不补造。"
  });
 }catch(error){
  return json({ok:false,source:"TradingView公开经济日历",dateRange:{start,end},items:[],totalItems:0,sources:[{source:"TradingView经济日历",ok:false,count:0,error:error?.message||"请求失败"}],error:error?.message||"财经日历读取失败"},502);
 }
}
