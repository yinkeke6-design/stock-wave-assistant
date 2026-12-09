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
