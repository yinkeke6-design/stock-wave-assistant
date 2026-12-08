const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/center/boardlist.html","Accept":"application/json,text/plain,*/*"};
const boardHosts=["https://79.push2.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2delay.eastmoney.com/api/qt/clist/get","https://push2ex.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const memberHosts=["https://29.push2.eastmoney.com/api/qt/clist/get","https://push2ex.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
let boardsCache=null,boardsCacheAt=0,boardsPromise=null;
async function fetchJson(url){const r=await fetch(url,{headers,signal:AbortSignal.timeout(6000),cf:{cacheTtl:0}});if(!r.ok)throw new Error("HTTP "+r.status);return await r.json()}
async function getBoards(){
 if(boardsCache&&Date.now()-boardsCacheAt<10*60*1000)return boardsCache;
 if(boardsPromise)return boardsPromise;
 boardsPromise=(async()=>{
  const pageSize=100;
  const baseParams=new URLSearchParams({pn:"1",pz:String(pageSize),po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f12",fs:"m:90 t:3 f:!50",fields:"f2,f3,f8,f12,f14,f104,f105,f128,f136,f140"});
  const errors=[];
  for(const host of boardHosts){
   try{
    const first=await fetchJson(host+"?"+baseParams);
    const firstRows=first?.data?.diff;
    if(!Array.isArray(firstRows)||!firstRows.length)throw new Error("第一页返回空列表或结构异常");
    const total=Number(first?.data?.total)||firstRows.length;
    if(!Number.isFinite(total)||total<firstRows.length||total>2000)throw new Error("板块总数异常："+String(first?.data?.total));
    const pageCount=Math.ceil(total/pageSize);
    const rest=await Promise.all(Array.from({length:Math.max(0,pageCount-1)},async(_,i)=>{
     const p=new URLSearchParams(baseParams);p.set("pn",String(i+2));
     return await fetchJson(host+"?"+p);
    }));
    let rows=firstRows.slice();
    for(let i=0;i<rest.length;i++){
     const pageRows=rest[i]?.data?.diff;
     if(!Array.isArray(pageRows))throw new Error("第"+(i+2)+"页返回结构异常");
     rows.push(...pageRows);
    }
    const unique=new Map();
    for(const x of rows){const code=String(x?.f12||"");if(code&&!unique.has(code))unique.set(code,x)}
    if(unique.size<total)throw new Error("概念板块分页不完整："+unique.size+"/"+total);
    const list=[...unique.values()].map(x=>({code:String(x.f12||""),name:String(x.f14||""),change:Number(x.f3)||0,up:Number(x.f104)||0,down:Number(x.f105)||0,leader:String(x.f128||"")})).filter(x=>x.code&&x.name);
    if(list.length<total)throw new Error("有效概念板块记录不完整："+list.length+"/"+total);
    boardsCache=list;boardsCacheAt=Date.now();return list;
   }catch(e){errors.push(host+" "+(e?.message||"请求失败"))}
  }
  throw new Error("概念板块列表获取失败；备用域名均未成功："+errors.join("；"));
 })();
 try{return await boardsPromise}finally{boardsPromise=null}
}
async function getMembers(board){
 const p=new URLSearchParams({pn:"1",pz:"500",po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f12",fs:"b:"+board.code+" f:!50",fields:"f12,f14"});
 let last="";
 for(const host of memberHosts){try{const j=await fetchJson(host+"?"+p);const rows=j?.data?.diff;if(Array.isArray(rows)){const total=Number(j?.data?.total)||rows.length;let all=rows.map(x=>({code:String(x.f12||""),name:String(x.f14||"")}));let pageError="";if(total>rows.length&&total<=1000){try{const p2=new URLSearchParams(p);p2.set("pn","2");const j2=await fetchJson(host+"?"+p2);if(Array.isArray(j2?.data?.diff))all.push(...j2.data.diff.map(x=>({code:String(x.f12||""),name:String(x.f14||"")})));}catch(e){pageError=e.message}}return {members:all,total,fetched:all.length,truncated:total>all.length,pageError}}last=host+" 返回结构不符"}catch(e){last=host+" "+e.message}}
 throw new Error(board.code+" "+last);
}
async function mapLimit(items,limit,fn){const out=new Array(items.length);let cursor=0;const workers=Array.from({length:Math.min(limit,items.length)},async()=>{while(true){const i=cursor++;if(i>=items.length)return;try{out[i]=await fn(items[i])}catch(e){out[i]={error:e.message}}}});await Promise.all(workers);return out}
export async function onRequestGet({request}){
 const u=new URL(request.url),codes=(u.searchParams.get("codes")||"").split(",").map(x=>x.trim()).filter(x=>/^\d{6}$/.test(x));
 const offset=Math.max(0,Number(u.searchParams.get("offset"))||0),limit=Math.min(15,Math.max(1,Number(u.searchParams.get("limit"))||15));
 if(!codes.length)return json({ok:false,error:"缺少涨停股票代码 codes",themes:[]},400);
 try{
  const boards=await getBoards(),slice=boards.slice(offset,offset+limit);
  const results=await mapLimit(slice,8,async board=>{const memberResult=await getMembers(board);const matched=memberResult.members.filter(x=>codes.includes(x.code));return {...board,limitUpCount:matched.length,limitUpStocks:matched,constituentsTotal:memberResult.total,constituentsFetched:memberResult.fetched,truncated:memberResult.truncated}});
  const failed=results.filter(x=>x?.error).length,incomplete=results.filter(x=>x?.truncated).length,themes=results.filter(x=>x&&!x.error&&x.limitUpCount>0).sort((a,b)=>b.limitUpCount-a.limitUpCount||b.change-a.change);
  return json({ok:true,source:"东方财富概念板块成分股与当日真实涨停池交叉统计",totalBoards:boards.length,offset,processed:slice.length,nextOffset:offset+slice.length<boards.length?offset+slice.length:null,done:offset+slice.length>=boards.length,failedBoards:failed,incompleteBoards:incomplete,scannedBoards:slice.length,themes,note:"涨停家数来自当日涨停池代码与概念板块成分股代码交集；同一只股票可同时计入多个概念。只统计已成功扫描的概念板块。"});
 }catch(e){return json({ok:false,error:e.message,offset,processed:0,themes:[]},502)}
}
