const headers={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Referer":"https://quote.eastmoney.com/center/boardlist.html",
 "Accept":"application/json,text/plain,*/*"
};
const hosts=[
 "https://push2delay.eastmoney.com/api/qt/clist/get",
 "https://29.push2.eastmoney.com/api/qt/clist/get",
 "https://17.push2.eastmoney.com/api/qt/clist/get",
 "https://push2.eastmoney.com/api/qt/clist/get"
];
const variants=[
 {name:"standard",fid:"f12",filter:true,fields:"f12,f14"},
 {name:"sortchange_no_filter",fid:"f3",filter:false,fields:"f12,f14,f2,f3"}
];
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
export async function onRequestGet({request}){
 const u=new URL(request.url);
 const codes=(u.searchParams.get("codes")||"BK1794,BK06551").split(",").map(x=>x.trim()).filter(x=>/^BK\d{4,6}$/.test(x)).slice(0,3);
 if(!codes.length)return json({ok:false,error:"需要 BK 开头的概念板块代码"},400);
 const tasks=[];
 for(const code of codes)for(const variant of variants)for(const host of hosts)tasks.push((async()=>{
  const p=new URLSearchParams({pn:"1",pz:"5",po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:variant.fid,fs:"b:"+code+(variant.filter?" f:!50":""),fields:variant.fields});
  try{
   const r=await fetch(host+"?"+p,{headers,signal:AbortSignal.timeout(12000),cf:{cacheTtl:0}});
   const body=await r.json().catch(()=>null);
   return {code,host,variant:variant.name,status:r.status,shapeOk:Array.isArray(body?.data?.diff),count:body?.data?.diff?.length||0,total:body?.data?.total??null,first:body?.data?.diff?.[0]||null,error:r.ok?null:"HTTP "+r.status};
  }catch(e){return {code,host,variant:variant.name,status:0,shapeOk:false,count:0,error:e.message}}
 })());
 const results=await Promise.all(tasks);
 return json({ok:true,results});
}
