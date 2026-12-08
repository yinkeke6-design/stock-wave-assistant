const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/center/boardlist.html","Accept":"application/json,text/plain,*/*"};
const bases=["https://79.push2.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
async function fetchBoard(type){
 const concept=type==="concept";
 const params=new URLSearchParams({pn:"1",pz:"500",po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f3",fs:concept?"m:90 t:3 f:!50":"m:90 t:2 f:!50",fields:"f2,f3,f4,f8,f12,f14,f20,f104,f105,f128,f136,f140,f62,f124"});
 let last="";
 for(const base of bases){
  try{
   const r=await fetch(base+"?"+params.toString()+"&_="+Date.now(),{headers,signal:AbortSignal.timeout(7000),cf:{cacheTtl:0}});
   if(!r.ok){last=base+" HTTP "+r.status;continue}
   const j=await r.json();
   const rows=j?.data?.diff;
   if(!Array.isArray(rows)||!rows.length){last=base+" 返回空列表";continue}
   const items=rows.map((x,i)=>({rank:i+1,code:String(x.f12||""),boardCode:String(x.f12||""),name:String(x.f14||""),price:Number(x.f2)||0,change:Number(x.f3)||0,turnover:Number(x.f8)||0,up:Number(x.f104)||0,down:Number(x.f105)||0,leader:String(x.f128||""),leaderChange:Number(x.f136)||0,leaderCode:String(x.f140||""),mainNet:Number(x.f62)||0}));
   return {ok:true,type,source:"东方财富板块行情公开接口",sourceHost:new URL(base).host,count:items.length,items,asOf:new Date().toISOString(),note:concept?"概念板块按板块涨跌幅排序；上涨/下跌家数为板块成分股广度，不等同于涨停家数。":"行业板块按板块涨跌幅排序；上涨/下跌家数为板块成分股广度，不等同于概念题材。"};
  }catch(e){last=base+" "+(e?.message||"请求失败")}
 }
 throw new Error(last||"所有东方财富板块数据域名均未返回有效数据");
}
export async function onRequestGet({request}){
 const u=new URL(request.url);const type=u.searchParams.get("type")==="industry"?"industry":"concept";
 try{return json(await fetchBoard(type))}
 catch(e){return json({ok:false,type,error:e?.message||"板块数据暂不可用",source:"东方财富板块行情公开接口",items:[]},502)}
}
