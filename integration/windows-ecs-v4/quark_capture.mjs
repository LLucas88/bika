import {keepAvailableTables} from './partial_category.mjs';
// Uses only requests emitted by the approved logged-in report. No token persistence.
import {assembleTable,tableHeaders} from './quark_table.mjs';
import {verifyPrecisionQuery} from './precision_marketing.mjs';
import {queryUntilComplete} from './quark_query.mjs';
import fs from 'node:fs/promises';
import {verifyEmptyQuery,approvedEmptyContract} from './verified_empty.mjs';
import {verifySourceTabQuery} from './source_tab_capture.mjs';
import {verifySourceCategoryQuery} from './source_category.mjs';
const verifyExpected=(params,body,expected,startedAt)=>expected.kind==='source_tab'
 ?verifySourceTabQuery(params,body,expected,startedAt):expected.kind==='source_category'
 ?verifySourceCategoryQuery(params,body,expected,startedAt):verifyPrecisionQuery(params,body,expected,startedAt);
export function attachQuarkCapture(page,options={}){
 const latest=new Map(),pending=new Set();let paginationTemplate=null;
 const requestTimes=new WeakMap();
 // Compare freshness in one clock domain. Chromium timing and Node wall time
 // can differ in this deployment; receiving a response is not proof of freshness.
 page.on('request',req=>requestTimes.set(req,Date.now()));
 page.on('response',res=>{
  const req=res.request(),u=new URL(req.url());
  if(u.hostname!=='quark.alibaba.com'||u.pathname!=='/fbi/.json'||!u.searchParams.has('event_submit_doGetWidgetData')||req.method()!=='POST')return;
  const task=(async()=>{
   try{
    const body=await res.json();
    if(!body.success||!body.data?.value?.page||!Array.isArray(body.data.value.values))return;
    const params=JSON.parse(new URLSearchParams(req.postData()).get('params'));
    const entries=params.configs.filter(c=>c.config&&Number.isInteger(c.config.offset)&&Number.isInteger(c.config.limit));
    if(entries.length===1)paginationTemplate=structuredClone(entries[0]);
    const key=u.searchParams.get('_widgetId'),previous=latest.get(key);
    const observedAt=requestTimes.get(req);
    if(!previous||previous.req.timing().startTime<=req.timing().startTime)latest.set(key,{req,params,body,observedAt});
   }catch{}
  })();pending.add(task);task.finally(()=>pending.delete(task));
 });
 async function fetchObserved(record,params,onQueryStart){
  const {req}=record;const headers=await req.allHeaders();
  for(const k of Object.keys(headers))if(k.startsWith(':')||k.startsWith('sec-')||['cookie','host','origin','referer','content-length','user-agent','connection','accept-encoding'].includes(k))delete headers[k];
  let started=false;
  return queryUntilComplete((timeout,pollKey)=>{
   const query=structuredClone(params);delete query.pollKey;
   if(pollKey!==undefined)query.pollKey=pollKey;
   const form=new URLSearchParams(req.postData());form.set('params',JSON.stringify(query));
   if(!started){started=true;onQueryStart?.(Date.now());}
   return req.frame().evaluate(async a=>{
   const r=await fetch(a.url,{method:'POST',headers:a.headers,body:a.body,credentials:'include',redirect:'error',signal:AbortSignal.timeout(a.timeout)});
   if(!r.ok)throw new Error('query_http_failed');return r.json();
  },{url:req.url(),headers,body:form.toString(),timeout});});
 }
 return {async reset(){await Promise.allSettled([...pending]);latest.clear();paginationTemplate=null;},async captureEmpty(expected){
  await Promise.allSettled([...pending]);
  const contract=keepAvailableTables(JSON.parse(await fs.readFile(new URL('./quark-all-contract.json',import.meta.url),'utf8')).tables.filter(t=>t.section===expected.section&&t.tab===expected.tab),expected.brand);
  const datasets=[],seen=new Set();
  for(const card of expected.cards){
   const record=latest.get(card.id);if(!record)continue;
   const notBefore=Date.now(),body=await fetchObserved(record,record.params);
   let proof;
   try{proof=verifyEmptyQuery(record.params,body,{...expected,notBefore},notBefore);}
   catch(error){
    if(error.message==='empty_query_date_unverified'&&options.onEmptyDiagnostic){
     const selected=expected.dateSelection?.selectedDate;
     await options.onEmptyDiagnostic({status:expected.dateSelection?.status,
      expected_is_string:typeof selected==='string',
      expected_is_compact_date:typeof selected==='string'&&/^20\d{4}(\d{2})?$/.test(selected),
      conditions:record.params.configs.filter(c=>c.type==='condition').map(c=>{
       const v=c.config?.value;
       return {type:v===null?'null':Array.isArray(v)?'array':typeof v,
        exact_scalar:v===selected,numeric_match:typeof v==='number'&&String(v)===selected,
        single_array_match:Array.isArray(v)&&v.length===1&&String(v[0])===selected,
        has_start:!!v?.start,has_end:!!v?.end};
      })});
    }
    throw error;
   }
   const fallback=Array.isArray(body.data?.value?.columns)&&body.data.value.columns.length===0?
     approvedEmptyContract(record.params,body,expected,card.id,contract):null;
   const raw=fallback?{columns:[],row_count:0}:assembleTable([body]),headers=fallback?.headers??tableHeaders(raw.columns);
   if(raw.row_count!==0)throw Error('empty_source_changed');
   const matches=contract.filter(t=>JSON.stringify(t.api_headers??t.headers)===JSON.stringify(headers));
   if(matches.length!==1||seen.has(matches[0].sheet_name))throw Error('empty_schema_unverified');
   const t=matches[0];seen.add(t.sheet_name);
   datasets.push({section:expected.section,tab:expected.tab,cardId:card.id,title:t.title,headers,
    rows:[],total:0,status:'complete',failureReason:'',filters:expected.filters,latestDateSelection:expected.dateSelection,
    sourceColumns:raw.columns,rowMetadata:[],sourceTotal:0,precision:'source_unchanged',extractionMethod:'quark_api',
    source_empty:true,empty_query_proof:{...proof,...fallback?.proof},...(fallback?{schema_provenance:fallback.schema_provenance}:{})});
  }
  if(datasets.length!==contract.length)throw Error('empty_tables_incomplete');
  return datasets;
 },async capture(cardId,visible,expected=null){
  await Promise.allSettled([...pending]);
  const sourceTab=expected?.kind==='source_tab';
  const sourceCategory=expected?.kind==='source_category',scopedReplay=sourceTab||sourceCategory;
  if(sourceCategory&&cardId!==expected.cardId)throw Error('source_category_card_unverified');
  if(expected){
   const deadline=Date.now()+30000;
    while(Date.now()<deadline&&(!latest.has(cardId)||(!scopedReplay&&!(latest.get(cardId).observedAt>=expected.notBefore)))){
    await new Promise(r=>setTimeout(r,200));await Promise.allSettled([...pending]);
   }
  }
  const record=latest.get(cardId);if(!record)throw new Error('unobserved_widget');
  if(scopedReplay){
   // Validate this observed request's original brand/visibility/time as a template.
   // Its old response is never relabeled as a fresh result. Only source tabs may
   // replay it; precision marketing still requires its native date-change query.
   verifyExpected(record.params,record.body,{...expected,notBefore:record.observedAt},record.observedAt);
   if(!Number.isFinite(expected.notBefore)||expected.notBefore<0||expected.notBefore>8.64e15)throw Error('source_tab_query_boundary_invalid');
  }else if(expected)verifyExpected(record.params,record.body,expected,record.observedAt);
  const params=structuredClone(record.params);
  let pageConfig=params.configs.find(c=>c.config&&Number.isInteger(c.config.offset)&&Number.isInteger(c.config.limit));
  if(!pageConfig&&paginationTemplate){
   const ids=[...new Set(params.configs.map(c=>c.datasetGuid).filter(x=>x!=null))];
   if(ids.length!==1)throw new Error('ambiguous_dataset');
   pageConfig=structuredClone(paginationTemplate);pageConfig.datasetGuid=ids[0];params.configs.push(pageConfig);
  }
  // Original collector already requests up to 199 rows through the normal pagination control.
  if(pageConfig){pageConfig.config.offset=0;pageConfig.config.limit=199;}
  let first,queryStartedAt=record.observedAt;
  const nativePage=record.body.data?.value?.page;
  // An observed complete native response needs no replay. Assembly below still
  // validates every column permission, row width, and pagination count.
  const nativeComplete=!sourceCategory&&(!sourceTab||record.observedAt>=expected.notBefore)&&
   record.body.success===true&&record.body.data?.hasVisibility===true&&!record.body.data?.pollKey&&
   nativePage?.offset===0&&nativePage.count<=nativePage.limit&&(expected||visible.total===nativePage.count);
  try{
   first=nativeComplete?record.body:await fetchObserved(record,params,scopedReplay?startedAt=>{
    if(!Number.isFinite(startedAt)||startedAt<expected.notBefore||startedAt>8.64e15)throw Error('source_tab_query_start_invalid');
    queryStartedAt=startedAt;
   }:undefined);
   if(scopedReplay)verifyExpected(params,first,expected,queryStartedAt);
  }catch(error){
   if(expected)console.log('PRECISION_REPLAY_FAILED_'+(error.name==='SyntaxError'?'JSON':error.name==='TimeoutError'?'TIMEOUT':'REQUEST'));
   throw error;
  }
  const pages=[first],p=first.data?.value?.page;
  if(options.onStructure)await options.onStructure(cardId,{page:p,value_count:first.data?.value?.values?.length,columns:first.data?.value?.columns,row_dimensions:first.data?.value?.rows,sample_values:first.data?.value?.values?.slice(0,1),response_success:first.success,
   has_poll_key:!!first.data?.pollKey,has_visibility:first.data?.hasVisibility,data_keys:Object.keys(first.data??{}),
   error_code:/^[A-Za-z0-9_.-]{1,64}$/.test(String(first.errorCode??first.code??''))?String(first.errorCode??first.code):null,
   error_hint:!first.success?String(first.message??first.errorMessage??first.msg??'').replace(/[^\u4e00-\u9fff，。！？：；\s]/g,'').slice(0,160):null});
  if(!p||p.offset!==0||!Number.isSafeInteger(p.limit)||p.limit<1||!Number.isSafeInteger(p.count)||p.count<0||p.count>100000)throw new Error('invalid_first_page');
  if(p.count>p.limit){
   if(!pageConfig){
    if(!paginationTemplate)throw new Error('pagination_template_unobserved');
    const ids=[...new Set(params.configs.map(c=>c.datasetGuid).filter(x=>x!=null))];
    if(ids.length!==1)throw new Error('ambiguous_dataset');
    const c=structuredClone(paginationTemplate);c.datasetGuid=ids[0];c.config.limit=p.limit;c.config.offset=0;params.configs.push(c);
   }
   const c=params.configs.find(c=>c.config&&Number.isInteger(c.config.offset)&&Number.isInteger(c.config.limit));
   for(let offset=p.limit;offset<p.count;offset+=p.limit){
    c.config.offset=offset;
    await new Promise(r=>setTimeout(r,200));
    const nextPage=await fetchObserved(record,params);
    if(options.onStructure&&(!nextPage.success||nextPage.data?.pollKey||!nextPage.data?.value?.page))await options.onStructure(cardId+'_page_'+offset,{response_success:nextPage.success,has_poll_key:!!nextPage.data?.pollKey,has_visibility:nextPage.data?.hasVisibility,data_keys:Object.keys(nextPage.data??{})});
    pages.push(nextPage);
   }
  }
  const table=assembleTable(pages);
  if(visible.total!=null&&table.source_total!==visible.total)throw new Error('visible_total_changed');
  const proof=expected?verifyExpected(params,first,expected,queryStartedAt):null;
  if(scopedReplay)Object.assign(proof,{query_execution:nativeComplete?'fresh_native':'replayed_observed_request',
   observed_request_started_at:new Date(record.observedAt).toISOString()});
  return {...table,headers:tableHeaders(table.columns),...(proof?{query_proof:proof}:{})};
 },async learnPagination(frame){
  await Promise.allSettled([...pending]);
  if(paginationTemplate)return;
  // Observe a real normal page change before constructing any subsequent page requests.
  const button=frame.locator('.ant-pagination-item-2:visible');
  if(await button.count()!==1)throw new Error('pagination_example_unavailable');
  await button.click();
  for(let i=0;i<60&&!paginationTemplate;i++)await new Promise(r=>setTimeout(r,500));
  if(!paginationTemplate)throw new Error('pagination_template_unobserved');
  // capture() explicitly requests offset zero; no ambiguous global page-one click.
 }};
}
