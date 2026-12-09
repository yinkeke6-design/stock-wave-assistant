const BASE="https://e0430d16720e4211b5e072c26205c890.z3c.jin10.com";
const HEADERS={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Accept":"application/json",
 "Accept-Encoding":"identity",
 "Connection":"close",
 "Referer":"https://rili.jin10.com/",
 "x-app-id":"sKKYe29sFuJaeOCJ",
 "x-version":"2.0"
};
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function beijingToday(){
 return new Date(Date.now()+8*3600000).toISOString().slice(0,10);
}
function addDays(day,count){
 const [year,month,date]=day.split("-").map(Number);
 return new Date(Date.UTC(year,month-1,date+count)).toISOString().slice(0,10);
}
function beijingIso(value,day){
 const text=String(value||"");
 const match=text.match(/(20\d{2})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})(?::(\d{2}))?/);
 if(match)return new Date(Date.UTC(+match[1],+match[2]-1,+match[3],+match[4]-8,+match[5],+(match[6]||0))).toISOString();
 return new Date(day+"T00:00:00+08:00").toISOString();
}
function clean(value){
 return String(value??"").replace(/<[^>]*>/g," ").replace(/&nbsp;/gi," ").replace(/&amp;/gi,"&").replace(/\s+/g," ").trim();
}
async function fetchDay(day,endpoint){
 const url=BASE+"/"+endpoint+"?date="+encodeURIComponent(day)+"&category=cj";
 let lastError;
 for(let attempt=0;attempt<2;attempt++){
  try{
   const response=await fetch(url,{headers:HEADERS,signal:AbortSignal.timeout(12000),cf:{cacheTtl:300}});
   if(!response.ok)throw new Error("HTTP "+response.status);
   const payload=await response.json();
   if(Array.isArray(payload))return payload;
   if(Array.isArray(payload?.data))return payload.data;
   throw new Error("金十日历响应结构异常");
  }catch(error){
   lastError=error;
   if(attempt===1)break;
   await delay(800);
  }
 }
 throw lastError||new Error("金十日历请求失败");
}
function normalize(item,day,type){
 const pubTime=String(item.pub_time||"").trim();
 const country=clean(item.country||"全球");
 const title=clean(type==="indicator"?(item.indicator_name||item.name):(item.event_name||item.name||item.event_content||item.content));
 if(!title)return null;
 const star=Math.max(0,Math.min(5,Number(item.star??item.importance??(type==="event"?2:0))||0));
 const importanceLabel=star>=4?"高":star===3?"中":"低";
 const actual=clean(item.actual||"");
 const consensus=clean(item.consensus||"");
 const previous=clean(item.previous||"");
 const revised=clean(item.revised||"");
 const locked=Boolean(item.lock)||[actual,consensus,previous].every(value=>!value);
 const parts=[];
 if(previous)parts.push("前值 "+previous);
 if(consensus)parts.push("预期 "+consensus);
 if(actual)parts.push("实际 "+actual);
 if(revised)parts.push("修正 "+revised);
 if(!parts.length)parts.push(locked?"数值未开放":"关注公布");
 return {
  date:day,dateLabel:day,timeLabel:pubTime?pubTime.slice(11,16):"全天",
  publishedAt:beijingIso(pubTime,day),
  country,title,type:type==="indicator"?"经济指标":"重大事件",
  star,importanceLabel,actual,consensus,previous,revised,
  unit:clean(item.unit||""),timePeriod:clean(item.time_period||""),
  details:parts.join(" / "),
  source:"金十财经日历",sourceId:"jin10_calendar",
  url:"https://rili.jin10.com/"
 };
}
const FF_COUNTRY={USD:"美国",CNY:"中国",EUR:"欧元区",GBP:"英国",JPY:"日本",AUD:"澳大利亚",CAD:"加拿大",CHF:"瑞士",NZD:"新西兰",KRW:"韩国",HKD:"中国香港",TWD:"中国台湾",INR:"印度",BRL:"巴西",SGD:"新加坡"};
const FF_TITLE={
 "Non-Farm Employment Change":"非农就业人数","Unemployment Rate":"失业率",
 "CPI y/y":"CPI同比","CPI m/m":"CPI环比","Core CPI y/y":"核心CPI同比","Core CPI m/m":"核心CPI环比",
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
async function fetchForexFactory(start,end){
 const response=await fetch("https://nfs.faireconomy.media/ff_calendar_thisweek.json",{
  headers:{"User-Agent":"Mozilla/5.0","Accept":"application/json","Referer":"https://www.forexfactory.com/"},
  signal:AbortSignal.timeout(12000),cf:{cacheTtl:300}
 });
 if(!response.ok)throw new Error("ForexFactory HTTP "+response.status);
 const payload=await response.json();
 const list=Array.isArray(payload)?payload:(Array.isArray(payload?.events)?payload.events:[]);
 if(!list.length)throw new Error("ForexFactory日历没有返回事件数组");
 const items=[];
 for(const item of list){
  const timestamp=Date.parse(item.date||item.datetime||item.time||"");
  if(!Number.isFinite(timestamp))continue;
  const dateParts=Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(timestamp)).map(part=>[part.type,part.value]));
  const date=dateParts.year+"-"+dateParts.month+"-"+dateParts.day;
  if(date<start||date>end)continue;
  const impact=String(item.impact||item.Impact||"").toLowerCase();
  if(!impact.includes("high")&&!impact.includes("medium"))continue;
  const currency=String(item.currency||item.country||"").toUpperCase();
  const country=FF_COUNTRY[currency]||currency||"全球";
  const rawTitle=String(item.title||item.event||item.name||"").trim();
  if(!rawTitle)continue;
  const translated=FF_TITLE[rawTitle]||rawTitle;
  const title=country+" "+translated;
  const timeLabel=new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date(timestamp));
  const actual=clean(item.actual||""),forecast=clean(item.forecast||""),previous=clean(item.previous||"");
  const parts=[];
  if(previous)parts.push("前值 "+previous);
  if(forecast)parts.push("预期 "+forecast);
  if(actual)parts.push("实际 "+actual);
  if(!parts.length)parts.push("待公布");
  const star=impact.includes("high")?4:3;
  items.push({
   date,dateLabel:date,timeLabel,publishedAt:new Date(timestamp).toISOString(),
   country,title,type:"经济指标",star,importanceLabel:star===4?"高":"中",
   actual,consensus:forecast,previous,revised:"",unit:"",
   details:parts.join(" / "),source:"Forex Factory（备用）",
   sourceId:"forexfactory_calendar",url:item.url||"https://www.forexfactory.com/calendar"
  });
 }
 return items;
}
export async function onRequestGet({request}){
 const url=new URL(request.url);
 const start=(url.searchParams.get("date")||beijingToday()).slice(0,10);
 if(!/^20\d{2}-\d{2}-\d{2}$/.test(start))return json({ok:false,error:"日期格式应为 YYYY-MM-DD",items:[],sources:[]},400);
 const days=[start,addDays(start,1)];
 const items=[],status={indicator:{ok:0,failed:0,count:0},event:{ok:0,failed:0,count:0}},errors=[];
 let calls=0;
 for(const day of days){
  for(const [endpoint,type] of [["get/data","indicator"],["get/event","event"]]){
   if(calls>0)await delay(1100);
   calls++;
   try{
    const rows=await fetchDay(day,endpoint);
    status[type].ok++;
    const normalized=rows.map(item=>normalize(item,day,type)).filter(Boolean);
    status[type].count+=normalized.length;
    items.push(...normalized);
   }catch(error){
    status[type].failed++;
    errors.push(day+" "+endpoint+": "+(error?.message||"请求失败"));
   }
  }
 }
 const allowedCountries=new Set(["中国","美国","欧元区","英国","日本","韩国","加拿大","澳大利亚","全球"]);
 const filtered=items.filter(item=>allowedCountries.has(item.country)&&item.star>=2);
 const unique=[...new Map(filtered.map(item=>[item.date+"|"+item.timeLabel+"|"+item.country+"|"+item.title,item])).values()];
 unique.sort((a,b)=>a.date.localeCompare(b.date)||a.timeLabel.localeCompare(b.timeLabel)||b.star-a.star);
 const sources=[
  {source:"金十经济指标",ok:status.indicator.ok>0,count:status.indicator.count,failed:status.indicator.failed},
  {source:"金十重大事件",ok:status.event.ok>0,count:status.event.count,failed:status.event.failed}
 ];
 if(!items.length){
  try{const fallback=await fetchForexFactory(start,days[1]);items.push(...fallback);sources.push({source:"Forex Factory备用",ok:true,count:fallback.length,failed:0});}
  catch(error){sources.push({source:"Forex Factory备用",ok:false,count:0,failed:1,error:error?.message||"请求失败"});errors.push("Forex Factory: "+(error?.message||"请求失败"));}
 }
 return json({
  ok:sources.some(source=>source.ok),
  source:"金十财经日历",
  dateRange:{start,end:days[1]},
  items:unique.slice(0,40),
  totalItems:unique.length,
  sources,
  errors,
  note:"查询北京时间今日及次日；只展示主要经济体且重要性至少2星的事件。金十免费数据的实际值/预期值可能锁定，未返回时显示未开放，不补造数值。"
 });
}
