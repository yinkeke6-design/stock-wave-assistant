const BASE="https://push2.eastmoney.com";
const headers={"User-Agent":"Mozilla/5.0","Referer":"https://quote.eastmoney.com/"};
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"public, max-age=300"}});
async function get(url){const r=await fetch(url,{headers,signal:AbortSignal.timeout(12000)});if(!r.ok)throw new Error("行情源 HTTP "+r.status);return r.json()}
export async function onRequestGet(){
 try{
  const boardUrl=BASE+"/api/qt/clist/get?pn=1&pz=30&po=1&np=1&fid=f62&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3,f62,f184,f164";
  const stockUrl=BASE+"/api/qt/clist/get?pn=1&pz=30&po=1&np=1&fid=f164&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=f12,f14,f2,f3,f62,f164,f184";
  const [b,s]=await Promise.all([get(boardUrl),get(stockUrl)]);
  const map=x=>(x?.data?.diff||[]).map(v=>({code:String(v.f12||""),name:String(v.f14||""),price:Number(v.f2)||0,change:Number(v.f3)||0,net5:Number(v.f164),netToday:Number(v.f62),ratio:Number(v.f184)})).filter(v=>v.code&&v.name);
  const boards=map(b).filter(v=>Number.isFinite(v.netToday)).sort((a,b)=>b.netToday-a.netToday).slice(0,10);
  const stocks=map(s).filter(v=>Number.isFinite(v.net5)).sort((a,b)=>b.net5-a.net5).slice(0,12);
  if(!boards.length&&!stocks.length)throw new Error("资金流数据字段暂不可识别");
  return json({ok:true,boards,stocks,updatedAt:new Date().toISOString(),source:"东方财富公开行情接口",note:"净流入为行情接口统计口径，不代表真实成交资金全貌；5日字段若数据源未提供则不展示。金额单位：元。"});
 }catch(e){return json({ok:false,error:"资金动向暂不可用："+(e.message||"未知错误")},502)}
}