const headers={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Referer":"https://vip.stock.finance.sina.com.cn/",
 "Accept":"application/json,text/plain,*/*"
};
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
let sinaBoardsCache=null,sinaBoardsCacheAt=0;

async function fetchSina(url){
 let last;
 for(let attempt=0;attempt<3;attempt++){
  try{
   const response=await fetch(url,{headers,signal:AbortSignal.timeout(15000),cf:{cacheTtl:30}});
   if(!response.ok)throw new Error("新浪 HTTP "+response.status);
   return response;
  }catch(error){
   last=error;
   if(attempt===2||/新浪 HTTP 4\d\d/.test(error.message))break;
   await new Promise(resolve=>setTimeout(resolve,700*(attempt+1)));
  }
 }
 throw last||new Error("新浪请求失败");
}

async function getSinaBoards(){
 if(sinaBoardsCache&&Date.now()-sinaBoardsCacheAt<5*60*1000)return sinaBoardsCache;
 const response=await fetchSina("https://money.finance.sina.com.cn/q/view/newFLJK.php?param=class");
 const raw=new TextDecoder("gb18030").decode(await response.arrayBuffer());
 const start=raw.indexOf("{"),end=raw.lastIndexOf("}");
 if(start<0||end<start)throw new Error("新浪概念目录响应缺少JS对象");
 const payload=JSON.parse(raw.slice(start,end+1));
 const unique=new Map();
 for(const value of Object.values(payload)){
  if(typeof value!=="string")continue;
  const fields=value.split(",");
  if(fields.length<13)continue;
  const code=String(fields[0]||"").trim(),name=String(fields[1]||"").trim();
  if(!/^gn_[a-z0-9_]+$/i.test(code)||!name)continue;
  unique.set(code,{code,name,change:Number(fields[5])||0,up:0,down:0,leader:String(fields[12]||"").trim(),provider:"sina"});
 }
 const boards=[...unique.values()].sort((a,b)=>a.code.localeCompare(b.code));
 if(boards.length<100)throw new Error("新浪概念目录数量异常："+boards.length);
 sinaBoardsCache=boards;sinaBoardsCacheAt=Date.now();
 return boards;
}

async function getSinaMembers(board){
 const countUrl="http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount?node="+encodeURIComponent(board.code);
 const countText=await (await fetchSina(countUrl)).text();
 const reportedTotal=Number(String(countText).replace(/["']/g,"").trim());
 if(!Number.isInteger(reportedTotal)||reportedTotal<0||reportedTotal>5000)throw new Error(board.name+"：新浪成分股总数异常");
 const pageSize=80,pageCount=Math.max(1,Math.ceil(reportedTotal/pageSize));
 const fetchPage=async pageNo=>{
  const url="http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page="+pageNo+"&num="+pageSize+"&sort=symbol&asc=1&node="+encodeURIComponent(board.code)+"&symbol=&_s_r_a=init";
  const rows=await (await fetchSina(url)).json();
  if(!Array.isArray(rows))throw new Error("新浪第"+pageNo+"页不是数组");
  return rows.map(item=>({code:String(item.code||item.symbol||"").replace(/^(sh|sz|bj)/i,""),name:String(item.name||"").trim()})).filter(item=>/^\d{6}$/.test(item.code)&&item.name);
 };
 const pages=await mapLimit(Array.from({length:pageCount},(_,index)=>index+1),2,fetchPage);
 const all=pages.flat();
 if(reportedTotal<=pageSize&&pages[0]?.length>=pageSize){
  for(let pageNo=2;pageNo<=5;pageNo++){
   const next=await fetchPage(pageNo);
   if(!next.length)break;
   all.push(...next);
   if(next.length<pageSize)break;
  }
 }
 const members=[...new Map(all.map(item=>[item.code,item])).values()];
 const total=Math.max(reportedTotal,members.length);
 const warning=members.length>reportedTotal?"新浪计数接口报告"+reportedTotal+"条，实际列表返回"+members.length+"条，已按实际唯一代码计数":"";
 return {members,total,reportedTotal,fetched:members.length,truncated:members.length<reportedTotal,provider:"sina",pageError:warning};
}

async function mapLimit(items,limit,worker){
 const results=new Array(items.length);let next=0;
 await Promise.all(Array.from({length:Math.min(limit,items.length)},async()=>{
  while(true){const index=next++;if(index>=items.length)return;results[index]=await worker(items[index],index)}
 }));
 return results;
}

export async function onRequestGet({request}){
 const url=new URL(request.url);
 const codes=(url.searchParams.get("codes")||"").split(",").map(code=>code.trim()).filter(code=>/^\d{6}$/.test(code));
 const offset=Math.max(0,Number(url.searchParams.get("offset"))||0);
 const limit=Math.min(15,Math.max(1,Number(url.searchParams.get("limit"))||5));
 if(!codes.length)return json({ok:false,error:"缺少涨停股票代码 codes",themes:[]},400);
 try{
  const boards=await getSinaBoards(),slice=boards.slice(offset,offset+limit);
  const results=await mapLimit(slice,2,async board=>{
   try{
    let memberResult,lastError;
    for(let attempt=0;attempt<2;attempt++){
     try{memberResult=await getSinaMembers(board);lastError=null;break}
     catch(error){lastError=error;if(attempt===0)await new Promise(resolve=>setTimeout(resolve,500))}
    }
    if(lastError)throw lastError;
    const matched=memberResult.members.filter(item=>codes.includes(item.code));
    return {...board,limitUpCount:matched.length,limitUpStocks:matched,constituentsTotal:memberResult.total,constituentsReportedTotal:memberResult.reportedTotal,constituentsFetched:memberResult.fetched,truncated:memberResult.truncated,provider:memberResult.provider,constituentsWarning:memberResult.pageError||""};
   }catch(error){
    return {...board,error:error?.message||"成分股获取失败",limitUpCount:0,limitUpStocks:[],truncated:false,provider:"sina"};
   }
  });
  const failedBoards=results.filter(item=>item?.error).length;
  const incompleteBoards=results.filter(item=>item?.truncated).length;
  const themes=results.filter(item=>!item?.error&&!item?.truncated&&item.limitUpCount>0).sort((a,b)=>b.limitUpCount-a.limitUpCount||b.change-a.change);
  return json({
   ok:true,
   source:"新浪财经概念板块成分股",
   totalBoards:boards.length,
   boardSource:"sina",
   boardSourceLabel:"新浪财经概念目录",
   coverageNote:"本接口使用新浪财经"+boards.length+"个概念分类，分类口径与东方财富567个板块目录不同，不等同于东财目录全量。",
   offset,
   processed:slice.length,
   nextOffset:offset+slice.length<boards.length?offset+slice.length:null,
   done:offset+slice.length>=boards.length,
   failedBoards,
   failedBoardDetails:results.filter(item=>item?.error).slice(0,10).map(item=>({code:item.code,name:item.name,error:item.error})),
   incompleteBoards,
   incompleteBoardDetails:results.filter(item=>item?.truncated).slice(0,10).map(item=>({code:item.code,name:item.name,total:item.constituentsTotal,reportedTotal:item.constituentsReportedTotal,fetched:item.constituentsFetched,source:item.provider,warning:item.constituentsWarning||""})),
   scannedBoards:slice.length,
   themes,
   note:"涨停家数来自真实涨停池代码与概念板块成分股代码交集；同一股票可计入多个概念。只有成分股完整的板块才计入题材统计。"
  });
 }catch(error){
  return json({ok:false,error:error?.message||"概念板块扫描失败",offset,processed:0,themes:[]},502);
 }
}
