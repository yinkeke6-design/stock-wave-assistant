const POLICY_URL="https://sousuo.www.gov.cn/search-gov/data";
const HEADERS={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
 "Accept":"application/json,text/plain,*/*",
 "Referer":"https://sousuo.www.gov.cn/zcwjk/policyDocumentLibrary"
};
const CATEGORIES={gongwen:"国务院文件",bumenfile:"部门文件",otherfile:"其他文件",gongbao:"国务院公报"};
const TAG_RULES=[
 ["人工智能",["人工智能","大模型","生成式人工智能","生成式AI","智能算力","算力","数据中心"]],
 ["半导体",["半导体","集成电路","芯片","晶圆","封装测试"]],
 ["机器人",["机器人","具身智能","工业机器人"]],
 ["新能源",["新能源","储能","光伏","风电","氢能","动力电池"]],
 ["低空经济",["低空经济","低空飞行","无人机","eVTOL"]],
 ["商业航天",["商业航天","卫星互联网","卫星","火箭"]],
 ["汽车",["新能源汽车","智能网联汽车","自动驾驶","汽车产业"]],
 ["医药医疗",["创新药","生物医药","医疗器械","医药","医疗"]],
 ["消费",["促消费","消费品","零售","家电","文旅","服务业"]],
 ["金融资本市场",["资本市场","证券","金融监管","保险","银行","上市公司"]],
 ["电力基建",["电力","电网","核电","水利","交通基础设施","基础设施"]],
 ["房地产",["房地产","住房","保障性住房","城中村改造"]]
];
const CORE_ISSUERS=["国务院","国务院办公厅","国家发展改革委","国家发展和改革委员会","工业和信息化部","财政部","中国人民银行","中国证监会","国家金融监督管理总局","商务部","国家能源局","国家数据局"];
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"content-type":"application/json;charset=utf-8","cache-control":"no-store"}});
function clean(value){return String(value||"").replace(/<\/?em>/gi,"").replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/gi," ").replace(/&amp;/gi,"&").replace(/&lt;/gi,"<").replace(/&gt;/gi,">").replace(/&quot;/gi,'"').replace(/\s+/g," ").trim()}
function normalizeDate(value){
 const text=String(value||"").replace(/\./g,"-").slice(0,10);
 return /^20\d{2}-\d{2}-\d{2}$/.test(text)?text:"";
}
function getTags(text){
 const value=String(text||"").toLowerCase();
 return TAG_RULES.filter(([,words])=>words.some(word=>value.includes(word.toLowerCase()))).map(([tag])=>tag);
}
function absoluteUrl(value){
 try{return new URL(value,"https://www.gov.cn").toString()}catch{return ""}
}
async function fetchPolicyLibrary(){
 const params=new URLSearchParams({t:"zhengcelibrary",type:"gwyzcwjk",q:"",searchfield:"title",sort:"pubtime",sortType:"1",p:"1",n:"50"});
 const response=await fetch(POLICY_URL+"?"+params.toString(),{headers:HEADERS,signal:AbortSignal.timeout(15000),cf:{cacheTtl:300}});
 if(!response.ok)throw new Error("国务院政策文件库 HTTP "+response.status);
 const payload=await response.json();
 if(Number(payload?.code)!==200||!payload?.searchVO?.catMap)throw new Error("国务院政策文件库响应结构异常："+(payload?.msg||"无分类结果"));
 const raw=[];
 for(const [category,categoryName] of Object.entries(CATEGORIES)){
  const rows=payload.searchVO.catMap[category]?.listVO||[];
  for(const item of rows){
   const title=clean(item.title),url=absoluteUrl(item.url),date=normalizeDate(item.pubtimeStr);
   if(!title||!url)continue;
   const puborg=clean(item.puborg||"");
   const summary=clean(item.summary||"");
   const tags=getTags(title+" "+summary);
   const coreIssuer=CORE_ISSUERS.some(name=>puborg.includes(name));
   const time=date?Date.parse(date+"T00:00:00+08:00"):0;
   const recent=time>0&&time>=Date.now()-60*86400000;
   if(!recent&&!tags.length&&!coreIssuer)continue;
   raw.push({
    title,url,date,source:puborg||"国务院政策文件库",
    docNo:clean(item.pcode||""),category:categoryName,
    summary:summary.slice(0,180),tags,
    relevanceScore:tags.length*3+(coreIssuer?2:0)+(recent?1:0),
    sourceId:"gov_policy_library"
   });
  }
 }
 const unique=[...new Map(raw.map(item=>[item.url,item])).values()];
 unique.sort((a,b)=>b.relevanceScore-a.relevanceScore||b.date.localeCompare(a.date));
 return {items:unique.slice(0,30),rawCount:Object.values(payload.searchVO.catMap).reduce((sum,category)=>sum+(category?.listVO?.length||0),0),totalCount:payload.searchVO.totalCount||0};
}
export async function onRequestGet(){
 try{
  const result=await fetchPolicyLibrary();
  return json({
   ok:true,source:"国务院政策文件库",
   items:result.items,totalItems:result.items.length,
   rawCount:result.rawCount,totalCount:result.totalCount,
   sources:[{source:"国务院政策文件库",ok:true,count:result.items.length,error:""}],
   note:"政策原文来自国务院政策文件库，覆盖国务院文件、部门文件、其他文件和国务院公报；按近60天、核心发文机关及产业关键词筛选并标注潜在受益方向。标签仅作研究线索，不等于政策直接利好某只股票。"
  });
 }catch(error){
  return json({ok:false,source:"国务院政策文件库",items:[],totalItems:0,sources:[{source:"国务院政策文件库",ok:false,count:0,error:error?.message||"请求失败"}],error:error?.message||"政策原文读取失败"},502);
 }
}
