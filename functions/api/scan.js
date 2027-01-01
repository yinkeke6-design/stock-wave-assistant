const BASE="https://push2.eastmoney.com";
const HIST="https://push2his.eastmoney.com";
const headers={"User-Agent":"Mozilla/5.0","Referer":"https://quote.eastmoney.com/"};
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
async function getJson(url){const urls=[url];if(url.startsWith(BASE+"/"))urls.push(url.replace(BASE,"https://push2delay.eastmoney.com"));let last="未知错误";for(const target of urls){for(let i=0;i<2;i++){try{const r=await fetch(target,{headers,signal:AbortSignal.timeout(9000)});if(!r.ok){last="行情源 HTTP "+r.status;continue}return await r.json()}catch(e){last=e?.message||"网络请求失败"}}}throw new Error(last+"（主行情域名及备用域名均未成功）")}
function secid(code){return (/^(6|5|9)/.test(code)?"1.":"0.")+code}
function mean(a){return a.length?a.reduce((s,x)=>s+x,0)/a.length:0}
async function pool(items,limit,fn){const out=new Array(items.length);let next=0;await Promise.all(Array.from({length:limit},async()=>{while(true){const i=next++;if(i>=items.length)return;try{out[i]=await fn(items[i],i)}catch{out[i]=null}}}));return out}
async function kline(code){const url=HIST+"/api/qt/stock/kline/get?secid="+secid(code)+"&klt=101&fqt=1&beg=20250101&end=20500101&lmt=320&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61";const h=await getJson(url);return(h?.data?.klines||[]).map(k=>k.split(","))}
export function analyzeRows(rows,q,b,watchContext=false){
 if(rows.length<85)return null;
 const a=rows.map(r=>({date:r[0],close:+r[2],high:+r[3],low:+r[4],vol:+r[5]||0,turnover:+r[10]||0})).filter(x=>x.close>0&&x.high>0&&x.low>0);
 if(a.length<85)return null;
 const last=a.at(-1),prev=a.at(-2),hist=a.slice(-66,-6);
 if(hist.length<50)return null;
 const longBase=a.slice(-270,-20),mediumBase=a.slice(-140,-20);
 const base=longBase.length>=250?longBase:mediumBase.length>=120?mediumBase:hist;
 const baseWindow=base===longBase?"250_TRADING_SESSIONS":base===mediumBase?"120_TRADING_SESSIONS":"INSUFFICIENT_HISTORY";
 const historyQualified=base.length>=120;
 const hi=Math.max(...base.map(x=>x.high)),lo=Math.min(...base.map(x=>x.low)),width=(hi-lo)/lo,pos=(last.close-lo)/(hi-lo||1);
 const near=last.close>=hi*.94&&last.close<=hi*1.025;
 const recent20=a.slice(-20),v5=mean(a.slice(-5).map(x=>x.vol)),v20=mean(a.slice(-26,-1).map(x=>x.vol));
 const ma20=mean(a.slice(-20).map(x=>x.close)),ma60=mean(a.slice(-60).map(x=>x.close)),change=Number(q.f3)||0;
 const undercut=recent20.some(x=>x.low<lo*.985&&x.low>lo*.94);
 const reclaimed=recent20.slice(-3).every(x=>x.close>lo*1.01);
 const falseBreak=base.length>=120&&width<=.42&&undercut&&reclaimed&&last.close>=ma20*.98&&ma20>=ma60*.94;
 const rangePct=x=>(x.high-x.low)/x.close;
 const recentRange=mean(a.slice(-20).map(rangePct)),priorRange=mean(a.slice(-40,-20).map(rangePct));
 const contraction=priorRange>0?recentRange/priorRange:1;
 const breakout=last.close>hi*1.015&&last.vol>v20*1.35&&change<=8.5;
 const pullback=prev.close>hi*1.015&&last.close>=hi*.985&&last.close<=hi*1.025&&change<=5;
 let stage="",score=0,why=[];
 if(falseBreak){stage="疑似假跌破修复观察";score+=20;why.push("半年以上箱体下沿曾被短暂跌破，近3日重新收回支撑；仅是价格行为特征，不代表能证明庄家洗盘")}
 else if(pullback){stage="突破回踩确认";score+=27;why.push("突破后回踩箱顶附近")}
 else if(breakout){stage="刚刚放量突破";score+=25;why.push("收盘有效站上箱顶且当日放量")}
 else if(near){stage="即将突破观察";score+=25;why.push("股价接近箱体上沿")}
 const supportBreak=last.close<lo*.985;
 const trendHeld=last.close>=ma20&&ma20>=ma60*.97&&last.close>=hi*.985;
 const widthQualified=width>=.08&&width<=.42;
 const contractionQualified=contraction<=1.0;
 if(widthQualified){score+=20;why.push(base.length>=250?"250交易日箱体宽度不超过42%":"120交易日箱体宽度不超过42%")}
 if(contraction<=.88){score+=15;why.push("近20日振幅较前20日收敛")}else if(contraction<=1.0){score+=8;why.push("近期振幅略有收敛")}
 if(!stage||!historyQualified||!widthQualified||!contractionQualified){
  if(!watchContext)return null;
  stage=!historyQualified?"数据不足":supportBreak?"支撑位失守复核":trendHeld?"趋势延续跟踪":"结构转弱观察";
  why.push(!historyQualified?"有效历史bars不足120，不能计算长底结构":supportBreak?"收盘低于历史箱体下沿，需人工复核风险":
   trendHeld?"收盘与均线仍在箱顶附近，继续跟踪":"趋势条件转弱，提示复核但不自动退出");
 }
 if(v20>0&&v5/v20<.9){score+=10;why.push("近5日均量低于近20日均量")}
 if(pos>=.82){score+=10;why.push("处于箱体上部")}
 if(last.close>=ma20){score+=8;why.push("收盘站在20日线上方")}
 if(ma20>=ma60*.97){score+=5;why.push("中期均线未明显走弱")}
 if(change>7){score-=8;why.push("当日涨幅偏大，谨防追高")}
 const lifecycleSignal=!historyQualified?"UNKNOWN":supportBreak?"EXIT_REVIEW":
  stage==="刚刚放量突破"||stage==="突破回踩确认"?"STARTUP_CANDIDATE":
  stage==="即将突破观察"||stage==="疑似假跌破修复观察"?"PRELAUNCH_WATCH":
  stage==="趋势延续跟踪"?"TRACKING_CONTEXT":"RISK_WARNING";
 return{code:String(q.f12),name:String(q.f14||q.f12),price:Number(q.f2)||last.close,change,score,stage,board:b.name,boxHigh:Number(hi.toFixed(2)),boxLow:Number(lo.toFixed(2)),boxDays:base.length,baseWindow,boxWidth:Number((width*100).toFixed(1)),volumeRatio:Number((v20?v5/v20:0).toFixed(2)),contraction:Number(contraction.toFixed(2)),turnoverPct:Number(q.f8??last.turnover)||null,ma20:Number(ma20.toFixed(2)),ma60:Number(ma60.toFixed(2)),supportBreak,lifecycleSignal,date:last.date,reason:why.join("；")+"。历史形态初筛，需人工核对。"}
}
export async function onRequestGet({request}){const u=new URL(request.url);if(!u.pathname.endsWith("/api/scan"))return json({ok:false,error:"Not found"},404);try{
 const requestedTrackedCodes=[...new Set((u.searchParams.get("codes")||"").split(",").filter(code=>/^(0|3|6)\d{5}$/.test(code)))];
 const trackedCodes=requestedTrackedCodes.slice(0,15);
 const trackingWarnings=requestedTrackedCodes.length>trackedCodes.length?["自选跟踪最多处理15只；其余代码本次未扫描。"]:[];
 const trackedItems=await pool(trackedCodes,4,async code=>{
  try{
   const rows=await kline(code),last=rows.at(-1),previous=rows.at(-2);
   if(!last||!previous)return{code,name:code,stage:"数据不足",lifecycleSignal:"UNKNOWN",date:null,reason:"未取得足够历史日线，不判断失效或退出。"};
   const close=Number(last[2]),priorClose=Number(previous[2]);
   const q={f12:code,f14:code,f2:close,f3:priorClose?(close/priorClose-1)*100:0,f8:last[10]};
   return analyzeRows(rows,q,{name:"自选跟踪"},true)||{code,name:code,stage:"数据不足",lifecycleSignal:"UNKNOWN",date:last[0],reason:"有效日线不足，不判断失效或退出。"};
  }catch(error){
   return{code,name:code,stage:"数据请求失败",lifecycleSignal:"UNKNOWN",date:null,reason:String(error?.message||"行情请求失败").slice(0,160)};
  }
 });
 let groups=[];
 const observedDate=()=>[...trackedItems.map(item=>item.date),...groups.flatMap(group=>group.dates||[])].filter(Boolean).sort().at(-1)||"—";
 const trackedOnly=(reason)=>json({
  ok:true,scanned:0,qualified:0,items:[],trackedItems,
  date:observedDate(),
  warnings:[...trackingWarnings,...trackedItems.filter(item=>item.lifecycleSignal==="UNKNOWN").map(item=>item.code+" 跟踪数据不足"),"强势板块扫描失败："+reason],
  coverage:{type:"watchlist_only"},
  note:"只返回请求代码的跟踪行情；强势板块扫描失败，不视为全市场结果。"
 });
 const boardUrl=BASE+"/api/qt/clist/get?pn=1&pz=500&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2,m:90+t:3&fields=f12,f14,f2,f3,f5,f6,f8";
 let br;try{br=await getJson(boardUrl)}catch(e){
  if(!trackedCodes.length)throw new Error("获取强势板块列表失败："+e.message);
  return trackedOnly(e.message);
 }
 const nonIndustryBoard=/昨日连板|连板|历史新高|阶段新高|昨日涨停|昨日跌停|涨停家数|跌停家数|昨日首板|昨日炸板|昨日反包|昨日连涨|昨日连跌|昨日振幅|昨日换手|昨日成交额/;
 const boards=(br?.data?.diff||[]).filter(x=>x.f12&&x.f14&&Number(x.f2)>0&&!nonIndustryBoard.test(String(x.f14))).sort((a,b)=>(Number(b.f3)||0)-(Number(a.f3)||0)).slice(0,8).map(x=>({code:String(x.f12),name:String(x.f14),change:Number(x.f3)||0}));
 if(!boards.length){
  if(!trackedCodes.length)throw new Error("未取得板块列表，可能是行情接口调整或限流");
  return trackedOnly("未取得板块列表，可能是行情接口调整或限流");
 }
 const groupResults=await pool(boards,4,async b=>{
  const url=BASE+"/api/qt/clist/get?pn=1&pz=80&po=1&np=1&fltt=2&invt=2&fid=f6&fs=b:"+b.code+"&fields=f12,f14,f2,f3,f5,f6,f8";
  const data=await getJson(url);
  const members=(data?.data?.diff||[]).filter(x=>x.f12&&x.f14&&Number(x.f2)>0&&!String(x.f14).includes("ST")).slice(0,15);
  const found=await pool(members,8,async q=>{
   const rows=await kline(String(q.f12));
   return{item:analyzeRows(rows,q,b),date:rows.at(-1)?.[0]||""};
  });
  return{board:b,members:members.length,items:found.filter(Boolean).map(result=>result.item).filter(Boolean),dates:found.filter(Boolean).map(result=>result.date)}
 });
 const failed=groupResults.filter(g=>!g);
 groups=groupResults.filter(Boolean);
 if(!groups.length){
  if(!trackedCodes.length)throw new Error("所有强势板块成分股请求均失败，请稍后重试或检查行情接口");
  return trackedOnly("所有强势板块成分股请求均失败，请稍后重试或检查行情接口");
 }
 const all=groups.flatMap(g=>g.items||[]).sort((a,b)=>b.score-a.score),unique=[...new Map(all.map(x=>[x.code,x])).values()];
 const stages=["疑似假跌破修复观察","即将突破观察","刚刚放量突破","突破回踩确认"];
 const items=stages.flatMap(s=>unique.filter(x=>x.stage===s).sort((a,b)=>b.score-a.score).slice(0,15));
 const date=observedDate();
 return json({ok:true,scanned:groups.reduce((n,g)=>n+(g.members||0),0),qualified:unique.length,items,trackedItems,boards:groups.map(g=>({name:g.board.name,change:g.board.change,count:(g.items||[]).length})),failedBoards:failed.length,date,warnings:[...trackingWarnings,...trackedItems.filter(item=>item.lifecycleSignal==="UNKNOWN").map(item=>item.code+" 跟踪数据不足")],coverage:{type:"sampled_strong_boards",boardLimit:8,memberLimitPerBoard:15,label:"启动雷达仍是强势板块抽样；自选跟踪仅覆盖请求代码，不是全市场观察池。"},note:"扫描涨幅靠前且排除连板、新高等行情标签的最多8个强势板块，每板块最多15只成分股；250个有效交易日用于长底，历史不足时降级为120个交易日；长期横盘与技术形态只进入观察，不构成买入信号。"}
 )}catch(e){return json({ok:false,error:"扫描失败："+e.message},502)}}
