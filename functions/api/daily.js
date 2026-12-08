const json=(d,s=200)=>Response.json(d,{status:s,headers:{"cache-control":"no-store"}});
async function getJson(url){const r=await fetch(url,{headers:{"Accept":"application/json"},signal:AbortSignal.timeout(22000)});if(!r.ok)throw new Error(url+" HTTP "+r.status);const j=await r.json();if(j?.ok===false)throw new Error(j.error||"接口返回失败");return j}
export async function onRequestPost({request,env}){
 if(!env.PUSH_SECRET)return json({ok:false,error:"Cloudflare Pages 尚未配置 PUSH_SECRET"},503);
 if(request.headers.get("x-push-secret")!==env.PUSH_SECRET)return json({ok:false,error:"未授权"},401);
 const base=new URL(request.url).origin;
 const names=["news","policy","limitup","lhb","flow","scan","survey"];
 const settled=await Promise.all(names.map(async name=>{try{return[name,{ok:true,data:await getJson(base+"/api/"+name)}]}catch(e){return[name,{ok:false,error:e.message,data:null}]}}));
 const result=Object.fromEntries(settled),lu=result.limitup.data;
 if(!lu)return json({ok:false,error:"涨停池数据不可用，停止生成自动报告",statuses:Object.fromEntries(settled.map(([k,v])=>[k,v.ok? "ok":"failed"]))},502);
 if(lu.isLatestTradingDay===false)return json({ok:true,skipped:true,pushed:false,date:lu.date,reason:"今日未取得当日涨停池（可能为休市日或行情尚未更新），为避免重复推送上一交易日内容，本次跳过。"});
 let themes=[],themeScanMeta=null;
 try{
  const codes=(lu.items||[]).map(x=>x.code).filter(Boolean).join(",");
  if(!codes)throw new Error("涨停池没有可用于概念映射的股票代码");
  let nextOffset=0,totalBoards=0,processed=0,failedBoards=0,incompleteBoards=0,requestFailed=false,requestError="",rounds=0;
  while(nextOffset!==null&&rounds<21){
   const offsets=[nextOffset];
   if(rounds>0&&totalBoards>nextOffset+15)offsets.push(nextOffset+15);
   const pages=await Promise.allSettled(offsets.map(offset=>getJson(base+"/api/themes?offset="+offset+"&limit=15&codes="+encodeURIComponent(codes))));
   for(let i=0;i<pages.length;i++){
    const page=pages[i];
    if(page.status==="rejected"){requestFailed=true;requestError=page.reason?.message||"概念分页请求失败";continue}
    const t=page.value;themes.push(...(t.themes||[]));totalBoards=t.totalBoards||totalBoards;processed+=t.processed||0;failedBoards+=t.failedBoards||0;incompleteBoards+=t.incompleteBoards||0;
   }
   if(requestFailed)break;
   const lastOffset=offsets[offsets.length-1];
   nextOffset=lastOffset+15<totalBoards?lastOffset+15:null;
   rounds++;
  }
  const scannedAll=nextOffset===null&&!requestFailed;
  const done=scannedAll&&failedBoards===0&&incompleteBoards===0;
  themeScanMeta={totalBoards,processed,failedBoards,incompleteBoards,done,scannedAll};
  result.themes={ok:true,partial:!done,...themeScanMeta,data:{themes},error:requestError||""};
  themes.sort((a,b)=>(b.limitUpCount||0)-(a.limitUpCount||0)||(b.change||0)-(a.change||0));
  if(requestFailed)result.themes.error=requestError;
 }catch(e){
  if(themes.length){themeScanMeta={...(themeScanMeta||{}),done:false,scannedAll:false};result.themes={ok:true,partial:true,error:e.message,...themeScanMeta,data:{themes}}}
  else{themeScanMeta={totalBoards:null,processed:0,failedBoards:null,incompleteBoards:null,done:false,scannedAll:false,stage:"board_list",error:e.message};result.themes={ok:false,error:e.message,...themeScanMeta,data:null}}
 }
 const newsData=result.news.data,newsStatus=!result.news.ok||!newsData?"failed":Number(newsData.availableSources)===0?"failed":Number(newsData.availableSources)<Number(newsData.totalSources)?"partial":"ok";
 const themeMeta=result.themes?.ok?themeScanMeta:null;
 const statuses=Object.fromEntries(settled.map(([k,v])=>[k,v.ok?"ok":"failed"]));statuses.news=newsStatus;statuses.limitup=lu.warnings?.length?"partial":statuses.limitup;statuses.lhb=result.lhb.ok&&result.lhb.data?.warnings?.length?"partial":statuses.lhb;statuses.themes=!result.themes?.ok?"failed":result.themes.done?"ok":"partial";
 const payload={date:lu.date,news:newsData,policy:result.policy.data,limitup:lu,themes,themeMeta,lhb:result.lhb.data,flow:result.flow.data,scan:result.scan.data,survey:result.survey.data,statuses};
 let report;
 try{const r=await fetch(base+"/api/report",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),signal:AbortSignal.timeout(30000)});report=await r.json();if(!r.ok||!report.ok)throw new Error(report.error||"报告生成失败")}catch(e){return json({ok:false,error:"报告生成失败："+e.message},502)}
 const message="【A股波段助手·每日研判】\n"+(lu.date||"交易日未确认")+"\n\n"+report.report;
 if(!env.TELEGRAM_BOT_TOKEN||!env.TELEGRAM_CHAT_ID)return json({ok:true,report:report.report,mode:report.mode,pushed:false,reason:"未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID；报告已生成但未推送。",statuses:payload.statuses});
 try{
  const tg=await fetch("https://api.telegram.org/bot"+env.TELEGRAM_BOT_TOKEN+"/sendMessage",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({chat_id:env.TELEGRAM_CHAT_ID,text:message.slice(0,3900),disable_web_page_preview:true}),signal:AbortSignal.timeout(12000)});
  const t=await tg.json();if(!tg.ok||!t.ok)throw new Error(t.description||"Telegram API请求失败");
  return json({ok:true,report:report.report,mode:report.mode,pushed:true,messageId:t.result?.message_id||null,statuses:payload.statuses});
 }catch(e){return json({ok:true,report:report.report,mode:report.mode,pushed:false,reason:"Telegram推送失败："+e.message,statuses:payload.statuses})}
}
