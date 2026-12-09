const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/center/boardlist.html","Accept":"application/json,text/plain,*/*"};
const boardHosts=["https://push2delay.eastmoney.com/api/qt/clist/get","https://79.push2.eastmoney.com/api/qt/clist/get","https://17.push2.eastmoney.com/api/qt/clist/get","https://push2.eastmoney.com/api/qt/clist/get"];
const memberHosts=["https://push2delay.eastmoney.com/api/qt/clist/get","https://29.push2.eastmoney.com/api/qt/clist/get"];
const json=(x,s=200)=>new Response(JSON.stringify(x),{status:s,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
let boardsCache=null,boardsCacheAt=0,sinaBoardsCache=null,sinaBoardsCacheAt=0;
async function fetchJson(url){const r=await fetch(url,{headers,signal:AbortSignal.timeout(15000),cf:{cacheTtlByStatus:{"200-299":60,"400-599":0}}});if(!r.ok)throw new Error("HTTP "+r.status);return await r.json()}
async function fetchJsonRetry(url){try{return await fetchJson(url)}catch(e){if(!/HTTP (502|520)|timeout|aborted/i.test(e.message))throw e;await new Promise(resolve=>setTimeout(resolve,350));return await fetchJson(url)}}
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

async function fetchJsonFast(url){
 const r=await fetch(url,{headers,signal:AbortSignal.timeout(6000),cf:{cacheTtlByStatus:{"200-299":60,"400-599":0}}});
 if(!r.ok)throw new Error("HTTP "+r.status);
 return await r.json();
}
async function fetchSina(url){
 let last;
 for(let attempt=0;attempt<2;attempt++){
  try{
   const r=await fetch(url,{headers:{...headers,"Referer":"https://vip.stock.finance.sina.com.cn/","Accept":"application/json,text/plain,*/*"},signal:AbortSignal.timeout(12000),cf:{cacheTtl:30}});
   if(!r.ok)throw new Error("新浪 HTTP "+r.status);
   return r;
  }catch(e){
   last=e;
   if(attempt===1||/新浪 HTTP 4\\d\\d/.test(e.message))break;
   await new Promise(resolve=>setTimeout(resolve,250));
  }
 }
 throw last||new Error("新浪请求失败");
}
async function getSinaBoards(){
 if(sinaBoardsCache&&Date.now()-sinaBoardsCacheAt<5*60*1000)return sinaBoardsCache;
 const r=await fetchSina("https://money.finance.sina.com.cn/q/view/newFLJK.php?param=class");
 const raw=new TextDecoder("gb18030").decode(await r.arrayBuffer());
 const first=raw.indexOf("{"),last=raw.lastIndexOf("}");
 if(first<0||last<first)throw new Error("新浪概念排行响应缺少JS对象");
 const payload=JSON.parse(raw.slice(first,last+1));
 const unique=new Map();
 for(const value of Object.values(payload)){
  if(typeof value!=="string")continue;
  const fields=value.split(",");
  if(fields.length<13)continue;
  const code=String(fields[0]||"").trim(),name=String(fields[1]||"").trim();
  if(!/^gn_[a-z0-9_]+$/i.test(code)||!name)continue;
  unique.set(code,{code,name,change:Number(fields[5])||0,up:0,down:0,leader:String(fields[12]||"").trim(),provider:"sina"});
 }
 const list=[...unique.values()];
 if(list.length<100)throw new Error("新浪概念目录数量异常："+list.length);
 sinaBoardsCache=list;sinaBoardsCacheAt=Date.now();return list;
}
async function getSinaMembers(board){
 const countUrl="https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount?node="+encodeURIComponent(board.code);
 const countText=await (await fetchSina(countUrl)).text();
 const total=Number(String(countText).replace(/["']/g,"").trim());
 if(!Number.isInteger(total)||total<0||total>5000)throw new Error(board.name+"：新浪成分股总数异常");
 const pageSize=100,pageCount=Math.ceil(total/pageSize);
 const pages=await mapLimit(Array.from({length:pageCount},(_,i)=>i+1),2,async pageNo=>{
  const url="https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?node="+encodeURIComponent(board.code)+"&page="+pageNo+"&num="+pageSize+"&sort=symbol&asc=1";
  const rows=await (await fetchSina(url)).json();
  if(!Array.isArray(rows))throw new Error("新浪第"+pageNo+"页不是数组");
  return rows.map(x=>({code:String(x.code||x.symbol||"").replace(/^(sh|sz|bj)/i,""),name:String(x.name||"").trim()})).filter(x=>/^\d{6}$/.test(x.code)&&x.name);
 });
 const all=pages.flat(),unique=[...new Map(all.map(x=>[x.code,x])).values()];
 return {members:unique,total,fetched:unique.length,truncated:unique.length!==total,provider:"sina",pageError:""};
}
function normalizeBoardName(value){
 return String(value||"").replace(/[\s·•（）()【】\[\]—_-]/g,"").replace(/概念$/,"").replace(/板块$/,"").toLowerCase();
}
async function getBoards(){
 if(boardsCache&&Date.now()-boardsCacheAt<10*60*1000)return boardsCache;
 try{
  const pageSize=100;
  const baseParams=new URLSearchParams({pn:"1",pz:String(pageSize),po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f12",fs:"m:90 t:3 f:!50",fields:"f2,f3,f8,f12,f14,f104,f105,f128,f136,f140"});
  const errors=[];
  let first=null,primaryHost="";
  for(const host of boardHosts){
   try{
    const result=await fetchJsonFast(host+"?"+baseParams),rows=result?.data?.diff;
    if(!Array.isArray(rows)||!rows.length)throw new Error("第一页返回空列表或结构异常");
    first=result;primaryHost=host;break;
   }catch(e){errors.push(host+" "+(e?.message||"请求失败"))}
  }
  if(!first)throw new Error("东方财富概念板块第一页失败："+errors.join("；"));
  const firstRows=first.data.diff,total=Number(first?.data?.total)||firstRows.length;
  if(!Number.isFinite(total)||total<firstRows.length||total>2000)throw new Error("东方财富概念板块总数异常："+String(first?.data?.total));
  const pageCount=Math.ceil(total/pageSize),alternateHost=boardHosts.find(x=>x!==primaryHost);
  const rest=await mapLimit(Array.from({length:Math.max(0,pageCount-1)},(_,i)=>i+2),2,async pageNo=>{
   const p=new URLSearchParams(baseParams);p.set("pn",String(pageNo));
   try{return await fetchJsonFast(primaryHost+"?"+p)}
   catch(primaryError){
    if(!alternateHost)throw primaryError;
    try{return await fetchJsonFast(alternateHost+"?"+p)}
    catch(alternateError){throw new Error("主源 "+primaryError.message+"；备用源 "+alternateError.message)}
   }
  });
  const rows=firstRows.slice();
  for(let i=0;i<rest.length;i++){
   if(rest[i]?.error)throw new Error("第"+(i+2)+"页请求失败："+rest[i].error);
   const pageRows=rest[i]?.data?.diff;
   if(!Array.isArray(pageRows)||!pageRows.length)throw new Error("第"+(i+2)+"页返回空列表或结构异常");
   rows.push(...pageRows);
  }
  const unique=new Map();
  for(const x of rows){const code=String(x?.f12||"");if(code&&!unique.has(code))unique.set(code,x)}
  if(unique.size<total)throw new Error("东方财富概念板块分页不完整："+unique.size+"/"+total);
  const list=[...unique.values()].map(x=>({code:String(x.f12||""),name:String(x.f14||""),change:Number(x.f3)||0,up:Number(x.f104)||0,down:Number(x.f105)||0,leader:String(x.f128||""),provider:"eastmoney"})).filter(x=>x.code&&x.name);
  if(list.length<total)throw new Error("东方财富有效概念板块不完整："+list.length+"/"+total);
  boardsCache=list;boardsCacheAt=Date.now();return list;
 }catch(eastmoneyError){
  try{
   const list=await getSinaBoards();
   boardsCache=list;boardsCacheAt=Date.now();return list;
  }catch(sinaError){
   throw new Error("东方财富失败："+eastmoneyError.message+"；新浪备用源失败："+sinaError.message);
  }
 }
}
async function getMembers(board,reserveFallback,loadSinaBoards){
 if(board.provider==="sina")return getSinaMembers(board);
 const pageSize=100;
 const p=new URLSearchParams({pn:"1",pz:String(pageSize),po:"1",np:"1",ut:"bd1d9ddb04089700cf9c27f6f7426281",fltt:"2",invt:"2",fid:"f12",fs:"b:"+board.code+" f:!50",fields:"f12,f14"});
 let last="",eastmoneyResult=null;
 for(let i=0;i<memberHosts.length;i++){
  if(i>0&&!reserveFallback())break;
  const host=memberHosts[i];
  try{
   const j=await fetchJson(host+"?"+p),rows=j?.data?.diff;
   if(!Array.isArray(rows))throw new Error("成分股接口结构不符");
   const total=Number(j?.data?.total)||rows.length;
   let all=rows.map(x=>({code:String(x.f12||""),name:String(x.f14||"")})),pageError="";
   const pageCount=Math.min(5,Math.ceil(total/pageSize));
   if(pageCount>1){
    const rest=await Promise.allSettled(Array.from({length:pageCount-1},async(_,i)=>{
     const next=new URLSearchParams(p);next.set("pn",String(i+2));
     try{
      const page=await fetchJson(host+"?"+next);
      if(!Array.isArray(page?.data?.diff))throw new Error("第"+(i+2)+"页成分股结构异常");
      return page.data.diff.map(x=>({code:String(x.f12||""),name:String(x.f14||"")}));
     }catch(primaryError){
      if(!reserveFallback())throw primaryError;
      const alternate=memberHosts.find(x=>x!==host);
      if(!alternate)throw primaryError;
      const page=await fetchJson(alternate+"?"+next);
      if(!Array.isArray(page?.data?.diff))throw new Error("备用源第"+(i+2)+"页成分股结构异常");
      return page.data.diff.map(x=>({code:String(x.f12||""),name:String(x.f14||"")}));
     }
    }));
    for(let i=0;i<rest.length;i++){
     if(rest[i].status==="fulfilled")all.push(...rest[i].value);
     else pageError+=(pageError?"；":"")+("第"+(i+2)+"页："+String(rest[i].reason?.message||rest[i].reason));
    }
   }
   const unique=[...new Map(all.filter(x=>x.code).map(x=>[x.code,x])).values()];
   eastmoneyResult={members:unique,total,fetched:unique.length,truncated:unique.length<total||!!pageError,provider:"eastmoney",pageError};
   if(!eastmoneyResult.truncated)return eastmoneyResult;
   last="东方财富成分股不完整："+unique.length+"/"+total;
   break;
  }catch(e){last=host+" "+e.message}
 }
 try{
  const sinaBoards=await loadSinaBoards();
  const target=normalizeBoardName(board.name);
  const match=sinaBoards.find(x=>normalizeBoardName(x.name)===target);
  if(match){
   const fallback=await getSinaMembers(match);
   if(!fallback.truncated)return fallback;
   last+="；新浪成分股不完整："+fallback.fetched+"/"+fallback.total;
  }else last+="；新浪未找到同名板块";
 }catch(e){last+="；新浪备用失败："+e.message}
 if(eastmoneyResult)return eastmoneyResult;
 throw new Error(board.name+"：东方财富和新浪成分股均不可用："+(last||"未知错误"));
}
async function mapLimit(items,limit,fn){const out=new Array(items.length);let cursor=0;const workers=Array.from({length:Math.min(limit,items.length)},async()=>{while(true){const i=cursor++;if(i>=items.length)return;try{out[i]=await fn(items[i])}catch(e){out[i]={code:items[i]?.code||"",name:items[i]?.name||"",error:e.message}}}});await Promise.all(workers);return out}
export async function onRequestGet({request}){
 const u=new URL(request.url),codes=(u.searchParams.get("codes")||"").split(",").map(x=>x.trim()).filter(x=>/^\d{6}$/.test(x));
 const offset=Math.max(0,Number(u.searchParams.get("offset"))||0),limit=Math.min(5,Math.max(1,Number(u.searchParams.get("limit"))||5));
 if(!codes.length)return json({ok:false,error:"缺少涨停股票代码 codes",themes:[]},400);
 try{
  const boards=await getBoards(),slice=boards.slice(offset,offset+limit);
  let memberFallbackBudget=4,sinaBoardsPromise=null;
  const reserveMemberFallback=()=>{if(memberFallbackBudget<=0)return false;memberFallbackBudget--;return true};
  const loadSinaBoards=()=>sinaBoardsPromise||(sinaBoardsPromise=getSinaBoards());
  const results=await mapLimit(slice,3,async board=>{
   const memberResult=await getMembers(board,reserveMemberFallback,loadSinaBoards);
   const matched=memberResult.members.filter(x=>codes.includes(x.code));
   return {...board,limitUpCount:matched.length,limitUpStocks:matched,constituentsTotal:memberResult.total,constituentsFetched:memberResult.fetched,truncated:memberResult.truncated,provider:memberResult.provider,constituentsWarning:memberResult.pageError||""};
  });
  const failed=results.filter(x=>x?.error).length,incomplete=results.filter(x=>x?.truncated).length,themes=results.filter(x=>x&&!x.error&&x.limitUpCount>0).sort((a,b)=>b.limitUpCount-a.limitUpCount||b.change-a.change);
  const sources=[...new Set(results.filter(x=>!x?.error).map(x=>x.provider||x.provider||"eastmoney"))];
  return json({ok:true,source:sources.join("+")||"未取得成分股",totalBoards:boards.length,boardSource:boards[0]?.provider||"unknown",offset,processed:slice.length,nextOffset:offset+slice.length<boards.length?offset+slice.length:null,done:offset+slice.length>=boards.length,failedBoards:failed,failedBoardDetails:results.filter(x=>x?.error).slice(0,10).map(x=>({code:x.code||"",name:x.name||"",error:x.error})),incompleteBoards:incomplete,incompleteBoardDetails:results.filter(x=>x?.truncated).slice(0,10).map(x=>({code:x.code||"",name:x.name||"",total:x.constituentsTotal,fetched:x.constituentsFetched,source:x.provider,warning:x.constituentsWarning||""})),scannedBoards:slice.length,themes,note:"涨停家数来自真实涨停池代码与概念板块成分股代码交集；同一股票可同时计入多个概念。仅完整获取的成分股计入题材统计。"});
 }catch(e){return json({ok:false,error:e.message,offset,processed:0,themes:[]},502)}
}
