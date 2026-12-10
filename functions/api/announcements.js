const HEADERS={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Accept":"application/json,text/html,*/*"
};
const GOOD=/(中标|中标候选|中选|入围|订单|采购合同|销售合同|重大合同|签订.{0,24}(采购|销售|供货|工程|施工|服务|建设)合同|获批|批准|取得.{0,12}(许可|批文)|通过.{0,12}(认证|验收)|投产|量产|签署.{0,24}合作|签订.{0,24}合作|增资扩产|股份回购|回购股份|回购公司股份|增持|现金分红|业绩预增|扭亏为盈|净利润增长|新产品|新技术|专利授权|技术突破)/;
const BAD=/(风险提示|减持|终止|解除|诉讼|仲裁|处罚|立案|监管函|问询函|退市|亏损|业绩预减|预亏|下修|商誉减值|合同解除|取消合作|不确定性|债务违约|逾期债务|债务逾期|资金占用|违规担保|冻结|司法拍卖|强制执行|被执行人|失信|破产|清算|审计否定意见|无法表示意见|内部控制重大缺陷|财务造假|重大差错|重大风险|重大安全事故|停产整顿|许可证被吊销|否认|不存在|无您所述|未涉及|未签订|暂无相关|不属实|澄清公告)/;
const AMBIGUOUS=/(重大资产重组|资产重组|并购|收购|停牌|复牌|重大事项|股权转让|定向增发|非公开发行|战略合作|框架协议|拟投资|投资项目)/;
const EVENT_RULES=[
 ["监管诉讼",/(立案|处罚|监管函|问询函|诉讼|仲裁|退市|违规|财务造假|审计否定意见|无法表示意见)/],
 ["债务流动性",/(债务|逾期|违约|冻结|质押|破产|清算|资金占用|违规担保|强制执行)/],
 ["定期报告",/(年度报告|年报|半年度报告|半年报|季度报告|季报|业绩预告|业绩快报)/],
 ["业绩财务",/(业绩预增|业绩预减|预亏|亏损|扭亏|净利润|营业收入|商誉减值|减值准备)/],
 ["并购股权",/(重组|并购|收购|股权转让|定向增发|非公开发行|控制权)/],
 ["订单经营",/(中标|订单|合同|采购|销售|供货|投产|停产|复产|量产)/],
 ["股东资本运作",/(增持|减持|回购|分红|解禁)/],
 ["停复牌事项",/(停牌|复牌|重大事项)/]
];
function eventCategory(value){
 const text=strip(value);
 for(const [name,pattern] of EVENT_RULES)if(pattern.test(text))return name;
 return "其他待核实";
}
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
function strip(value){
 return String(value||"").replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/gi," ").replace(/&amp;/gi,"&").replace(/&lt;/gi,"<").replace(/&gt;/gi,">").replace(/&quot;/gi,'"').replace(/&#39;|&apos;/gi,"'").replace(/\s+/g," ").trim();
}
function chinaDateTime(value){
 const m=String(value||"").match(/(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})日?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?/);
 if(m)return new Date(Date.UTC(+m[1],+m[2]-1,+m[3],+m[4]-8,+m[5],+(m[6]||0))).toISOString();
 const d=String(value||"").match(/(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})/);
 return d?new Date(Date.UTC(+d[1],+d[2]-1,+d[3])).toISOString():"";
}
function withinSevenDays(value){
 const time=Date.parse(value||"");
 return Number.isFinite(time)&&time<=Date.now()+86400000&&time>=Date.now()-8*86400000;
}
function sentiment(value){
 const text=strip(value),good=GOOD.test(text),bad=BAD.test(text);
 if(good&&bad)return "mixed";
 if(bad)return "negative";
 if(AMBIGUOUS.test(text))return "unclear";
 if(good)return "positive";
 return "unclear";
}
function relevant(value){
 const text=strip(value);
 return text.length>=6&&(GOOD.test(text)||BAD.test(text)||AMBIGUOUS.test(text)||EVENT_RULES.some(([,pattern])=>pattern.test(text)));
}
async function getJson(url,options={}){
 const response=await fetch(url,{headers:{...HEADERS,...(options.headers||{})},signal:AbortSignal.timeout(15000),cf:{cacheTtl:30},...options});
 if(!response.ok)throw new Error("HTTP "+response.status);
 return response.json();
}
async function fetchEastmoneyAnnouncements(codes){
 const url=new URL("https://np-anotice-stock.eastmoney.com/api/security/ann");
 const params={sr:"-1",page_size:"100",page_index:"1",ann_type:"A",client_source:"web",stock_list:codes.join(","),f_node:"0",s_node:"0"};
 for(const [key,value] of Object.entries(params))url.searchParams.set(key,value);
 const payload=await getJson(url.toString(),{headers:{"Referer":"https://data.eastmoney.com/notices/hsa/5.html"}});
 const list=payload?.data?.list;
 if(!Array.isArray(list))throw new Error("东方财富公告返回结构异常");
 const items=[];
 for(const item of list){
  const title=strip(item.title||item.title_ch||"");
  if(!relevant(title))continue;
  const date=chinaDateTime(item.notice_date||item.display_time||"");
  if(!withinSevenDays(date))continue;
  const matches=(Array.isArray(item.codes)?item.codes:[]).filter(entry=>codes.includes(String(entry.stock_code||"")));
  for(const entry of matches){
   const code=String(entry.stock_code||"");
   if(!code||!item.art_code)continue;
   items.push({
    type:"announcement",code,name:strip(entry.short_name||""),
    title,sentiment:sentiment(title),eventCategory:eventCategory(title),summary:strip(item.columns?.[0]?.column_name||"上市公司公告"),
    publishedAt:date,source:"东方财富公告",sourceId:"eastmoney_announcement",
    url:"https://data.eastmoney.com/notices/detail/"+code+"/"+item.art_code+".html"
   });
  }
 }
 return {rawCount:list.length,items};
}
function parseSseFeed(body,codeSet){
 const chunks=String(body||"").split(/<div class="m_feed_item[^"]*" id="item-/).slice(1);
 const items=[];
 for(const chunk of chunks){
  const id=chunk.match(/^(\d+)/)?.[1]||"";
  const askPart=chunk.split('class="m_feed_detail m_qa"')[0]||"";
  const answerPart=chunk.split('class="m_feed_detail m_qa"')[1]||"";
  const question=askPart.match(/<div class="m_feed_txt"[^>]*>\s*<a[^>]*>(.*?)\((\d{6})\)<\/a>(.*?)<\/div>/s);
  const answer=answerPart.match(/<div class="m_feed_txt"[^>]*>(.*?)<\/div>/s);
  const answerTime=answerPart.match(/<div class="m_feed_from"[^>]*>\s*<span>([^<]+)<\/span>/);
  if(!question||!answer||!answerTime)continue;
  const code=question[2],answerText=strip(answer[1]),date=chinaDateTime(answerTime[1]);
  if(!codeSet.has(code)||!relevant(answerText)||!withinSevenDays(date))continue;
  items.push({
   type:"interaction",code,name:strip(question[1]),
   title:answerText,sentiment:sentiment(answerText),eventCategory:eventCategory(answerText+" "+question[3]),summary:"投资者提问："+strip(question[3]),
   question:strip(question[3]),answer:answerText,publishedAt:date,
   source:"上证e互动",sourceId:"sse_e_interaction",
   url:"https://sns.sseinfo.com/"
  });
 }
 return items;
}
async function fetchSseInteraction(codeSet){
 const url="https://sns.sseinfo.com/ajax/feeds.do?type=11&pageSize=50&lastid=-1&show=1&page=1";
 const response=await fetch(url,{headers:{...HEADERS,"Referer":"https://sns.sseinfo.com/"},signal:AbortSignal.timeout(15000),cf:{cacheTtl:60}});
 if(!response.ok)throw new Error("HTTP "+response.status);
 const body=await response.text();
 return parseSseFeed(body,codeSet);
}
async function fetchCninfoQuestions(code){
 const headers={...HEADERS,"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8","Referer":"https://irm.cninfo.com.cn/"};
 const lookup=await getJson("https://irm.cninfo.com.cn/newircs/index/queryKeyboardInfo",{
  method:"POST",headers,body:new URLSearchParams({keyWord:code}).toString()
 });
 const orgId=lookup?.data?.[0]?.secid;
 if(!orgId)return [];
 const params=new URLSearchParams({_t:"1",stockcode:code,orgId:String(orgId),pageSize:"5",pageNum:"1",keyWord:"",startDay:"",endDay:""});
 const payload=await getJson("https://irm.cninfo.com.cn/newircs/company/question?"+params.toString(),{
  method:"POST",headers
 });
 const rows=Array.isArray(payload?.rows)?payload.rows:[];
 return rows.map(item=>{
  const answer=strip(item.attachedContent||"");
  const question=strip(item.mainContent||"");
  const raw=Number(item.pubDate);
  const publishedAt=Number.isFinite(raw)&&raw>0?new Date(raw).toISOString():"";
  const questionId=String(item.questionId||item.id||"");
  return {
   type:"interaction",code:String(item.stockCode||code),name:strip(item.companyShortName||""),
   title:answer,sentiment:sentiment(answer+" "+question),eventCategory:eventCategory(answer+" "+question),summary:"投资者提问："+question,question,answer,
   publishedAt,source:"巨潮互动易",sourceId:"cninfo_irm",
   url:questionId?"https://irm.cninfo.com.cn/ircs/question/questionDetail?questionId="+encodeURIComponent(questionId):"https://irm.cninfo.com.cn/"
  };
 }).filter(item=>item.answer&&relevant(item.answer+" "+item.question)&&withinSevenDays(item.publishedAt)).map(item=>({...item,sentiment:sentiment(item.answer+" "+item.question)}));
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
 const codes=[...new Set((url.searchParams.get("codes")||"").split(",").map(code=>code.trim()).filter(code=>/^\d{6}$/.test(code)))].slice(0,50);
 if(!codes.length)return json({ok:false,error:"缺少当日涨停股票代码 codes",items:[],sources:[]},400);
 const codeSet=new Set(codes),items=[],sources=[];
 try{
  const result=await fetchEastmoneyAnnouncements(codes);
  items.push(...result.items);
  sources.push({source:"东方财富公告",ok:true,count:result.items.length,rawCount:result.rawCount,error:""});
 }catch(error){sources.push({source:"东方财富公告",ok:false,count:0,error:error?.message||"请求失败"});}
 const shCodes=codes.filter(code=>/^(60|68|90)/.test(code));
 if(shCodes.length){
  try{
   const rows=await fetchSseInteraction(new Set(shCodes));
   items.push(...rows);
   sources.push({source:"上证e互动",ok:true,count:rows.length,error:""});
  }catch(error){sources.push({source:"上证e互动",ok:false,count:0,error:error?.message||"请求失败"});}
 }else sources.push({source:"上证e互动",ok:true,count:0,error:"当日涨跌停样本没有沪市代码"});
 const szCodes=codes.filter(code=>/^(00|30)/.test(code)).slice(0,3);
 if(szCodes.length){
  const results=await mapLimit(szCodes,2,async code=>{
   try{return {code,ok:true,items:await fetchCninfoQuestions(code),error:""}}
   catch(error){return {code,ok:false,items:[],error:error?.message||"请求失败"}}
  });
  for(const result of results)items.push(...result.items);
  const good=results.filter(result=>result.ok).length;
  sources.push({source:"巨潮互动易",ok:good>0,count:results.reduce((sum,result)=>sum+result.items.length,0),queried:szCodes.length,error:good===results.length?"":results.filter(result=>!result.ok).map(result=>result.code+":"+result.error).join("；")});
 }else sources.push({source:"巨潮互动易",ok:true,count:0,error:"当日涨跌停样本没有深市代码"});
 const unique=[...new Map(items.map(item=>[(item.sourceId||"")+"|"+item.code+"|"+item.title,item])).values()];
 unique.sort((a,b)=>Date.parse(b.publishedAt||"")-Date.parse(a.publishedAt||""));
 const successful=sources.filter(source=>source.ok).length;
 return json({
  ok:successful>0,
  date:new Date(Date.now()+8*3600000).toISOString().slice(0,10),
  requestedCodes:codes.length,
  items:unique.slice(0,30),
  totalItems:unique.length,
  sources,
  note:"检索传入的涨停/跌停股票代码；公告与互动回复按近7天正向、负向关键词分类为positive/negative/mixed。关键词只作线索，不构成因果判断；输出正向/负向/混合/不明情绪及业绩、监管、债务、并购、经营、股东、停复牌等事件类别；并购重组、停复牌、框架合作等方向不明事件标记为unclear，不直接算利好；未检索到不代表公司没有公告，需以交易所原文为准。"
 });
}
