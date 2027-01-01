const SOURCE="Eastmoney financial data center";
const TABLES={
 main:"RPT_F10_FINANCE_MAINFINADATA",
 income:"RPT_F10_FINANCE_GINCOME",
 balance:"RPT_F10_FINANCE_GBALANCE",
 cashflow:"RPT_F10_FINANCE_GCASHFLOW"
};
const json=(data,status=200)=>Response.json(data,{status,headers:{"cache-control":"no-store"}});

function parseDay(value){
 const match=String(value??"").match(/^(\d{4})[-/](\d{2})[-/](\d{2})/);
 if(!match)return null;
 const day=`${match[1]}-${match[2]}-${match[3]}`;
 const parsed=new Date(`${day}T00:00:00Z`);
 return Number.isNaN(parsed.getTime())||parsed.toISOString().slice(0,10)!==day?null:day;
}

export function selectLatestPitRow(rows,asOf){
 const counts={futureNotice:0,sameDayNotice:0,futureReport:0,missingNotice:0,missingReport:0,restatedAfterAsOf:0};
 const valid=[];
 for(const row of Array.isArray(rows)?rows:[]){
  const reportDate=parseDay(row.REPORT_DATE||row.STAT_DATE);
  const noticeDate=parseDay(row.NOTICE_DATE||row.PUB_DATE);
  if(!noticeDate){counts.missingNotice++;continue}
  if(!reportDate){counts.missingReport++;continue}
  if(noticeDate>asOf){counts.futureNotice++;continue}
  if(noticeDate===asOf){counts.sameDayNotice++;continue}
  if(reportDate>asOf){counts.futureReport++;continue}
  valid.push({row,reportDate,noticeDate});
 }
 valid.sort((a,b)=>b.reportDate.localeCompare(a.reportDate)||b.noticeDate.localeCompare(a.noticeDate));
 const selected=valid[0];
 if(!selected)return{status:"NOT_AVAILABLE",counts,rowsScanned:Array.isArray(rows)?rows.length:0};
 const updateDate=parseDay(selected.row.UPDATE_DATE);
 const restated=!!updateDate&&updateDate>asOf;
 if(restated)counts.restatedAfterAsOf++;
 return{
  status:restated?"PIT_UNVERIFIED":"AVAILABLE",
  reportDate:selected.reportDate,
  noticeDate:selected.noticeDate,
  updateDate,
  counts,
  rowsScanned:rows.length,
  row:restated?null:selected.row
 };
}

function number(value){
 if(value===null||value===undefined||value==="")return null;
 const parsed=Number(value);
 return Number.isFinite(parsed)?parsed:null;
}

async function fetchTable(reportName,secucode,asOf){
 const filter=`(SECUCODE="${secucode}")(REPORT_DATE<='${asOf}')`;
 const params=new URLSearchParams({
  reportName,columns:"ALL",filter,sortColumns:"REPORT_DATE",sortTypes:"-1",pageSize:"12"
 });
 const url=`https://datacenter-web.eastmoney.com/api/data/v1/get?${params}`;
 try{
  const response=await fetch(url,{
   headers:{"User-Agent":"Mozilla/5.0","Referer":"https://data.eastmoney.com/"},
   signal:AbortSignal.timeout(9000)
  });
  if(!response.ok)return{status:"FETCH_FAILED",httpStatus:response.status,sourceUrl:url};
  const payload=await response.json();
  const selection=selectLatestPitRow(payload?.result?.data,asOf);
  return{...selection,sourceUrl:url};
 }catch(error){
  return{status:"FETCH_FAILED",error:String(error?.message||"request failed").slice(0,180),sourceUrl:url};
 }
}

function buildMetrics(tables){
 const main=tables.main.row||{},income=tables.income.row||{},balance=tables.balance.row||{},cashflow=tables.cashflow.row||{};
 return{
  reportDate:tables.income.reportDate||tables.main.reportDate||null,
  noticeDate:tables.income.noticeDate||tables.main.noticeDate||null,
  revenue:tables.income.status==="AVAILABLE"?number(income.OPERATE_INCOME):null,
  parentNetProfit:tables.income.status==="AVAILABLE"?number(income.PARENT_NETPROFIT):null,
  deductedParentNetProfit:tables.income.status==="AVAILABLE"?number(income.DEDUCT_PARENT_NETPROFIT):null,
  revenueYoyPct:tables.main.status==="AVAILABLE"?number(main.TOTALOPERATEREVETZ):null,
  netProfitYoyPct:tables.main.status==="AVAILABLE"?number(main.PARENTNETPROFITTZ):null,
  debtToAssetPct:tables.main.status==="AVAILABLE"?number(main.ZCFZL):null,
  roePct:tables.main.status==="AVAILABLE"?number(main.ROEJQ):null,
  operatingCashFlow:tables.cashflow.status==="AVAILABLE"?number(cashflow.NETCASH_OPERATE):null,
  totalAssets:tables.balance.status==="AVAILABLE"?number(balance.TOTAL_ASSETS):null,
  totalLiabilities:tables.balance.status==="AVAILABLE"?number(balance.TOTAL_LIABILITIES):null
 };
}

export async function onRequestGet({request}){
 const url=new URL(request.url);
 if(!url.pathname.endsWith("/api/financial"))return json({ok:false,error:"Not found"},404);
 const code=url.searchParams.get("code")||"";
 const asOf=parseDay(url.searchParams.get("asOf")||"");
 if(!/^(0|3|6)\d{5}$/.test(code)||!asOf)return json({ok:false,error:"需要有效沪深股票代码和 asOf 日期"},400);
 const secucode=`${code}.${code.startsWith("6")?"SH":"SZ"}`;
 const entries=await Promise.all(Object.entries(TABLES).map(async([key,name])=>[key,await fetchTable(name,secucode,asOf)]));
 const tables=Object.fromEntries(entries);
 const states=Object.values(tables).map(table=>table.status);
 const verified=states.filter(status=>status==="AVAILABLE").length;
 const status=verified===4?"AVAILABLE":verified?"PARTIAL":
  states.includes("PIT_UNVERIFIED")?"PIT_UNVERIFIED":
  states.every(state=>state==="FETCH_FAILED")?"FETCH_FAILED":"NOT_AVAILABLE";
 return json({
  ok:true,code,asOf,status,source:SOURCE,
  tables:Object.fromEntries(Object.entries(tables).map(([key,value])=>[key,{
   status:value.status,reportDate:value.reportDate||null,noticeDate:value.noticeDate||null,
   updateDate:value.updateDate||null,counts:value.counts||null,error:value.error||null,
   httpStatus:value.httpStatus||null,sourceUrl:value.sourceUrl
  }])),
  metrics:buildMetrics(tables),
  limitations:[
   "点时过滤要求 REPORT_DATE <= asOf 且 NOTICE_DATE < asOf；日期精度披露落在分析日当天时因缺少时分而排除。",
   "UPDATE_DATE 晚于 asOf 的行隔离为 PIT_UNVERIFIED，不用于财务指标。",
   "Eastmoney 为第三方数据接口，不等同交易所原始披露文件。"
  ]
 });
}
