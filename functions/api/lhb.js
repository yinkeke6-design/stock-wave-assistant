const API="https://datacenter-web.eastmoney.com/api/data/v1/get";
const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://data.eastmoney.com/"};
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
const cnDate=()=>new Date(Date.now()+8*3600*1000).toISOString().slice(0,10);
function shiftDate(date,days){const d=new Date(date+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+days);return d.toISOString().slice(0,10)}
async function report(params,maxPages=20){
 const fetchPage=async(page)=>{
  const u=new URL(API);for(const [k,v] of Object.entries({...params,pageNumber:page}))u.searchParams.set(k,String(v));
  const r=await fetch(u,{headers,signal:AbortSignal.timeout(14000)});
  if(!r.ok)throw new Error("数据中心 HTTP "+r.status);
  const j=await r.json();if(!j?.result||!Array.isArray(j.result.data))throw new Error(j?.message||"返回结构不符");
  return {rows:j.result.data,pages:Math.max(1,Number(j.result.pages)||1),count:Number(j.result.count)||0};
 };
 const first=await fetchPage(1),pages=Math.min(first.pages,maxPages),rows=[...first.rows];
 for(let page=2;page<=pages;page++){const next=await fetchPage(page);rows.push(...next.rows)}
 rows.meta={pagesFetched:pages,totalPages:first.pages,totalCount:first.count,truncated:first.pages>maxPages};
 return rows;
}
export async function onRequestGet(){
 const today=cnDate();let date=today,stocks=[],lastError="";
 for(let i=0;i<=8;i++){
  date=shiftDate(today,-i);
  try{
   stocks=await report({reportName:"RPT_DAILYBILLBOARD_DETAILSNEW",columns:"SECURITY_CODE,SECUCODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLAIN,CLOSE_PRICE,CHANGE_RATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,TURNOVERRATE,EXPLANATION",filter:"(TRADE_DATE='"+date+"')",pageNumber:1,pageSize:500,sortColumns:"BILLBOARD_NET_AMT",sortTypes:"-1",source:"WEB",client:"WEB"});
   if(stocks.length)break;
  }catch(e){lastError=e.message}
 }
 if(!stocks.length)return json({ok:false,error:"最近9个自然日没有取得龙虎榜记录"+(lastError?"："+lastError:"")},502);
 const [orgResult,deptResult]=await Promise.allSettled([
  report({reportName:"RPT_ORGANIZATION_TRADE_DETAILS",columns:"ALL",filter:"(TRADE_DATE>=\'"+date+"\')(TRADE_DATE<=\'"+date+"\')",pageNumber:1,pageSize:500,sortColumns:"NET_BUY_AMT,TRADE_DATE,SECURITY_CODE",sortTypes:"-1,-1,1",source:"WEB",client:"WEB"}),
  report({reportName:"RPT_OPERATEDEPT_ACTIVE",columns:"ALL",filter:"(ONLIST_DATE>=\'"+date+"\')(ONLIST_DATE<=\'"+date+"\')",pageNumber:1,pageSize:5000,sortColumns:"TOTAL_NETAMT,ONLIST_DATE,OPERATEDEPT_CODE",sortTypes:"-1,-1,1",source:"WEB",client:"WEB"})
 ]);
 const grouped=new Map();for(const x of stocks){const code=String(x.SECURITY_CODE||""),name=String(x.SECURITY_NAME_ABBR||"");if(!code||!name)continue;const key=code+"|"+String(x.TRADE_DATE||"").slice(0,10);const reason=String(x.EXPLANATION||x.EXPLAIN||"");const old=grouped.get(key);if(!old){grouped.set(key,{code,name,date:String(x.TRADE_DATE||"").slice(0,10),change:Number(x.CHANGE_RATE)||0,net:Number(x.BILLBOARD_NET_AMT)||0,buy:Number(x.BILLBOARD_BUY_AMT)||0,sell:Number(x.BILLBOARD_SELL_AMT)||0,turnoverRate:Number(x.TURNOVERRATE)||0,reasons:reason?[reason]:[]})}else if(reason&&!old.reasons.includes(reason))old.reasons.push(reason)}const items=[...grouped.values()].map(x=>({...x,reason:x.reasons.join("；")})).sort((a,b)=>b.net-a.net).slice(0,30);
 const institutions=orgResult.status==="fulfilled"?orgResult.value.map(x=>({code:String(x.SECURITY_CODE||""),name:String(x.SECURITY_NAME_ABBR||""),date:String(x.TRADE_DATE||"").slice(0,10),buyTimes:Number(x.BUY_TIMES)||0,sellTimes:Number(x.SELL_TIMES)||0,buy:Number(x.BUY_AMT)||0,sell:Number(x.SELL_AMT)||0,net:Number(x.NET_BUY_AMT)||0,reason:String(x.EXPLANATION||"")})).filter(x=>x.code&&x.name).sort((a,b)=>b.net-a.net).slice(0,30):[];
 const departments=deptResult.status==="fulfilled"?deptResult.value.map(x=>({name:String(x.OPERATEDEPT_NAME||""),date:String(x.ONLIST_DATE||"").slice(0,10),buyStocks:String(x.SECURITY_NAME_ABBR||""),buyCount:Number(x.BUYER_APPEAR_NUM)||0,sellCount:Number(x.SELLER_APPEAR_NUM)||0,buy:Number(x.TOTAL_BUYAMT)||0,sell:Number(x.TOTAL_SELLAMT)||0,net:Number(x.TOTAL_NETAMT)||0,org:String(x.ORG_NAME_ABBR||"")})).filter(x=>x.name).sort((a,b)=>b.net-a.net).slice(0,30):[];
 const warnings=[];
 if(orgResult.status==="fulfilled"&&orgResult.value.meta?.truncated)warnings.push("机构专用席位数据超过分页保护上限，当前为部分数据");\n if(deptResult.status==="fulfilled"&&deptResult.value.meta?.truncated)warnings.push("活跃营业部数据超过分页保护上限，当前为部分数据");\n if(orgResult.status==="rejected")warnings.push("机构专用席位统计请求失败："+String(orgResult.reason?.message||orgResult.reason));else if(!institutions.length)warnings.push("机构专用席位接口请求成功但返回0条有效记录；不能解释为机构净买入为0");
 if(deptResult.status==="rejected")warnings.push("活跃营业部统计请求失败："+String(deptResult.reason?.message||deptResult.reason));else if(!departments.length)warnings.push("活跃营业部接口请求成功但返回0条有效记录；不能解释为营业部交易为0");
 return json({ok:true,date,requestedDate:today,items,institutions,departments,pagination:{stocks:stocks.meta||null,institutions:orgResult.status==="fulfilled"?orgResult.value.meta:null,departments:deptResult.status==="fulfilled"?deptResult.value.meta:null},source:"东方财富龙虎榜公开数据中心",warnings,note:"个股龙虎榜汇总、机构专用席位日统计、活跃营业部日汇总分开呈现。机构数据按个股汇总机构席位买卖额及席位次数；营业部数据为营业部当日总额，BUY_STOCK仅为关联股票字段，不能据此推断每只股票的单席位买卖金额。"});
}
