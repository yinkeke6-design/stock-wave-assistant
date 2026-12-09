const headers={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Referer":"https://vip.stock.finance.sina.com.cn/",
 "Accept":"application/json,text/plain,*/*"
};
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
async function get(url){
 const r=await fetch(url,{headers,signal:AbortSignal.timeout(12000),cf:{cacheTtl:0}});
 if(!r.ok)throw new Error("HTTP "+r.status);
 return r;
}
export async function onRequestGet(){
 const results={};
 try{
  const rank=await get("https://money.finance.sina.com.cn/q/view/newFLJK.php?param=class");
  const raw=new TextDecoder("gb18030").decode(await rank.arrayBuffer());
  const start=raw.indexOf("{"),end=raw.lastIndexOf("}");
  if(start<0||end<start)throw new Error("新浪概念排行未返回JS对象");
  const obj=JSON.parse(raw.slice(start,end+1));
  const boards=[];
  for(const value of Object.values(obj)){
   if(typeof value!=="string")continue;
   const fields=value.split(",");
   if(fields.length<13)continue;
   const code=fields[0].trim(),name=fields[1].trim();
   if(code&&name)boards.push({code,name,change:Number(fields[5])||0,leader:fields[12].trim()});
  }
  results.sinaDirectory={ok:true,count:boards.length,sample:boards.slice(0,20)};
  const samples=[];
  for(const board of boards.slice(0,3)){
   const item={board};
   try{
    const countResponse=await get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount?node="+encodeURIComponent(board.code));
    item.count=Number((await countResponse.text()).replace(/["']/g,"").trim());
    const pageResponse=await get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?node="+encodeURIComponent(board.code)+"&page=1&num=100&sort=symbol&asc=1");
    const rows=await pageResponse.json();
    item.firstPage={isArray:Array.isArray(rows),count:Array.isArray(rows)?rows.length:0,sample:Array.isArray(rows)?rows.slice(0,3):rows};
   }catch(e){item.error=e.message}
   samples.push(item);
  }
  results.sinaSamples=samples;
  try{
   const node="gn_bjgn";
   const countText=await (await get("http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount?node="+node)).text();
   const count=Number(String(countText).replace(/["']/g,"").trim());
   const url="http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page=1&num=80&sort=symbol&asc=1&node="+node+"&symbol=&_s_r_a=init";
   const rows=await (await get(url)).json();
   results.baiJiuHttpStyle={ok:true,count,rows:Array.isArray(rows)?rows.length:null,sample:Array.isArray(rows)?rows.slice(0,3):rows};
  }catch(e){results.baiJiuHttpStyle={ok:false,error:e.message}}
  results.byjjVariants=[];
  for(const [label,host,scheme,num,extra] of [
   ["vip-http","vip.stock.finance.sina.com.cn","http",80,"&symbol=&_s_r_a=init"],
   ["vip-https","vip.stock.finance.sina.com.cn","https",100,""],
   ["money-http","money.finance.sina.com.cn","http",80,"&symbol=&_s_r_a=init"],
   ["money-https","money.finance.sina.com.cn","https",100,""]
  ]){
   try{
    const url=scheme+"://"+host+"/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page=1&num="+num+"&sort=symbol&asc=1&node=gn_byjj"+extra;
    const rows=await (await get(url)).json();
    results.byjjVariants.push({label,isArray:Array.isArray(rows),count:Array.isArray(rows)?rows.length:null,sample:Array.isArray(rows)?rows.slice(0,2):rows});
   }catch(e){results.byjjVariants.push({label,error:e.message})}
  }
  return json({ok:true,results});
 }catch(e){return json({ok:false,error:e.message,results},502)}
}
