const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/center/boardlist.html","Accept":"application/json,text/plain,*/*"};
const boardHosts=["https://push2delay.eastmoney.com/api/qt/clist/get","https://79.push2.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const memberHosts=["https://push2delay.eastmoney.com/api/qt/clist/get","https://29.push2.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
let boardsCache=null,boardsCacheAt=0,thsBoardsCache=null,thsBoardsCacheAt=0;
async function fetchJson(url){const r=await fetch(url,{headers,signal:AbortSignal.timeout(15000),cf:{cacheTtl:0}});if(!r.ok)throw new Error("HTTP "+r.status);return await r.json()}
async function fetchThsText(url){
 const r=await fetch(url,{headers:{...headers,"Referer":"https://q.10jqka.com.cn/","Accept":"text/html,application/xhtml+xml,*/*"},signal:AbortSignal.timeout(9000),cf:{cacheTtl:0}});
 if(!r.ok)throw new Error("同花顺 HTTP "+r.status);
 const bytes=await r.arrayBuffer();
 let html;try{html=new TextDecoder("gb18030").decode(bytes)}catch{html=new TextDecoder().decode(bytes)}
 if(!html||html.length<300)throw new Error("同花顺返回页面过短");return html;
}
function thsBoardLinks(html){
 const out=new Map(),re=/<a[^>]+href=["'][^"']*\/gn\/detail\/code\/(\d+)\/?["'][^>]*>([\s\S]*?)<\/a>/gi;let m;
 while((m=re.exec(html))){const name=m[2].replace(/<[^>]*>/g,"").replace(/&nbsp;/g," ").trim();if(name&&m[1])out.set(m[1],{code:m[1],name,change:0,up:0,down:0,leader:"",provider:"ths"})}
 return [...out.values()];
}
async function getThsBoards(){
 // Cache resolved data only. Never share an in-flight Promise across Cloudflare
 // Pages requests: an isolate may outlive the request that created that Promise.
 if(thsBoardsCache&&Date.now()-thsBoardsCacheAt<30*60*1000)return thsBoardsCache;
 const errors=[];
 const base="https://q.10jqka.com.cn/gn/index/field/addtime/order/desc/page/";
 try{
  const first=await fetchThsText(base+"1/ajax/1/");
  const pageInfo=(first.match(/class=["']page_info["'][^>]*>([\s\S]*?)<\/span>/i)||[])[1]||"";
  const nums=pageInfo.match(/(\d+)\s*\/\s*(\d+)/);
  const linkedPages=[...first.matchAll(/\/page\/(\d+)\/ajax\/1\//g)].map(x=>Number(x[1])).filter(Number.isFinite);
  const pageCount=Math.min(30,Math.max(1,nums?Number(nums[2])||1:1,...linkedPages));
  let boards=thsBoardLinks(first);
  for(let page=2;page<=pageCount;page++){
   const html=await fetchThsText(base+page+"/ajax/1/");
   boards=boards.concat(thsBoardLinks(html));
  }
  const unique=new Map();for(const board of boards)unique.set(board.code,board);
  if(unique.size>0){thsBoardsCache=[...unique.values()];thsBoardsCacheAt=Date.now();return thsBoardsCache;}
  errors.push("概念列表未解析到板块");
 }catch(e){errors.push(e.message)}
 try{
  const html=await fetchThsText("https://q.10jqka.com.cn/gn/detail/code/307822/");
  const boards=thsBoardLinks(html);if(boards.length>0){thsBoardsCache=boards;thsBoardsCacheAt=Date.now();return boards;}
  errors.push("备用详情页未解析到板块");
 }catch(e){errors.push(e.message)}
 throw new Error("同花顺概念板块列表备用源失败："+errors.join("；"));
}
function parseThsMembers(html){
 const out=new Map(),rowRe=/<tr[^>]*>([\s\S]*?)<\/tr>/gi;let row;
 while((row=rowRe.exec(html))){const cells=[...row[1].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/gi)].map(x=>x[1]);if(cells.length<3)continue;
  const code=(cells[1].replace(/<[^>]*>/g,"").match(/\b(\d{6})\b/)||[])[1]||"",name=cells[2].replace(/<[^>]*>/g,"").replace(/&nbsp;/g," ").trim();if(code&&name)out.set(code,{code,name})
 }return [...out.values()];
}
async function getThsMembers(board){
 const base="https://q.10jqka.com.cn/gn/detail/field/199112/order/desc/page/";
 const first=await fetchThsText(base+"1/ajax/1/code/"+board.code);
 let members=parseThsMembers(first);
 if(!members.length){
  const detail=await fetchThsText("https://q.10jqka.com.cn/gn/detail/code/"+board.code+"/");
  members=parseThsMembers(detail);
 }
 if(!members.length)throw new Error("同花顺成分股页面未解析到股票");
 const pageLinks=[...first.matchAll(/\/page\/(\d+)\/ajax\/1\/code\//g)].map(x=>Number(x[1])).filter(Number.isFinite);
 const pageCount=Math.max(1,...pageLinks),capped=Math.min(pageCount,20);
 if(capped>1){
  const pages=await Promise.all(Array.from({length:capped-1},async(_,i)=>{
   const html=await fetchThsText(base+(i+2)+"/ajax/1/code/"+board.code);
   return parseThsMembers(html);
  }));
  for(const rows of pages)members.push(...rows);
 }
 const unique=new Map(members.map(x=>[x.code,x])),all=[...unique.values()];
 const truncated=pageCount>20||(members.length>=50&&pageCount===1);
 return {members:all,total:truncated?null:all.length,fetched:all.length,truncated};
}

async function getBoards(){
 // Share only completed cache values. In-flight promises are request-scoped.
 if(boardsCache&&Date.now()-boardsCacheAt<10*60*1000)return boardsCache;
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
 throw new Error("东方财富概念板块列表获取失败；为避免用无法读取成分股的备用列表冒充有效题材数据："+errors.join("；"));
}
function normalizeBoardName(value){return String(value||"").replace(/[概念板块指数]/g,"").replace(/[^\u4e00-\u9fa5a-zA-Z0-9]/g,"").toLowerCase()}
async function getMembers(board,getRequestThsBoards){
 let last="";
 if(board.provider==="ths")return await getThsMembers(board);
 const pageSize=200;
 const p=new URLSearchParams({pn:"1",pz:String(pageSize),po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f12",fs:"b:"+board.code+" f:!50",fields:"f12,f14"});
 for(const host of memberHosts){
  try{
   const j=await fetchJson(host+"?"+p),rows=j?.data?.diff;
   if(Array.isArray(rows)){
    const total=Number(j?.data?.total)||rows.length;
    let all=rows.map(x=>({code:String(x.f12||""),name:String(x.f14||"")}));
    const pageCount=Math.min(5,Math.ceil(total/pageSize));
    if(pageCount>1){
     const rest=await Promise.all(Array.from({length:pageCount-1},async(_,i)=>{
      const next=new URLSearchParams(p);next.set("pn",String(i+2));
      const page=await fetchJson(host+"?"+next);
      if(!Array.isArray(page?.data?.diff))throw new Error("第"+(i+2)+"页成分股结构异常");
      return page.data.diff.map(x=>({code:String(x.f12||""),name:String(x.f14||"")}));
     }));
     for(const pageRows of rest)all.push(...pageRows);
    }
    const unique=[...new Map(all.filter(x=>x.code).map(x=>[x.code,x])).values()];
    const required=Math.min(total,5*pageSize);
    if(unique.length<required)throw new Error("成分股分页不完整 "+unique.length+"/"+required+"（接口总数 "+total+"）");
    return {members:unique,total,fetched:unique.length,truncated:total>unique.length,provider:"eastmoney"};

   }else last=host+" 返回结构不符";
  }catch(e){last=host+" "+e.message}
 }
 // 东方财富成分股源失败时，按板块名称匹配同花顺板块代码；两家平台的板块代码不能混用。
 try{
  const thsBoards=await getRequestThsBoards(),wanted=normalizeBoardName(board.name);
  const matched=thsBoards.find(x=>normalizeBoardName(x.name)===wanted);
  if(!matched)throw new Error("同花顺列表中没有同名板块："+board.name);
  const result=await getThsMembers(matched);
  return {...result,provider:"ths",sourceBoardCode:matched.code};
 }catch(e){throw new Error(board.name+"：东方财富成分股失败（"+last+"）；同花顺备用也失败（"+e.message+"）")}
}
async function mapLimit(items,limit,fn){const out=new Array(items.length);let cursor=0;const workers=Array.from({length:Math.min(limit,items.length)},async()=>{while(true){const i=cursor++;if(i>=items.length)return;try{out[i]=await fn(items[i])}catch(e){out[i]={code:items[i]?.code||"",name:items[i]?.name||"",error:e.message}}}});await Promise.all(workers);return out}
export async function onRequestGet({request}){
 const u=new URL(request.url),codes=(u.searchParams.get("codes")||"").split(",").map(x=>x.trim()).filter(x=>/^\d{6}$/.test(x));
 const offset=Math.max(0,Number(u.searchParams.get("offset"))||0),limit=Math.min(15,Math.max(1,Number(u.searchParams.get("limit"))||15));
 if(!codes.length)return json({ok:false,error:"缺少涨停股票代码 codes",themes:[]},400);
 try{
  const boards=await getBoards(),slice=boards.slice(offset,offset+limit);
  // Share the THS fallback Promise only inside this request. Never store an in-flight
  // Promise at module scope, where another Pages request could inherit it.
  let requestThsBoardsPromise;
  const getRequestThsBoards=()=>requestThsBoardsPromise||(requestThsBoardsPromise=getThsBoards());
  const results=await mapLimit(slice,8,async board=>{const memberResult=await getMembers(board,getRequestThsBoards);const matched=memberResult.members.filter(x=>codes.includes(x.code));return {...board,limitUpCount:matched.length,limitUpStocks:matched,constituentsTotal:memberResult.total,constituentsFetched:memberResult.fetched,truncated:memberResult.truncated}});
  const failed=results.filter(x=>x?.error).length,incomplete=results.filter(x=>x?.truncated).length,themes=results.filter(x=>x&&!x.error&&x.limitUpCount>0).sort((a,b)=>b.limitUpCount-a.limitUpCount||b.change-a.change);
  return json({ok:true,source:"东方财富概念板块成分股与当日真实涨停池交叉统计",totalBoards:boards.length,offset,processed:slice.length,nextOffset:offset+slice.length<boards.length?offset+slice.length:null,done:offset+slice.length>=boards.length,failedBoards:failed,failedBoardDetails:results.filter(x=>x?.error).slice(0,10).map(x=>({code:x.code||"",name:x.name||"",error:x.error})),incompleteBoards:incomplete,scannedBoards:slice.length,themes,note:"涨停家数来自当日涨停池代码与概念板块成分股代码交集；同一只股票可同时计入多个概念。只统计已成功扫描的概念板块。"});
 }catch(e){return json({ok:false,error:e.message,offset,processed:0,themes:[]},502)}
}
