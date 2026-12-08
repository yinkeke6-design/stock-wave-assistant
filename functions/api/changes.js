const BASE = "https://push2ex.eastmoney.com";
const TYPES = [8201,8202,8193,4,32,64,8207,8209,8211,8213,8215,16,8204,8203,8194,8,128,8208,8210,8212,8214,8216];
const NAMES = {
  8201:"火箭发射",8202:"快速反弹",8193:"大笔买入",4:"封涨停板",32:"打开跌停板",
  64:"有大买盘",8207:"竞价上涨",8209:"高开5日线",8211:"向上缺口",8213:"60日新高",
  8215:"60日大幅上涨",16:"打开涨停板",8204:"加速下跌",8203:"高台跳水",8194:"大笔卖出",
  8:"封跌停板",128:"有大卖盘",8208:"竞价下跌",8210:"低开5日线",8212:"向下缺口",
  8214:"60日新低",8216:"60日大幅下跌"
};
const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"public, max-age=20"}});
function num(v){const n=Number(v);return Number.isFinite(n)?n:null}
function parseInfo(raw,type){
  const p=String(raw||"").split(",").map(num),out={price:null,changeRate:null,volume:null,amount:null};
  if([8201,8202,8203,8204,8207,8208,8209,8210,8215,8216].includes(type)){
    out.changeRate=p[0]==null?null:p[0]*100;out.price=p[1]??null;
  }else if([8193,8194,64,128].includes(type)){
    out.volume=p[0]??null;out.price=p[1]??null;out.changeRate=p[2]==null?null:p[2]*100;out.amount=p[3]??null;
  }else if([4,8].includes(type)){
    out.price=p[0]??null;out.volume=p[1]??null;out.changeRate=p[3]==null?null:p[3]*100;
  }else if([16,32].includes(type)){
    out.price=p[0]??null;out.changeRate=p[1]==null?null:p[1]*100;
  }else if([8213,8214].includes(type)){
    out.price=p[0]??null;out.changeRate=p[2]==null?null:p[2]*100;
  }else{
    out.volume=p[0]??null;out.price=p[1]??null;out.changeRate=p[2]==null?null:p[2]*100;out.amount=p[3]??null;
  }
  return out;
}
function timeText(v){
  const n=Number(v);if(!Number.isFinite(n))return "—";
  const s=String(Math.trunc(n)).padStart(6,"0");
  return s.slice(0,2)+":"+s.slice(2,4)+":"+s.slice(4,6);
}
export async function onRequestGet(){
  try{
    const url=BASE+"/getAllStockChanges?type="+TYPES.join(",")+"&ut=7eea3edcaed734bea9cbfc24409ed989&pageindex=0&pagesize=200&dpt=wzchanges&_="+Date.now();
    const response=await fetch(url,{headers:{"User-Agent":"Mozilla/5.0","Referer":"https://quote.eastmoney.com/"},signal:AbortSignal.timeout(10000)});
    if(!response.ok)throw new Error("东方财富异动接口 HTTP "+response.status);
    let body=await response.text();
    if(!body.trim())throw new Error("异动接口返回空内容");
    if(!body.trim().startsWith("{")){
      const match=body.match(/^\w+\((.*)\)\s*;?$/s);
      if(!match)throw new Error("异动接口返回格式无法识别");
      body=match[1];
    }
    const payload=JSON.parse(body),data=payload?.data;
    if(!data||!Array.isArray(data.allstock)||!Number.isFinite(Number(data.tc)))throw new Error("异动接口字段结构变化，未能确认数据完整性");
    const items=data.allstock.map(x=>{
      const type=Number(x.t),detail=parseInfo(x.i,type);
      return {time:timeText(x.tm),code:String(x.c||""),name:String(x.n||""),market:Number(x.m),type,typeName:NAMES[type]||("异动类型 "+type),...detail};
    }).filter(x=>x.code&&x.name&&NAMES[x.type]);
    const rawReturnedCount=items.length;
    const excludedNonAShareCount=items.filter(x=>/^(200|900)/.test(x.code)).length;
    const aShareItems=items.filter(x=>!/^(200|900)/.test(x.code));
    const totalCount=Number(data.tc)||0;
    return json({ok:true,source:"东方财富公开个股异动接口（仅保留沪深A股，过滤B股代码）",updatedAt:new Date().toISOString(),totalCount,rawReturnedCount,returnedCount:aShareItems.length,excludedNonAShareCount,partial:data.allstock.length<totalCount,items:aShareItems,note:"盘中异动是行情事件提示，不等于主线确认或买入信号；已过滤深市200开头、沪市900开头的B股代码；当前展示接口第一页，若原始返回条数少于总数会明确标记部分数据。"});
  }catch(e){return json({ok:false,error:"盘中异动暂不可用："+(e?.message||"未知错误")},502)}
}
