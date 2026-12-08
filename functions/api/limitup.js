const API="https://push2ex.eastmoney.com";
const UT="7eea3edcaed734bea9cbfc24409ed989";
const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/"};
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
const cnDate=(d=new Date())=>new Date(d.getTime()+8*3600*1000).toISOString().slice(0,10).replace(/-/g,"");
function shiftDate(date,days){const d=new Date(date.slice(0,4)+"-"+date.slice(4,6)+"-"+date.slice(6,8)+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+days);return d.toISOString().slice(0,10).replace(/-/g,"")}
async function pool(kind,date){
 const endpoint=kind==="zt"?"getTopicZTPool":kind==="dt"?"getTopicDTPool":"getTopicZBPool";
 const sort=kind==="dt"?"fund:asc":"fbt:asc";
 const url=API+"/"+endpoint+"?ut="+UT+"&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort="+encodeURIComponent(sort)+"&date="+date+"&_="+Date.now();
 const r=await fetch(url,{headers,signal:AbortSignal.timeout(12000)});
 if(!r.ok)throw new Error(endpoint+" HTTP "+r.status);
 const j=await r.json();
 if(!j||!j.data)throw new Error(endpoint+" 未返回 data");
 return{total:Number(j.data.tc)||0,items:Array.isArray(j.data.pool)?j.data.pool:[]};
}
function normalize(x){return{code:String(x.c||""),name:String(x.n||""),industry:String(x.hybk||"未提供行业"),boards:Number(x.lbc)||1,change:Number(x.zdp)/100||0,price:Number(x.p)/1000||0,firstSeal:x.fbt?String(x.fbt):"",lastSeal:x.lbt?String(x.lbt):"",sealAmount:Number(x.fund)||0,turnover:Number(x.amount)||0,turnoverRate:Number(x换手)||0}}
export async function onRequestGet(){
 const today=cnDate();let date=today,zt,dt,zb,lastError="";
 for(let i=0;i<=8;i++){
  date=shiftDate(today,-i);
  try{const v=await pool("zt",date);if(v.total>0||v.items.length){zt=v;break}}catch(e){lastError=e.message}
 }
 if(!zt)return json({ok:false,error:"最近9个自然日未取得有效涨停池"+(lastError?"："+lastError:""),source:"东方财富涨停池"},502);
 const results=await Promise.allSettled([pool("dt",date),pool("zb",date)]);
 dt=results[0].status==="fulfilled"?results[0].value:{total:0,items:[]};
 zb=results[1].status==="fulfilled"?results[1].value:{total:0,items:[]};
 const items=zt.items.map(x=>({code:String(x.c||""),name:String(x.n||""),industry:String(x.hybk||"未提供行业"),boards:Math.max(1,Number(x.lbc)||1),change:Number(x.zdp)/100||0,price:Number(x.p)/1000||0,firstSeal:x.fbt?String(x.fbt):"",lastSeal:x.lbt?String(x.lbt):"",sealAmount:Number(x.fund)||0,turnover:Number(x.amount)||0})).filter(x=>x.code&&x.name);
 const byIndustry=new Map();
 for(const x of items){const key=x.industry||"未提供行业";if(!byIndustry.has(key))byIndustry.set(key,[]);byIndustry.get(key).push(x)}
 const industries=[...byIndustry.entries()].map(([name,list])=>({name,count:list.length,leaders:list.sort((a,b)=>b.boards-a.boards||b.sealAmount-a.sealAmount).slice(0,4).map(x=>({name:x.name,code:x.code,boards:x.boards}))})).sort((a,b)=>b.count-a.count);
 const ladder=[...items].sort((a,b)=>b.boards-a.boards||b.sealAmount-a.sealAmount);
 const maxBoards=ladder[0]?.boards||0;
 const boardDistribution=[...new Set(items.map(x=>x.boards))].sort((a,b)=>b-a).map(n=>({boards:n,count:items.filter(x=>x.boards===n).length,stocks:items.filter(x=>x.boards===n).slice(0,12).map(x=>({name:x.name,code:x.code,industry:x.industry}))}));
 const totalLimit=zt.total||items.length,totalBroken=zb.total||zb.items.length,totalDown=dt.total||dt.items.length;
 const sealRate=totalLimit+totalBroken?Number((totalLimit/(totalLimit+totalBroken)*100).toFixed(1)):null;
 return json({ok:true,date:"20"+date.slice(2,4)+"-"+date.slice(4,6)+"-"+date.slice(6,8),requestedDate:"20"+today.slice(2,4)+"-"+today.slice(4,6)+"-"+today.slice(6,8),isLatestTradingDay:date===today,totalLimit,totalDown,totalBroken,sealRate,maxBoards,items,industries,boardDistribution,ladder:ladder.slice(0,30),source:"东方财富公开涨停池 / 跌停池 / 炸板池",note:"涨停/跌停/炸板数量采用接口 total 字段；个股明细受 pagesize 限制。行业分布按涨停个股 hybk 行业归属统计，不等同概念题材分类。封板率按涨停数/(涨停数+炸板数)计算；若接口统计口径不同请以交易所/终端复核。连板数来自涨停池 lbc 字段。",warnings:[...(results[0].status==="rejected"?["跌停池接口未取到："+String(results[0].reason?.message||results[0].reason)]:[]),...(results[1].status==="rejected"?["炸板池接口未取到："+String(results[1].reason?.message||results[1].reason)]:[])]});
}
