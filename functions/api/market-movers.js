const BASE="https://push2.eastmoney.com";
const HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/"};
const MARKETS="m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23";
const FIELDS="f12,f14,f2,f3,f6,f8,f13";
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"public, max-age=60"}});
async function fetchSide(order){
 const url=BASE+"/api/qt/clist/get?pn=1&pz=100&po="+order+"&np=1&ut=7eea3edcaed734bea9cbfc24409ed989&fltt=2&invt=2&fid=f3&fs="+encodeURIComponent(MARKETS)+"&fields="+FIELDS+"&_="+Date.now();
 const response=await fetch(url,{headers:HEADERS,signal:AbortSignal.timeout(12000)});
 if(!response.ok)throw new Error("东方财富涨跌幅榜 HTTP "+response.status);
 const payload=await response.json(),data=payload?.data;
 if(!data||!Array.isArray(data.diff))throw new Error("涨跌幅榜返回结构异常");
 return {total:Number(data.total)||0,items:data.diff.map(x=>({
  code:String(x.f12||""),name:String(x.f14||""),price:Number(x.f2)||0,
  changePct:Number(x.f3),amount:Number(x.f6)||0,turnoverPct:Number(x.f8)||0,
  market:Number(x.f13)
 })).filter(x=>/^\d{6}$/.test(x.code)&&x.name&&Number.isFinite(x.changePct))};
}
export async function onRequestGet(){
 try{
  const [up,down]=await Promise.all([fetchSide(1),fetchSide(0)]);
  const excluded=(x)=>/^(200|900)/.test(x.code);
  const advancers=up.items.filter(x=>!excluded(x)).slice(0,100);
  const decliners=down.items.filter(x=>!excluded(x)).slice(0,100);
  return json({ok:true,advancers,decliners,totals:{advancers:up.total,decliners:down.total},
   updatedAt:new Date().toISOString(),source:"东方财富公开沪深A股涨跌幅榜",
   note:"分别按涨幅降序和升序抓取各100只沪深A股；仅代表榜单截面，不含完整全市场历史。涨跌幅是现象，不是原因，须与公告、行业、资金和市场环境联合核对。"});
 }catch(error){return json({ok:false,error:"涨跌幅榜暂不可用："+(error?.message||"未知错误")},502)}
}
