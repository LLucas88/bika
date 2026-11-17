import {sourceBrands} from './source_brands.mjs';
import {missingCards,unavailable} from './partial_category.mjs';
export const POLICY='approved-brands-table-failures-20261116';
export const LEGACY_POLICY='xia-table-failures-20261110';
export const queryErrors=new Set(['SOURCE_QUERY_PERMISSION_DENIED','SOURCE_REPORT_NOT_READY','SOURCE_TIMEOUT','CHUNK_TIMEOUT','CHUNK_TERMINATED','TARGET_CRASHED','BROWSER_CLOSED','SOURCE_QUERY_FAILED','SOURCE_EMPTY','EMPTY_TABLES_INCOMPLETE','EMPTY_SCHEMA_UNVERIFIED','EMPTY_CONTRACT_UNAPPROVED','SOURCE_SCHEMA_MISMATCH']);
export const dateErrors=new Set(['EMPTY_QUERY_DATE_UNVERIFIED','RECYCLED_DATE_CHANGED']);
export function failureReason(code){
 if(dateErrors.has(code))return 'SOURCE_DATE_UNCONFIRMED';
 if(queryErrors.has(code))return 'SOURCE_QUERY_FAILED';
 if(code==='CATEGORY_CONTEXT_UNAVAILABLE')return 'SOURCE_DEPENDENCY_UNAVAILABLE';
 throw Error('unapproved_partial_failure');
}
export function failedDataset(t,code,runId,startedAt,failedAt){
 return {section:t.section,tab:t.tab,title:t.title,headers:t.api_headers??t.headers,status:'unavailable',
 reason_code:failureReason(code),policy_id:POLICY,schema_provenance:'approved_report_contract',
 failure_evidence:{run_id:runId,started_at:startedAt,failed_at:failedAt,error_code:code}};
}
export function approvedFailed(d,t,brand,capturedAt){
 try{
 const e=d.failure_evidence;
 if(!sourceBrands.includes(brand)||!e||Object.keys(e).sort().join()!==['run_id','started_at','failed_at','error_code'].sort().join()||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(e.run_id))return false;
 const [a,b,c]=[e.started_at,e.failed_at,capturedAt].map(Date.parse);
 if(![a,b,c].every(Number.isFinite)||a>b||b>c||c-a>7200000)return false;
 if(e.error_code==='CATEGORY_CONTEXT_UNAVAILABLE'&&!missingCards.has(t.sheet_name))return false;
 const expected=failedDataset(t,e.error_code,e.run_id,e.started_at,e.failed_at);
 if(d.policy_id===LEGACY_POLICY&&brand==='演示品牌乙')expected.policy_id=LEGACY_POLICY;
 return Object.keys(d).length===9&&Object.entries(expected).every(([k,v])=>JSON.stringify(d[k])===JSON.stringify(v));
 }catch{return false;}
}
export function failureFromProgress(status,progress){
 if(['LOGIN_REQUIRED','APPROVED_BRAND_NOT_AVAILABLE','LOGIN_OR_REPORT_NOT_READY'].includes(status))throw Error('source_auth_or_scope_unverified');
 const errors=progress.filter(x=>x.event==='tab_retry_pending').map(x=>x.error_code);
 if(errors.some(x=>['EMPTY_QUERY_SCOPE_UNVERIFIED','RECYCLED_SCOPE_CHANGED'].includes(x)))throw Error('source_scope_unverified');
 const code=status==='SOURCE_QUERY_PERMISSION_DENIED'?status:errors.find(x=>dateErrors.has(x))??errors.at(-1)??status;
 failureReason(code);return code;
}
export function reconcileCategory(datasets,contract,runId,startedAt,failedAt){
 const overview=datasets.find(d=>d.title==='TRUST2.0-经营概览--品牌');
 if(overview?.status==='complete')return datasets;
 return datasets.map(d=>{
  if(d.reason_code!=='SOURCE_CATEGORY_MISSING')return d;
  const t=contract.find(t=>t.section===d.section&&t.tab===d.tab&&t.title===d.title&&JSON.stringify(t.api_headers??t.headers)===JSON.stringify(d.headers));
  return failedDataset(t,'CATEGORY_CONTEXT_UNAVAILABLE',runId,startedAt,failedAt);
 });
}

export function failedTab(tables,code,runId,startedAt,failedAt,brand='演示品牌乙'){
 failureReason(code);
 return tables.map(t=>brand==='演示品牌乙'&&missingCards.has(t.sheet_name)?unavailable(t):failedDataset(t,code,runId,startedAt,failedAt));
}
