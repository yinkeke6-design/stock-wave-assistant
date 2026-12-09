const headers={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Referer":"https://q.10jqka.com.cn/",
 "Accept":"text/html,application/xhtml+xml,*/*"
};
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
async function html(url){
 const r=await fetch(url,{headers,signal:AbortSignal.timeout(12000),cf:{cacheTtl:0}});
 if(!r.ok)throw new Error("HTTP "+r.status);
 const bytes=await r.arrayBuffer();
 return new TextDecoder("gb18030").decode(bytes);
}
function boardLinks(source){
 const out=new Map(),re=/<a[^>]+href=["'][^"']*\/gn\/detail\/code\/(\d+)\/?["'][^>]*>([\s\S]*?)<\/a>/gi;let m;
 while((m=re.exec(source))){
  const name=m[2].replace(/<[^>]*>/g,"").replace(/&nbsp;/g," ").trim();
  if(name&&m[1])out.set(m[1],{code:m[1],name});
 }
 return [...out.values()];
}
function members(source){
 const out=new Map(),re=/<tr[^>]*>([\s\S]*?)<\/tr>/gi;let row;
 while((row=re.exec(source))){
  const cells=[...row[1].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/gi)].map(x=>x[1]);
  if(cells.length<3)continue;
  const code=(cells[1].replace(/<[^>]*>/g,"").match(/\b(\d{6})\b/)||[])[1]||"";
  const name=cells[2].replace(/<[^>]*>/g,"").replace(/&nbsp;/g," ").trim();
  if(code&&name)out.set(code,{code,name});
 }
 return [...out.values()];
}
export async function onRequestGet(){
 const base="https://q.10jqka.com.cn/gn/index/field/addtime/order/desc/page/";
 const results={};
 try{
  const first=await html(base+"1/ajax/1/");
  const boards=boardLinks(first);
  const pageInfo=(first.match(/class=["']page_info["'][^>]*>([\s\S]*?)<\/span>/i)||[])[1]||"";
  const pageLinks=[...first.matchAll(/\/page\/(\d+)\/ajax\/1\//g)].map(x=>Number(x[1])).filter(Number.isFinite);
  results.index={ok:true,htmlBytes:first.length,parsedBoards:boards.length,pageInfo:pageInfo.replace(/<[^>]*>/g," ").trim(),maxLinkedPage:Math.max(1,...pageLinks),sample:boards.slice(0,12)};
  const samples=[];
  for(const board of boards.slice(0,5)){
   try{
    const url="https://q.10jqka.com.cn/gn/detail/field/199112/order/desc/page/1/ajax/1/code/"+board.code;
    const source=await html(url);
    const rows=members(source);
    const links=[...source.matchAll(/\/page\/(\d+)\/ajax\/1\/code\//g)].map(x=>Number(x[1])).filter(Number.isFinite);
    const info=(source.match(/class=["']page_info["'][^>]*>([\s\S]*?)<\/span>/i)||[])[1]||"";
    samples.push({board,htmlBytes:source.length,parsedMembers:rows.length,pageInfo:info.replace(/<[^>]*>/g," ").trim(),maxLinkedPage:Math.max(1,...links),sample:rows.slice(0,3)});
   }catch(e){samples.push({board,error:e.message})}
  }
  results.memberSamples=samples;
  return json({ok:true,results});
 }catch(e){return json({ok:false,error:e.message,results},502)}
}
