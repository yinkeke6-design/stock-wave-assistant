const $=id=>document.getElementById(id);
const fmt=n=>Number(n||0).toLocaleString("zh-CN",{maximumFractionDigits:2});
let latest=[];
function getWatch(){try{return JSON.parse(localStorage.getItem("wave_watch")||"[]")}catch{return[]}}
function setWatch(a){localStorage.setItem("wave_watch",JSON.stringify(a));renderWatch()}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
async function loadSurvey(){
 const box=$("surveyList");if(!box)return;
 try{
  const r=await fetch("/api/survey"),j=await r.json();
  if(!r.ok||!j.ok)throw new Error(j.error||"机构调研数据暂不可用");
  $("surveyStatus").textContent=j.month+" · "+j.records+"条调研记录";
  box.innerHTML=(j.items||[]).length?j.items.map((s,i)=>'<article class="stock"><div class="stock-top"><div><span class="stock-name">'+(i+1)+'. '+esc(s.name)+'</span><span class="code">'+esc(s.code)+'</span></div><div class="price">'+fmt(s.orgCount)+'家</div></div><div class="reason">本月调研 '+s.surveyCount+' 次 · 最近调研 '+esc(s.lastDate||"—")+'</div></article>').join(""):'<div class="empty">本月暂无可核实的机构调研记录。</div>';
 }catch(e){$("surveyStatus").textContent="暂不可用";box.innerHTML='<div class="error">'+esc(e.message)+'。请稍后重试。</div>'}
}
async function loadNews(){
 const box=$("newsList");if(!box)return;
 try{
  const r=await fetch("/api/news?t="+Date.now(),{cache:"no-store"}),j=await r.json();if(!r.ok||!j.ok)throw new Error(j.error||"每日要闻暂不可用");
  $("newsStatus").textContent=(j.availableSources||0)+"/"+(j.totalSources||7)+"个来源可读取 · "+new Date(j.updatedAt).toLocaleString("zh-CN",{hour12:false});
  $("newsSources").innerHTML=(j.sources||[]).map(s=>'<span class="tag">'+esc(s.source)+'：'+(s.ok?"已读取 "+s.count+"条":"暂不可用")+'</span>').join("");
  $("newsNote").textContent=j.note||"";
  box.innerHTML=(j.items||[]).length?j.items.map(x=>'<article class="stock"><div class="stock-name">'+esc(x.title)+'</div><div class="reason">'+esc(x.source)+' · '+(x.publishedAt?esc(new Date(x.publishedAt).toLocaleString("zh-CN",{hour12:false})):"发布时间未显示")+'</div><div class="stock-actions"><a class="small" href="'+esc(x.url)+'" target="_blank" rel="noopener">查看原文</a></div></article>').join(""):'<div class="empty">暂未取得可核验的财经要闻。请查看各来源状态，不用旧闻填充。</div>';
 }catch(e){$("newsStatus").textContent="暂不可用";box.innerHTML='<div class="error">'+esc(e.message)+'</div>'}
}
async function loadPolicy(){
 const box=$("policyList");if(!box)return;box.innerHTML='<div class="empty">正在读取国务院政策原文…</div>';
 try{
  const r=await fetch("/api/policy"),j=await r.json();if(!r.ok||!j.ok)throw new Error(j.error||"政策来源暂不可用");
  $("policyStatus").textContent="原文分析："+(j.items||[]).length+"条";
  box.innerHTML=(j.items||[]).length?j.items.map(p=>{
   const themes=(p.themes||[]).map(t=>'<span class="tag">'+esc(t.theme)+'：'+esc((t.keywords||[]).join("、"))+'</span>').join("");
   const tools=(p.tools||[]).map(t=>'<span class="tag">'+esc(t)+'</span>').join("");
   const safeUrl=/^https:\/\/[^/]*gov\.cn\//.test(String(p.url||""))?p.url:"#";
   return '<article class="stock"><div class="stock-name">'+esc(p.title)+'</div><div class="tags">'+(themes||'<span class="tag">正文未匹配重点行业</span>')+'</div><div class="reason">'+esc(p.date||"日期以原文为准")+' · '+esc(p.policyType||"政策线索")+' · '+esc(p.source||"国务院")+'</div>'+(tools?'<div class="tags">'+tools+'</div>':"")+'<div class="reason">'+esc(p.summary||"")+'</div><div class="stock-actions"><a class="small" href="'+esc(safeUrl)+'" target="_blank" rel="noopener">查看政策原文</a></div></article>';
  }).join(""):'<div class="empty">暂无可核实的政策正文，不用新闻标题凑数。</div>';
 }catch(e){$("policyStatus").textContent="政策原文暂不可用";box.innerHTML='<div class="error">'+esc(e.message)+'。不会用虚构政策填充结果。</div>'}
}
function renderCard(s,watch=false){const pct=Number(s.change||0),cls=pct>=0?"up":"down";return '<article class="stock"><div class="stock-top"><div><span class="stock-name">'+esc(s.name)+'</span><span class="code">'+esc(s.code)+'</span></div><div class="price">'+fmt(s.price)+' <span class="'+cls+'">'+(pct>=0?"+":"")+pct.toFixed(2)+'%</span></div></div><div class="tags"><span class="tag">'+esc(s.stage||"自选股")+'</span><span class="tag">评分 '+(s.score??"—")+'</span><span class="tag">横盘 '+(s.boxDays||"—")+'日</span><span class="tag">箱顶 '+fmt(s.boxHigh)+'</span><span class="tag">箱底 '+fmt(s.boxLow)+'</span><span class="tag">近5/20日均量 '+fmt(s.volumeRatio)+'</span><span class="tag">振幅收敛比 '+fmt(s.contraction)+'</span></div><div class="reason">所属板块：'+esc(s.board||"—")+' · 箱体宽度：'+(s.boxWidth??"—")+'%<br>'+esc(s.reason||"加入自选，等待进一步观察。")+'</div><div class="stock-actions"><button class="small" onclick="toggleWatch(\''+esc(s.code)+'\')">'+(watch?"移出自选":"加入自选")+'</button></div></article>'}
function renderWatch(){const w=getWatch();$("watchlist").innerHTML=w.length?w.map(s=>renderCard(s,true)).join(""):'<div class="empty">暂时没有自选股。</div>'}
window.toggleWatch=code=>{let w=getWatch();if(w.some(x=>x.code===code))w=w.filter(x=>x.code!==code);else{const s=latest.find(x=>x.code===code);if(s)w.unshift(s)}setWatch(w)};

const money=n=>{const v=Number(n);if(!Number.isFinite(v))return "暂无";const a=Math.abs(v)/1e8;return (v>0?"+":v<0?"−":"")+a.toFixed(2)+"亿"};
async function loadFlow(){
 try{
  const r=await fetch("/api/flow"),j=await r.json();if(!r.ok||!j.ok)throw new Error(j.error||"资金接口暂不可用");
  $("flowBoardStatus").textContent="数据源："+(j.source||"公开行情");
  $("flowBoards").innerHTML=(j.boards||[]).length?j.boards.map((x,i)=>'<article class="stock"><div class="stock-top"><div><span class="stock-name">'+(i+1)+'. '+esc(x.name)+'</span></div><div class="price '+(x.netToday>=0?"up":"down")+'">'+money(x.netToday)+'</div></div><div class="reason">板块当日主力净流入估算 · 涨跌幅 '+(Number(x.change)||0).toFixed(2)+'%</div></article>').join(""):'<div class="empty">接口未返回可用的板块资金字段。</div>';
  $("flowStockStatus").textContent="数据源："+(j.source||"公开行情");
  $("flowStocks").innerHTML=(j.stocks||[]).length?j.stocks.map((x,i)=>'<article class="stock"><div class="stock-top"><div><span class="stock-name">'+(i+1)+'. '+esc(x.name)+'</span><span class="code">'+esc(x.code)+'</span></div><div class="price '+(x.net5>=0?"up":"down")+'">'+money(x.net5)+'</div></div><div class="reason">五日主力净流入估算 · 今日涨跌 '+(Number(x.change)||0).toFixed(2)+'%</div></article>').join(""):'<div class="empty">数据源暂未提供可识别的五日主力净流入字段，不用当日数据冒充五日数据。</div>';
 }catch(e){$("flowBoardStatus").textContent="暂不可用";$("flowStockStatus").textContent="暂不可用";$("flowBoards").innerHTML='<div class="error">'+esc(e.message)+'</div>';$("flowStocks").innerHTML='<div class="empty">资金数据暂不可用。</div>'}
}
async function loadLhb(){
 try{
  const r=await fetch("/api/lhb"),j=await r.json();if(!r.ok||!j.ok)throw new Error(j.error||"龙虎榜数据暂不可用");
  $("lhbStatus").textContent=(j.date||"当日")+" · "+(j.items||[]).length+"只";
  $("lhbList").innerHTML=(j.items||[]).length?j.items.map((x,i)=>'<article class="stock"><div class="stock-top"><div><span class="stock-name">'+(i+1)+'. '+esc(x.name)+'</span><span class="code">'+esc(x.code)+'</span></div><div class="price '+(x.net>=0?"up":"down")+'">'+money(x.net)+'</div></div><div class="reason">涨跌幅 '+Number(x.change||0).toFixed(2)+'% · '+esc(x.reason||"上榜原因待核实")+'</div></article>').join(""):'<div class="empty">'+esc(j.note||"当日暂无已披露龙虎榜记录。")+'</div>';
 }catch(e){$("lhbStatus").textContent="暂不可用";$("lhbList").innerHTML='<div class="error">'+esc(e.message)+'。如盘中尚未更新，收盘后再试。</div>'}
}

async function scan(){$("scanBtn").disabled=true;$("scanHint").textContent="正在扫描板块和成分股…";$("results").innerHTML='<div class="empty">正在获取板块行情和成分股日线，可能需要一些时间。</div>';try{const r=await fetch("/api/scan",{signal:AbortSignal.timeout(75000)}),j=await r.json();if(!r.ok||!j.ok)throw new Error(j.error||"行情接口暂不可用");latest=j.items||[];$("count").textContent=fmt(j.scanned);$("qualified").textContent=fmt(j.qualified);$("date").textContent=j.date||"—";$("marketStatus").textContent="板块扫描完成 · "+(j.date||"日期未知");$("scanHint").textContent=(j.note||"板块联动 + 箱体突破筛选");$("boards").innerHTML=(j.boards||[]).map(b=>'<span class="tag">'+esc(b.name)+' '+(b.change>=0?"+":"")+Number(b.change).toFixed(2)+'% · '+b.count+'只候选</span>').join("")||"暂无板块";const stages=["即将突破观察","刚刚放量突破","突破回踩确认"];$("results").innerHTML=latest.length?stages.map(stage=>{const list=latest.filter(x=>x.stage===stage);return list.length?'<div class="stage"><h3>'+stage+'（'+list.length+'）</h3>'+list.map(s=>renderCard(s)).join("")+'</div>':""}).join(""):'<div class="empty">本次没有符合严格条件的股票，不凑数。</div>'}catch(e){$("results").innerHTML='<div class="error">获取失败：'+esc(e.message)+'<br>公开行情接口可能限流或调整，请稍后重试。</div>';$("marketStatus").textContent="行情获取失败";$("scanHint").textContent="未完成"}finally{$("scanBtn").disabled=false}}
$("scanBtn").addEventListener("click",scan);$("refreshBtn").addEventListener("click",scan);renderWatch();loadNews();loadPolicy();loadSurvey();loadFlow();loadLhb();
