const headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36","Referer":"https://quote.eastmoney.com/","Accept":"application/json,text/plain,*/*"};
const cnDate=()=>new Date(Date.now()+8*3600*1000).toISOString().slice(0,10).replace(/-/g,"");
const cnDateDash=(offset=0)=>{const d=new Date(Date.now()+8*3600*1000);d.setUTCDate(d.getUTCDate()+offset);return d.toISOString().slice(0,10)};
const monthStart=cnDateDash().slice(0,8)+"01";
const tests=[
 {id:"eastmoney_stock_changes",label:"东方财富盘中个股异动",url:"https://push2ex.eastmoney.com/getAllStockChanges?type=8201,8202,8193,4&ut=7eea3edcaed734bea9cbfc24409ed989&pageindex=0&pagesize=20&dpt=wzchanges&_="+Date.now(),shape:j=>!!j?.data&&Array.isArray(j.data.allstock)&&j.data.tc!==undefined,count:j=>j?.data?.allstock?.length||0,preview:j=>JSON.stringify(j?.data?.allstock?.[0]||j).slice(0,260)},
 {id:"eastmoney_org_survey",label:"东方财富机构调研记录",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ORG_SURVEY&columns=SECURITY_CODE,SECURITY_NAME_ABBR,ORG_COUNT,RECEIVE_DATE,SECUCODE&filter="+encodeURIComponent("(RECEIVE_DATE>='"+monthStart+"')(RECEIVE_DATE<='"+cnDateDash()+"')")+"&pageNumber=1&pageSize=20&sortColumns=RECEIVE_DATE&sortTypes=-1&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0,preview:j=>JSON.stringify(j?.result?.data?.[0]||j).slice(0,260)},
 {id:"eastmoney_lhb_institutions",label:"东方财富机构专用席位日统计",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ORGANIZATION_TRADE_DETAILS&columns=ALL&filter=(TRADE_DATE%3E%3D%27"+cnDateDash(-8)+"%27)(TRADE_DATE%3C%3D%27"+cnDateDash()+"%27)&pageNumber=1&pageSize=500&sortColumns=NET_BUY_AMT,TRADE_DATE,SECURITY_CODE&sortTypes=-1,-1,1&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0,preview:j=>JSON.stringify(j?.result?.data?.[0]||j).slice(0,260)},
 {id:"eastmoney_lhb_departments",label:"东方财富活跃营业部日汇总",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_OPERATEDEPT_ACTIVE&columns=ALL&filter=(ONLIST_DATE%3E%3D%27"+cnDateDash(-8)+"%27)(ONLIST_DATE%3C%3D%27"+cnDateDash()+"%27)&pageNumber=1&pageSize=5000&sortColumns=TOTAL_NETAMT,ONLIST_DATE,OPERATEDEPT_CODE&sortTypes=-1,-1,1&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0,preview:j=>JSON.stringify(j?.result?.data?.[0]||j).slice(0,260)},
 {id:"eastmoney_limitup_pool",label:"东方财富真实涨停池（含连板数）",url:"https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=fbt%3Aasc&date="+cnDate()+"&_="+Date.now(),shape:j=>!!j?.data&&(Array.isArray(j.data.pool)||j.data.tc!==undefined),count:j=>j?.data?.tc??j?.data?.pool?.length??0,preview:j=>JSON.stringify(j?.data||j).slice(0,260)},
 {id:"eastmoney_down_pool",label:"东方财富真实跌停池",url:"https://push2ex.eastmoney.com/getTopicDTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=fund%3Aasc&date="+cnDate()+"&_="+Date.now(),shape:j=>!!j?.data&&(Array.isArray(j.data.pool)||j.data.tc!==undefined),count:j=>j?.data?.tc??j?.data?.pool?.length??0},
 {id:"eastmoney_broken_pool",label:"东方财富真实炸板池",url:"https://push2ex.eastmoney.com/getTopicZBPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=fbt%3Aasc&date="+cnDate()+"&_="+Date.now(),shape:j=>!!j?.data&&(Array.isArray(j.data.pool)||j.data.tc!==undefined),count:j=>j?.data?.tc??j?.data?.pool?.length??0},
 {id:"eastmoney_industry_board_ex",label:"东方财富 push2ex 行业板块排行",url:"https://push2ex.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%2Bt%3A2%2Bf%3A!50&fields=f12,f14,f3,f62,f128,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_industry_board_delay_v2",label:"东方财富延迟域名行业板块排行",url:"https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%2Bt%3A2%2Bf%3A!50&fields=f12,f14,f3,f62,f128,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_concept_board_delay_v2",label:"东方财富延迟域名概念板块排行",url:"https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%2Bt%3A3%2Bf%3A!50&fields=f12,f14,f3,f62,f128,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_industry_board_v2",label:"东方财富行业板块排行备用参数",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%2Bt%3A2%2Bf%3A!50&fields=f12,f14,f3,f62,f128,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_concept_board_v2",label:"东方财富概念板块排行备用参数",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%2Bt%3A3%2Bf%3A!50&fields=f12,f14,f3,f62,f128,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},

 {id:"eastmoney_board_delay",label:"东方财富延迟板块列表",url:"https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_board_alt",label:"东方财富板块列表备用筛选",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:1&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_concept_board_live",label:"东方财富概念板块实时排行（AKShare验证参数）",url:"https://79.push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f12&fs=m%3A90%20t%3A3%20f%3A!50&fields=f2,f3,f8,f12,f14,f104,f105,f128,f136,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0,preview:j=>JSON.stringify(j?.data?.diff?.[0]||j).slice(0,260)},
 {id:"eastmoney_industry_board_live",label:"东方财富行业板块实时排行（AKShare验证参数）",url:"https://79.push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m%3A90%20t%3A2%20f%3A!50&fields=f2,f3,f4,f8,f12,f14,f20,f104,f105,f128,f136,f140",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0,preview:j=>JSON.stringify(j?.data?.diff?.[0]||j).slice(0,260)},
 {id:"eastmoney_concept_constituents",label:"东方财富概念板块成分股接口",url:"https://29.push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f12&fs=b%3ABK06551%20f%3A!50&fields=f12,f14",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0,preview:j=>JSON.stringify(j?.data?.diff?.[0]||j).slice(0,220)},
 {id:"eastmoney_datacenter_sector",label:"东方财富数据中心行业板块",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT行业板块指数&columns=ALL&pageNumber=1&pageSize=5&sortColumns=涨跌幅&sortTypes=-1&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0,preview:j=>JSON.stringify(j).slice(0,220)},

 {id:"eastmoney_board",label:"东方财富板块列表",url:"https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3",shape:j=>Array.isArray(j?.data?.diff),count:j=>j?.data?.diff?.length||0},
 {id:"eastmoney_kline",label:"东方财富历史K线",url:"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.600000&klt=101&fqt=1&beg=20260101&end=20500101&lmt=5&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",shape:j=>Array.isArray(j?.data?.klines),count:j=>j?.data?.klines?.length||0},
 {id:"eastmoney_lhb",label:"东方财富龙虎榜",url:"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_DAILYBILLBOARD_DETAILSNEW&columns=SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,BILLBOARD_NET_AMT&filter=(TRADE_DATE%3E%3D%27"+cnDateDash(-8)+"%27)(TRADE_DATE%3C%3D%27"+cnDateDash()+"%27)&pageNumber=1&pageSize=5&source=WEB&client=WEB",shape:j=>Array.isArray(j?.result?.data),count:j=>j?.result?.data?.length||0},
 {id:"ths_sector_page",label:"同花顺概念板块页面",url:"https://q.10jqka.com.cn/gn/",shape:t=>/\/gn\/detail\/code\/\d+\//.test(t),count:t=>[...t.matchAll(/\/gn\/detail\/code\/\d+\//g)].length,preview:t=>t.slice(0,260)},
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
  return{id:test.id,label:test.label,httpStatus:r.status,ok:r.ok&&body.length>0,shapeOk,count,dataStatus:!r.ok?"http_error":!body.length?"empty_body":!shapeOk?"shape_mismatch":count===0?"empty_data":"data_returned",preview,bytes:body.length,elapsedMs:Date.now()-started,contentType:r.headers.get("content-type")||"",error:r.ok?(shapeOk&&count===0?"接口结构正常，但本次没有返回记录":""):("HTTP "+r.status)};
 }catch(e){
  return{id:test.id,label:test.label,httpStatus:0,ok:false,shapeOk:false,count:0,dataStatus:"request_error",bytes:0,elapsedMs:Date.now()-started,contentType:"",error:e?.message||"请求失败"};
 }
}
export async function onRequestGet(){
 const results=await Promise.all(tests.map(probe));
 return Response.json({ok:results.some(x=>x.ok),dataOk:results.some(x=>x.ok&&x.shapeOk&&x.count>0),summary:{requestOk:results.filter(x=>x.ok).length,dataReturned:results.filter(x=>x.dataStatus==="data_returned").length,emptyData:results.filter(x=>x.dataStatus==="empty_data").length,shapeMismatch:results.filter(x=>x.dataStatus==="shape_mismatch").length,requestFailed:results.filter(x=>x.dataStatus==="request_error"||x.dataStatus==="http_error").length},testedAt:new Date().toISOString(),runtime:"Cloudflare Pages Function",results,note:"仅检测 Pages Functions 运行环境到数据源的连通性与返回结构；不代表行情已完整或可用于交易。龙虎榜日期为固定诊断样例，仅用于检测接口结构。"}, {headers:{"cache-control":"no-store, no-cache, must-revalidate"}});
}
