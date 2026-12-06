const API="https://datacenter-web.eastmoney.com/api/data/v1/get";
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"public, max-age=300"}});
export async function onRequestGet(){
 try{
  const now=new Date(Date.now()+8*3600*1000),date=now.toISOString().slice(0,10);
  const params=new URLSearchParams({reportName:"RPT_DAILYBILLBOARD_DETAILS",columns:"SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,CLOSE_PRICE,CHANGE_RATE,TURNOVERRATE,NET_BUY_AMT,BUY_AMT,SELL_AMT,EXPLANATION",filter:"(TRADE_DATE='"+date+"')",pageNumber:"1",pageSize:"100",sortColumns:"NET_BUY_AMT",sortTypes:"-1",source:"WEB",client:"WEB"});
  const r=await fetch(API+"?"+params,{headers:{"User-Agent":"Mozilla/5.0","Referer":"https://data.eastmoney.com/"},signal:AbortSignal.timeout(15000)});
  if(!r.ok)throw new Error("数据源 HTTP "+r.status);
  const j=await r.json();if(!Array.isArray(j?.result?.data))throw new Error("数据源未返回龙虎榜记录");
  const items=j.result.data.map(x=>({code:String(x.SECURITY_CODE||""),name:String(x.SECURITY_NAME_ABBR||""),date:String(x.TRADE_DATE||"").slice(0,10),change:Number(x.CHANGE_RATE)||0,net:Number(x.NET_BUY_AMT)||0,buy:Number(x.BUY_AMT)||0,sell:Number(x.SELL_AMT)||0,reason:String(x.EXPLANATION||"")})).filter(x=>x.code&&x.name).sort((a,b)=>b.net-a.net).slice(0,20);
  return json({ok:true,date,items,source:"东方财富龙虎榜公开数据",note:items.length?"按当日净买入额排序；席位明细需进一步核验。":"当日暂无已披露龙虎榜记录，或尚未更新。"});
 }catch(e){return json({ok:false,error:"龙虎榜暂不可用："+(e.message||"未知错误")},502)}
}