const API="https://datacenter-web.eastmoney.com/api/data/v1/get";
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"public, max-age=900"}});
export async function onRequestGet(){
 const now=new Date(Date.now()+8*60*60*1000),year=now.getUTCFullYear(),month=String(now.getUTCMonth()+1).padStart(2,"0");
 const start=year+"-"+month+"-01",end=new Date(Date.UTC(year,now.getUTCMonth()+1,0)).toISOString().slice(0,10);
 const params=new URLSearchParams({reportName:"RPT_ORG_SURVEY",columns:"SECURITY_CODE,SECURITY_NAME_ABBR,ORG_COUNT,RECEIVE_DATE,SECUCODE",filter:"(RECEIVE_DATE>='"+start+"')(RECEIVE_DATE<='"+end+"')",pageNumber:"1",pageSize:"5000",sortColumns:"RECEIVE_DATE",sortTypes:"-1",source:"WEB",client:"WEB"});
 try{
  const r=await fetch(API+"?"+params.toString(),{headers:{"User-Agent":"Mozilla/5.0","Referer":"https://data.eastmoney.com/"},signal:AbortSignal.timeout(15000)});
  if(!r.ok)throw new Error("数据源 HTTP "+r.status);
  const j=await r.json();if(j.success===false||!Array.isArray(j?.result?.data))throw new Error("数据源未返回可识别的调研记录");
  const map=new Map();
  for(const x of j.result.data){
   const code=String(x.SECURITY_CODE||"").trim(),name=String(x.SECURITY_NAME_ABBR||"").trim(),count=Number(x.ORG_COUNT)||0,date=String(x.RECEIVE_DATE||"").slice(0,10);
   if(!code||!name||count<=0)continue;
   const v=map.get(code)||{code,name,orgCount:0,surveyCount:0,lastDate:""};
   v.orgCount+=count;v.surveyCount++;if(date>v.lastDate)v.lastDate=date;map.set(code,v);
  }
  const items=[...map.values()].sort((a,b)=>b.orgCount-a.orgCount||b.surveyCount-a.surveyCount).slice(0,3);
  return json({ok:true,month:year+"年"+Number(month)+"月",records:j.result.data.length,items,source:"东方财富Choice数据中心公开调研记录",note:"按每条调研记录披露的机构家数累计，同一公司多次调研会累计；并非机构持仓或买入排名。"});
 }catch(e){return json({ok:false,error:"获取机构调研排名失败："+(e.message||"未知错误")},502)}
}
