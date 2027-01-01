const $=id=>document.getElementById(id), esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const cnNow=()=>new Date(new Date().toLocaleString("en-US",{timeZone:"Asia/Shanghai"}));
let latestThemeSnapshot=null,latestAnnouncements=[],latestAnnouncementSources=[];
const dateText=cnNow().toLocaleDateString("zh-CN",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit",weekday:"long"});
function editionLabel(){const h=Number(new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Shanghai",hour:"2-digit",hourCycle:"h23"}).format(new Date()));return h>=20?"收盘后晚间版 · 已进入新闻联播后更新时段": "盘前 / 盘中版 · 晚间20:00后补充新闻联播与公告"}
$("reportDate").textContent=dateText;$("reportDay").textContent=dateText;$("posterDate").textContent=dateText;$("updateTime").textContent=editionLabel();
function row(cols){return "<tr>"+cols.map(v=>"<td>"+esc(v)+"</td>").join("")+"</tr>"}
function publishedLabel(value){if(!value)return"发布时间未核实";const d=new Date(value);if(Number.isNaN(+d))return"发布时间未核实";if(d.getUTCHours()===0&&d.getUTCMinutes()===0&&d.getUTCSeconds()===0)return d.toISOString().slice(0,10)+"（仅日期，时分未核实）";return d.toLocaleString("zh-CN")}
function empty(id,msg,span){$(id).innerHTML='<tr><td colspan="'+span+'" class="empty-cell">'+esc(msg)+'</td></tr>'}
async function json(url){const r=await fetch(url+(url.includes("?")?"&":"?")+"t="+Date.now(),{cache:"no-store"});const j=await r.json();if(!r.ok||j.ok===false)throw Error(j.error||"数据暂不可用");return j}
async function calendar(){
 try{
  const j=await json("/api/calendar");
  const items=j.items||[];
  $("calendarRows").innerHTML=items.length?items.map(x=>row([x.dateLabel+" "+x.timeLabel,x.country+" · "+x.title+" · "+x.importanceLabel+"重要性",x.details])).join(""):'<tr><td colspan="3" class="empty-cell">'+(j.ok?"今日及次日暂无符合筛选条件的高重要性财经事件。":"财经日历暂不可用；不会编造事件。")+'</td></tr>';
  $("calendarSource").textContent="范围："+(j.dateRange?.start||"")+" 至 "+(j.dateRange?.end||"")+"；"+(j.sources||[]).map(x=>x.source+"："+(x.ok?"可用":"异常")+"（"+x.count+"）").join("；")+"。未开放的实际值/预期值不补造。";
 }catch(error){
  $("calendarRows").innerHTML='<tr><td colspan="3" class="empty-cell">财经日历读取失败：'+esc(error.message)+'</td></tr>';
  $("calendarSource").textContent="金十财经日历暂不可用："+error.message;
 }
}
async function news(){try{const j=await json("/api/news");const all=j.items||[],evening=all.filter(x=>x.sourceId==="cctv_xwlb"),a=all.filter(x=>x.sourceId!=="cctv_xwlb").slice(0,15);$("newsRows").innerHTML=a.length?a.map(x=>row([x.priority||"待评估",x.title,(x.source||"公开来源")+" · "+publishedLabel(x.publishedAt)])).join(""):'<tr><td colspan="3" class="empty-cell">没有取得可核实的普通财经新闻</td></tr>';$("xwlbRows").innerHTML=evening.length?evening.slice(0,10).map(x=>'<tr><td>央视新闻联播</td><td><a href="'+esc(x.url)+'" target="_blank" rel="noopener">'+esc(x.title)+'</a>'+(x.summary?'<p>'+esc(x.summary)+'</p>':'')+'</td><td>'+esc(publishedLabel(x.publishedAt))+'</td></tr>').join(""):'<tr><td colspan="3" class="empty-cell">本次未采集到可核实的央视新闻联播文章；不能把其他财经新闻当作新闻联播内容。</td></tr>';$("newsStatusRows").innerHTML=(j.sources||[]).map(x=>row([x.source,x.ok?"成功":"失败",String(x.count||0),x.error||"已提取公开文章"])).join("")||'<tr><td colspan="4" class="empty-cell">暂无逐站状态</td></tr>';$("newsSource").textContent="资讯来源可用 "+(j.availableSources??0)+"/"+(j.totalSources??"—")+"；"+(j.note||"请点开原文核实。")}catch(e){empty("newsRows",e.message,3);empty("xwlbRows",e.message,3);empty("newsStatusRows",e.message,4);$("newsSource").textContent="新闻接口不可用："+e.message}}
async function policy(){try{const j=await json("/api/policy");const items=j.items||[];if(items.length){const old=items.slice(0,8).map(x=>row(["政策",x.title,(x.date||"日期待核实")+" · "+(x.source||"政策原文")+(x.tags?.length?" · "+x.tags.join("/"): "")]));$("newsRows").innerHTML=old.join("")+$("newsRows").innerHTML}$("newsSource").textContent+="；政策原文：国务院政策文件库 "+(j.ok?"可用（"+items.length+"条）":"暂不可用")}catch(e){$("newsSource").textContent+="；政策："+e.message}}
async function scan(){try{const codes=readWatchlist().join(",");await json("/api/scan"+(codes?"?codes="+encodeURIComponent(codes):""))}catch(e){console.warn("箱体形态扫描暂不可用：",e.message)}}
async function loadGoodNews(codes){
 latestAnnouncements=[];
 if(!codes){$("goodNewsRows").innerHTML='<tr><td colspan="3" class="empty-cell">当日涨停池没有可查询代码。</td></tr>';return}
 try{
  const j=await json("/api/announcements?codes="+encodeURIComponent(codes));
  const items=j.items||[];latestAnnouncements=items;latestAnnouncementSources=j.sources||[];
  $("goodNewsSource").textContent="查询范围："+j.requestedCodes+"只当日涨停股；"+(j.sources||[]).map(x=>x.source+"："+(x.ok?"可用":"失败")+"（"+x.count+"）"+(x.error?" "+x.error:"")).join("；")+"。仅展示近7天正向关键词公告与公司回复。";
  $("goodNewsRows").innerHTML=items.length?items.slice(0,20).map(x=>{
   const title=x.type==="interaction"?(x.answer||x.title):x.title;
   const detail=x.type==="interaction"?"投资者提问："+(x.question||""):x.summary||"上市公司公告";
   return '<tr><td>'+esc((x.name||"")+" "+x.code)+'</td><td><a href="'+esc(x.url||"#")+'" target="_blank" rel="noopener">'+esc(title)+'</a><small>'+esc(detail)+'</small></td><td>'+esc(x.source+" · "+publishedLabel(x.publishedAt))+'</td></tr>';
  }).join(""):'<tr><td colspan="3" class="empty-cell">近7天未检索到符合正向关键词的公告或公司回复；这不代表公司没有公告。</td></tr>';
 }catch(error){
  $("goodNewsSource").textContent="公告与互动平台查询失败："+error.message;
  $("goodNewsRows").innerHTML='<tr><td colspan="3" class="empty-cell">公告与互动平台数据暂不可用；不以普通新闻替代个股公告。</td></tr>';
 }
}
async function limitup(){
 try{
  const j=await json("/api/limitup");
  const items=j.items||[];
  const ladder=Array.isArray(j.ladder)&&j.ladder.length?j.ladder:[...items].sort((a,b)=>(Number(b.boards)||0)-(Number(a.boards)||0));
  const core=ladder.filter(x=>(Number(x.boards)||0)>=2);
  $("limitStats").textContent=(j.totalLimit??items.length)+" / "+(j.totalDown??"—");
  $("sealRate").textContent=j.sealRate==null?"—":j.sealRate+"%";
  const total=(j.totalLimit||0)+(j.totalBroken||0);
  $("failedRate").textContent=total?((j.totalBroken/total*100).toFixed(1)+"%"):"—";
  $("mood").textContent=j.maxBoards>=5?"高标活跃 · "+j.maxBoards+"板":j.maxBoards>=3?"存在连板梯队 · "+j.maxBoards+"板":"低位轮动 · 最高"+(j.maxBoards||0)+"板";
  $("posterDate").textContent=(j.date||dateText)+(j.date!==j.requestedDate?"（最近交易日）":"");

  // Render the verified limit-up ladder immediately; do not wait for the much slower concept scan.
  $("themeScores").innerHTML=(j.boardDistribution||[]).map(x=>'<div class="score-item"><b>'+esc(x.boards+'连板')+'</b><span>'+esc(x.count+'只：'+x.stocks.map(y=>y.name).join('、'))+'</span></div>').join("")||'<div class="notice">真实涨停池暂未返回连板梯队</div>';
  $("coreRows").innerHTML=core.length?core.slice(0,15).map(x=>row([x.name+" "+x.code,x.boards+"连板",x.industry,"真实涨停池记录；趋势结构与主线地位待复核"])).join(""):'<tr><td colspan="4" class="empty-cell">当日涨停池没有2连板及以上个股；首板不冒充连板核心。</td></tr>';
  $("nextPlan").textContent="真实涨停池日期："+j.date+"；涨停 "+j.totalLimit+" 只、跌停 "+j.totalDown+" 只、炸板 "+j.totalBroken+" 只；最高连板 "+j.maxBoards+" 板。连板梯队与核心池已先按真实涨停池展示；概念题材成分股扫描正在独立进行。"+((j.warnings||[]).length?" 数据提醒："+j.warnings.join("；"):"");

  const codes=items.map(x=>x.code).filter(Boolean).join(",");
  loadGoodNews(codes);
  let conceptThemes=[],conceptOffset=0,conceptTotal=null,conceptScanned=0,conceptFailed=0,conceptIncomplete=0,conceptError="",conceptListFailed=false;
  try{
   const first=await json("/api/themes?offset=0&limit=15&codes="+encodeURIComponent(codes));
   conceptThemes.push(...(first.themes||[]));
   conceptTotal=Number.isFinite(Number(first.totalBoards))?Number(first.totalBoards):null;
   conceptScanned+=first.processed||0;conceptFailed+=first.failedBoards||0;conceptIncomplete+=first.incompleteBoards||0;
   conceptOffset=first.nextOffset;
   while(conceptOffset!==null){
    const offsets=[conceptOffset];
    if(conceptOffset+15<conceptTotal)offsets.push(conceptOffset+15);
    const pages=await Promise.all(offsets.map(o=>json("/api/themes?offset="+o+"&limit=15&codes="+encodeURIComponent(codes))));
    for(const page of pages){conceptThemes.push(...(page.themes||[]));conceptScanned+=page.processed||0;conceptFailed+=page.failedBoards||0;conceptIncomplete+=page.incompleteBoards||0;}
    conceptOffset=offsets[offsets.length-1]+15<conceptTotal?offsets[offsets.length-1]+15:null;
   }
  }catch(te){conceptError=te.message;conceptListFailed=conceptTotal===null}
  latestThemeSnapshot={date:j.date,themes:conceptThemes,meta:{totalBoards:conceptTotal,processed:conceptScanned,failedBoards:conceptListFailed?null:conceptFailed,incompleteBoards:conceptListFailed?null:conceptIncomplete,done:conceptOffset===null&&!conceptError&&!conceptListFailed&&conceptFailed===0&&conceptIncomplete===0,scannedAll:conceptOffset===null&&!conceptError&&!conceptListFailed,stage:conceptListFailed?"board_list":"constituents",error:conceptError||""}};
  conceptThemes.sort((a,b)=>b.limitUpCount-a.limitUpCount||b.change-a.change);
  $("themeRows").innerHTML=conceptThemes.slice(0,15).map((x,i)=>row([i+1+" · "+x.name,x.limitUpCount+"只",x.limitUpStocks.map(y=>y.name).join("、"),x.change.toFixed(2)+"%"])).join("")||'<tr><td colspan="4" class="empty-cell">概念成分股映射未取得有效结果：'+esc(conceptError||(conceptListFailed?"概念板块列表获取失败":"没有概念板块包含当日涨停股"))+'</td></tr>';
  $("nextPlan").textContent="真实涨停池日期："+j.date+"；涨停 "+j.totalLimit+" 只、跌停 "+j.totalDown+" 只、炸板 "+j.totalBroken+" 只；最高连板 "+j.maxBoards+" 板。概念题材按涨停池与概念成分股交集统计："+(conceptListFailed?"概念板块列表获取失败，扫描数量未知："+conceptError:"已扫描 "+conceptScanned+"/"+conceptTotal+" 个概念板块，接口失败 "+conceptFailed+" 个，成分股分页不完整 "+conceptIncomplete+" 个。")+(conceptError?" 映射中断："+conceptError:"")+"；板块目录来源：新浪财经概念目录，共"+conceptTotal+"个分类；分类口径与东方财富567个板块目录不同。"+"；同一股票可计入多个概念，仍需结合政策催化、资金持续性与公告判断。"+((j.warnings||[]).length?" 数据提醒："+j.warnings.join("；"):"");
 }catch(e){
  $("limitStats").textContent="暂不可用";$("mood").textContent="数据待核验";
  $("themeRows").innerHTML='<tr><td colspan="4" class="empty-cell">'+esc(e.message)+'</td></tr>';
  $("themeScores").innerHTML='<div class="notice">涨停梯队接口失败：'+esc(e.message)+'</div>';
  $("coreRows").innerHTML='<tr><td colspan="4" class="empty-cell">真实连板数据暂不可用，不以普通涨幅榜代替。</td></tr>';
 }
}
const WATCH_KEY="stock-wave-watchlist-v1",WATCH_COOLDOWN_KEY="stock-wave-watch-cooldown-v1";
function readWatchlist(){try{return JSON.parse(localStorage.getItem(WATCH_KEY)||"[]").filter(x=>/^\d{6}$/.test(x))}catch{return[]}}
function loadWatchlist(){const el=$("watchInput");if(el)el.value=readWatchlist().join(",");$("watchStatus").textContent=readWatchlist().length?"已保存 "+readWatchlist().length+" 只自选股；仅在本页面打开期间监控。":"尚未设置自选股。"}
function saveWatchlist(){const raw=$("watchInput").value||"",parts=raw.split(/[，,\s]+/).map(x=>x.trim()).filter(Boolean),codes=[...new Set(parts.filter(x=>/^\d{6}$/.test(x)))],bad=parts.filter(x=>!/^\d{6}$/.test(x));if(bad.length){$("watchStatus").textContent="以下代码格式不正确（只接受6位沪深A股代码）："+bad.join("、");return}try{localStorage.setItem(WATCH_KEY,JSON.stringify(codes));$("watchStatus").textContent=codes.length?"已保存 "+codes.length+" 只自选股；同一股票同类异动5分钟内只提醒一次。":"已清空自选股盯盘。"}catch(e){$("watchStatus").textContent="保存失败："+e.message}}
async function enableWatchNotifications(){if(!("Notification"in window)){$("watchStatus").textContent="当前浏览器不支持消息通知。";return}try{const p=await Notification.requestPermission();$("watchStatus").textContent=p==="granted"?"消息通知已允许；页面打开期间会检查自选股异动。":p==="denied"?"通知权限被拒绝，请在浏览器网站设置中允许通知。":"尚未允许通知。"}catch(e){$("watchStatus").textContent="申请通知权限失败："+e.message}}
function notifyWatchlist(items){const codes=new Set(readWatchlist());if(!codes.size)return;const now=cnNow(),cooldown={};try{Object.assign(cooldown,JSON.parse(localStorage.getItem(WATCH_COOLDOWN_KEY)||"{}"))}catch{}const hits=items.filter(x=>codes.has(x.code)),recent=[];for(const x of hits){const parts=x.time.split(":").map(Number);if(parts.length!==3)continue;const eventAt=new Date(now);eventAt.setHours(parts[0],parts[1],parts[2],0);const age=(now-eventAt)/1000;if(age<0||age>180)continue;const key=x.code+":"+x.type,last=Number(cooldown[key])||0;if(Date.now()-last<300000)continue;cooldown[key]=Date.now();recent.push(x)}try{for(const k of Object.keys(cooldown))if(Date.now()-cooldown[k]>86400000)delete cooldown[k];localStorage.setItem(WATCH_COOLDOWN_KEY,JSON.stringify(cooldown))}catch{}if(!recent.length)return;const summary=recent.slice(0,5).map(x=>x.name+"("+x.code+") "+x.typeName+" "+x.time).join("；");$("watchEvents").textContent="最新自选股异动："+summary;if("Notification"in window&&Notification.permission==="granted"){for(const x of recent.slice(0,5)){try{new Notification("自选股异动："+x.name,{body:x.code+" · "+x.typeName+" · "+x.time,tag:"stock-wave-"+x.code+"-"+x.type})}catch{}}}}
async function runDiagnostics(){const btn=$("diagnosticsBtn");btn.disabled=true;btn.textContent="正在检测…";$("diagnosticsStatus").textContent="正在从Cloudflare运行环境检测公开数据源…";$("diagnosticsText").textContent="检测中…";try{const j=await json("/api/diagnostics");const sum=j.summary||{};$("diagnosticsStatus").textContent="请求成功 "+(sum.requestOk??0)+" 项；有数据 "+(sum.dataReturned??0)+" 项；空数据 "+(sum.emptyData??0)+" 项；结构异常 "+(sum.shapeMismatch??0)+" 项；请求失败 "+(sum.requestFailed??0)+" 项。仅代表当前检测时刻。";$("diagnosticsText").textContent=(j.results||[]).map(x=>(x.ok&&x.shapeOk?"正常":x.ok?"结构异常":"失败")+" · "+x.label+" · HTTP "+x.httpStatus+" · 条数 "+x.count+" · "+(x.error||x.preview||"无说明")).join("\n");}catch(e){$("diagnosticsStatus").textContent="诊断接口不可用："+e.message;$("diagnosticsText").textContent=""}finally{btn.disabled=false;btn.textContent="重新检查数据源"}}
async function checkConfig(){const el=$("configStatus");if(!el)return;el.textContent="正在检查服务端配置…";try{const j=await json("/api/status");el.textContent="AI模型："+(j.aiConfigured?"已配置":"未配置")+"；Telegram："+(j.telegramConfigured?"已配置":"未配置")+"；自动日报密钥："+(j.dailyTriggerProtected?"已配置":"未配置")+(j.customAiEndpoint?"；使用自定义AI接口":"；使用默认AI接口")+"；部署分支："+(j.deployBranch||"未知")+"；部署提交："+(j.deployCommit?j.deployCommit.slice(0,12):"环境未提供提交号")+"。仅显示配置状态，不读取密钥。"}catch(e){el.textContent="配置状态读取失败："+e.message}}
async function generateAiReport(){
 const btn=$("aiReportBtn");btn.disabled=true;btn.textContent="正在汇总并分析…";
 $("aiReportStatus").textContent="正在读取新闻、政策、涨停池、公告、龙虎榜、资金和箱体数据。";
 $("aiReportText").textContent="数据读取中…";
 const names=["news","policy","limitup","lhb","flow","scan","survey"];
 const trackedCodes=readWatchlist();
 const settled=await Promise.all(names.map(async name=>{
  const url=name==="scan"&&trackedCodes.length?"/api/scan?codes="+encodeURIComponent(trackedCodes.join(",")):"/api/"+name;
  try{return[name,{ok:true,data:await json(url)}]}
  catch(error){return[name,{ok:false,error:error.message,data:null}]}
 }));
 const data=Object.fromEntries(settled),lu=data.limitup.data;
 if(!lu){
  $("aiReportStatus").textContent="涨停池不可用，不能生成可信的综合报告。";
  $("aiReportText").textContent=settled.filter(([,result])=>!result.ok).map(([name,result])=>name+"："+result.error).join("\n");
  btn.disabled=false;btn.textContent="生成今日综合研判";return;
 }
 await loadGoodNews([...new Set([...readWatchlist(),...(lu.items||[]).map(item=>item.code)].filter(Boolean))].join(","));
 let themes=[],themeStatus="未取得",themeStatusCode="failed",themeMeta=null;
 try{
  if(!latestThemeSnapshot||latestThemeSnapshot.date!==lu.date)await limitup();
  if(latestThemeSnapshot&&latestThemeSnapshot.date===lu.date){
   themes=latestThemeSnapshot.themes||[];themeMeta=latestThemeSnapshot.meta;
   themeStatusCode=themeMeta?.done?"ok":themes.length||themeMeta?.processed?"partial":"failed";
   themeStatus=themeMeta?.stage==="board_list"
    ?"概念板块列表获取失败，扫描数量未知："+(themeMeta?.error||"接口不可用")
    :"已扫描 "+(themeMeta?.processed??0)+"/"+(themeMeta?.totalBoards??"未知")+" 个概念板块；失败 "+(themeMeta?.failedBoards??"未知")+" 个；成分股分页不完整 "+(themeMeta?.incompleteBoards??"未知")+" 个"+(themeMeta?.done?"（全量完成）":"（部分结果）");
  }
 }catch(error){themeStatus="概念映射失败："+error.message;themeStatusCode="failed"}
 const newsData=data.news.data;
 const newsStatus=!data.news.ok||!newsData?"failed":Number(newsData.availableSources)===0?"failed":
  Number(newsData.availableSources)<Number(newsData.totalSources)?"partial":"ok";
 const announcementStatus=latestAnnouncementSources.some(source=>source.ok)
  ?latestAnnouncementSources.some(source=>!source.ok)?"partial":"ok":"failed";
 const financialCodes=/^\d{4}-\d{2}-\d{2}$/.test(String(lu.date||""))?[...new Set([
  ...readWatchlist(),
  ...(data.scan.data?.items||[]).map(item=>item.code),
  ...(data.scan.data?.trackedItems||[]).map(item=>item.code),
  ...(lu.ladder||[]).map(item=>item.code)
 ].filter(code=>/^(0|3|6)\d{5}$/.test(String(code))))].slice(0,8):[];
 const financialResults=await Promise.all(financialCodes.map(async code=>{
  try{return await json("/api/financial?code="+encodeURIComponent(code)+"&asOf="+encodeURIComponent(lu.date))}
  catch(error){return{code,asOf:lu.date,status:"FETCH_FAILED",source:"Eastmoney financial data center",limitations:[error.message]}}
 }));
 const financialStatus=!financialResults.length?"not_requested":
  financialResults.every(result=>result.status==="AVAILABLE")?"ok":
  financialResults.every(result=>result.status==="FETCH_FAILED")?"failed":"partial";
 const scanStatus=!data.scan.ok?"failed":data.scan.data?.warnings?.length||data.scan.data?.failedBoards?"partial":"ok";
 const statuses={
  ...Object.fromEntries(settled.map(([name,result])=>[name,result.ok?"ok":"failed"])),
  news:newsStatus,announcements:announcementStatus,
  financials:financialStatus,
  scan:scanStatus,
  limitup:lu.warnings?.length?"partial":"ok",
  lhb:data.lhb.ok&&data.lhb.data?.warnings?.length?"partial":data.lhb.ok?"ok":"failed",
  themes:themeStatusCode
 };
 const payload={
  date:lu.date,news:newsData,policy:data.policy.data,announcements:latestAnnouncements,
  financials:financialResults,
  limitup:lu,themes,themeMeta,lhb:data.lhb.data,flow:data.flow.data,
  scan:data.scan.data,survey:data.survey.data,statuses
 };
 try{
  const response=await fetch("/api/report",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  const result=await response.json();
  if(!response.ok||!result.ok)throw Error(result.error||"报告生成失败");
  const lifecycleStatus=result.lifecyclePersistence?.status||"UNKNOWN";
  $("aiReportText").textContent=result.report;
  $("aiReportStatus").textContent=(result.mode==="ai"?"AI模型："+(result.model||"已配置"):
   result.mode==="rules_fallback"?"AI服务异常，已回退规则版":"规则版报告（尚未配置AI模型）")+"；"+themeStatus+
   "；接口状态："+settled.map(([name,value])=>name+":"+(value.ok?"成功":"失败")).join("、")+
   "；公告："+announcementStatus+"；六维候选："+(result.integratedAnalysis?.candidateCount??0)+
   "；研究端生命周期存储："+lifecycleStatus+
   (result.lifecyclePersistence?.error?"（"+result.lifecyclePersistence.error+"）":"");
 }catch(error){
  $("aiReportStatus").textContent="报告生成失败："+error.message;
  $("aiReportText").textContent="请稍后重试；如果已配置AI服务，请检查模型地址、模型名称和API Key。";
 }finally{btn.disabled=false;btn.textContent="重新生成今日综合研判"}
}
async function changes(notify=false){try{const j=await json("/api/changes");const items=j.items||[];$("changeRows").innerHTML=items.length?items.slice(0,50).map(x=>row([x.time,x.name+" "+x.code,x.typeName,(x.price==null?"—":x.price.toFixed(2))+" / "+(x.changeRate==null?"—":x.changeRate.toFixed(2)+"%"),(x.volume==null?"":("量 "+x.volume))+(x.amount==null?"":(" · 额 "+(x.amount/1e8).toFixed(2)+"亿"))||"接口未提供"])):'<tr><td colspan="5" class="empty-cell">当前没有取得盘中异动记录；可能处于非交易时段。</td></tr>';$("changeSource").textContent="来源："+(j.source||"东方财富")+"；返回 "+j.returnedCount+"/"+j.totalCount+" 条"+(j.partial?"（当前为部分数据）":"（接口返回范围内完整）")+"；"+(j.note||"异动仅作观察线索。");if(notify)notifyWatchlist(items)}catch(e){empty("changeRows",e.message,5);$("changeSource").textContent="盘中异动接口不可用："+e.message}}
async function flow(){try{const j=await json("/api/flow");$("flowSource").textContent="行情接口："+(j.source||"公开数据")+"。这是行情平台统计的主力资金口径，不是机构专用席位净买入；机构专用席位统计另见龙虎榜模块。";const items=j.stocks||[];if(items.length){$("flowChart").innerHTML=items.slice(0,10).map(x=>{const val=Number(x.net5)||0,max=Math.max(1,...items.map(y=>Math.abs(Number(y.net5)||0)));return '<div class="bar-row"><span class="bar-label">'+esc(x.name)+'</span><div class="bar-track"><div class="bar-fill" style="width:'+Math.max(1,Math.abs(val)/max*100)+'%"></div></div><span class="bar-value">'+(val/1e8).toFixed(2)+'亿</span></div>'}).join("")}else $("flowChart").innerHTML='<div class="notice">接口没有返回五日主力资金数据。</div>'}catch(e){$("flowSource").textContent="资金接口不可用："+e.message}}
async function lhb(){try{const j=await json("/api/lhb"),items=j.items||[],orgs=j.institutions||[],depts=j.departments||[];$("lhbRows").innerHTML=depts.length?depts.slice(0,20).map(x=>row([x.name+(x.org?" · "+x.org:""),"当日活跃营业部",("买 "+(x.buy/1e8).toFixed(2)+"亿 / 卖 "+(x.sell/1e8).toFixed(2)+"亿 / 净 "+(x.net/1e8).toFixed(2)+"亿"),"关联股票："+(x.buyStocks||"未提供")+"；营业部汇总，不代表单只股票席位金额"])).join(""):items.length?items.slice(0,15).map(x=>row([x.name+" "+x.code,"席位明细未提供","净买 "+(x.net/1e8).toFixed(2)+"亿","仅个股龙虎榜汇总"])).join(""):'<tr><td colspan="4" class="empty-cell">最近交易日暂无龙虎榜记录</td></tr>';$("institutionChart").innerHTML=orgs.length?orgs.slice(0,12).map(x=>'<div class="bar-row"><span class="bar-label">'+esc(x.name)+'</span><div class="bar-track"><div class="bar-fill" style="width:'+Math.max(1,Math.abs(x.net)/Math.max(1,...orgs.map(y=>Math.abs(y.net)))*100)+'%"></div></div><span class="bar-value">'+(x.net/1e8).toFixed(2)+'亿 · '+x.buyTimes+'/'+x.sellTimes+'</span></div>').join(""):'<div class="notice">机构专用席位统计暂不可用；'+esc((j.warnings||[]).join("；"))+'</div>';$("lhbSource").textContent="龙虎榜日期："+j.date+"；机构席位按个股汇总，买方/卖方次数分别列示；活跃营业部按当日总买卖额统计。"+((j.warnings||[]).length?" "+j.warnings.join("；"):"")}catch(e){empty("lhbRows",e.message,4);$("lhbSource").textContent="龙虎榜数据暂不可用："+e.message;$("institutionChart").innerHTML='<div class="notice">机构席位数据暂不可用：'+esc(e.message)+'</div>'}}
async function update(){ $("updateBtn").disabled=true;$("updateBtn").textContent="正在更新…";await Promise.all([news(),calendar()]);await policy();await Promise.allSettled([scan(),limitup(),changes(),flow(),lhb()]);$("updateTime").textContent=editionLabel()+" · 数据刷新 "+new Date().toLocaleTimeString("zh-CN",{timeZone:"Asia/Shanghai"});$("updateBtn").disabled=false;$("updateBtn").textContent="更新今日专刊"}
$("aiReportBtn").addEventListener("click",generateAiReport);$("configCheckBtn").addEventListener("click",checkConfig);$("diagnosticsBtn").addEventListener("click",runDiagnostics);checkConfig();loadWatchlist();$("watchSaveBtn").addEventListener("click",saveWatchlist);$("watchNotifyBtn").addEventListener("click",enableWatchNotifications);setInterval(()=>{if(!document.hidden)changes(true)},60000);$("updateBtn").addEventListener("click",update);$("refreshBtn").addEventListener("click",update);update();