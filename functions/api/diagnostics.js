const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/","Accept":"application/json,text/plain,*/*"};
const tests=[
 {id:"eastmoney_board_delay",label:"东方财富延迟板块列表",url:"https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_board_alt",label:"东方财富板块列表备用筛选",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:1&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_datacenter_sector",label:"东方财富数据中心行业板块",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT行业板块指数&columns=ALL&pageNumber=1&pageSize=5&sortColumns=涨跌幅&sortTypes=-1&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0,preview:j=>JSON.stringify(j).slice(0,220)},

 {id:"eastmoney_board",label:"东方财富板块列表",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_kline",label:"东方财富历史K线",url:"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.600000&klt=101&fqt=1&beg=20260101&end=20500101&lmt=5&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",shape:j=>Array.isArray(j?.data?.klines),count:j=>j?.data?.klines?.length||0},
 {id:"eastmoney_lhb",label:"东方财富龙虎榜",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_DAILYBILLBOARD_DETAILS&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE&filter=(TRADE_DATE%3D%272026-12-08%27)&pageNumber=1&pageSize=5&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0},
 {id:"tencent_quote",label:"腾讯行情备用源",url:"https://qt.gtimg.cn/q=sh000001",shape:t=>/v_sh000001=/.test(t),count:t=>t.length},
 {id:"tencent_quote_batch",label:"腾讯多股票批量行情",url:"https://qt.gtimg.cn/q=sh000001,sz399001,sz399006,sh600000,sz000001",shape:t=>["v_sh000001=","v_sz399001=","v_sz399006=","v_sh600000=","v_sz000001="].every(k=>t.includes(k)),count:t=>(t.match(/v_/g)||[]).length,preview:t=>t.slice(0,300)},\n {id:"ths_sector_page",label:"同花顺概念板块页面",url:"https://q.10jqka.com.cn/gn/",shape:t=>t.includes("同花顺")||t.includes("概念板块")||t.includes("gn/"),count:t=>t.length,preview:t=>t.slice(0,260)},
 {id:"ths_industry_page",label:"同花顺行业板块页面",url:"https://q.10jqka.com.cn/thshy/",shape:t=>t.includes("同花顺")||t.includes("行业板块")||t.includes("thshy"),count:t=>t.length,preview:t=>t.slice(0,260)},
 {id:"dzh_site",label:"大智慧官网访问",url:"https://www.gw.com.cn/",shape:t=>t.length>500&&(/大智慧|DZH|股票/.test(t)),count:t=>t.length,preview:t=>t.slice(0,260)},
 {id:"sina_quote",label:"新浪行情备用源",url:"https://hq.sinajs.cn/list=s_sh000001",shape:t=>/hq_str_s_sh000001=/.test(t),count:t=>t.length}
];
async function probe(test){
 const started=Date.now();
 try{
  const r=await fetch(test.url,{headers,signal:AbortSignal.timeout(8000),cf:{cacheTtl:0}});
  const body=await r.text();
  let parsed=null,shapeOk=false,count=0,preview="";
  if(body){
   try{parsed=JSON.parse(body)}catch{}
   const value=parsed??body;
   shapeOk=test.shape(value);
   count=test.count(value);
   preview=test.preview?test.preview(value):(typeof value==="string"?value.slice(0,180):JSON.stringify(value).slice(0,180));
  }
  return{id:test.id,label:test.label,httpStatus:r.status,ok:r.ok&&body.length>0,shapeOk,count,preview,bytes:body.length,elapsedMs:Date.now()-started,contentType:r.headers.get("content-type")||"",error:r.ok?"":("HTTP "+r.status)};
 }catch(e){
  return{id:test.id,label:test.label,httpStatus:0,ok:false,shapeOk:false,count:0,bytes:0,elapsedMs:Date.now()-started,contentType:"",error:e?.message||"请求失败"};
 }
}
export async function onRequestGet(){
 const results=await Promise.all(tests.map(probe));
 return Response.json({ok:results.some(x=>x.ok),testedAt:new Date().toISOString(),runtime:"Cloudflare Pages Function",results,note:"仅检测 Pages Functions 运行环境到数据源的连通性与返回结构；不代表行情已完整或可用于交易。龙虎榜日期为固定诊断样例，仅用于检测接口结构。"}, {headers:{"cache-control":"no-store, no-cache, must-revalidate"}});
}
