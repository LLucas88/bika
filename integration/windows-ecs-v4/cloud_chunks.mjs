import {approvedFailed,failedTab} from './partial_failures.mjs';
import {approvedUnavailable} from './partial_category.mjs';
// Bound browser lifetime without weakening the existing all-table ingestion contract.
import {assertSourceBrand} from './source_brands.mjs';
export function groups(contract,size=2){
 if(!Number.isInteger(size)||size<1||size>4)throw Error('invalid_chunk_size');
 const keys=[...new Set(contract.map(t=>`${t.section}|${t.tab}`))];
 const result=[];let current=[];
 for(const key of keys){
  if(key==='TRUST1.0诊断|竞对运营效率'){
   if(current.length)result.push(current);current=[];result.push([key]);continue;
  }
  current.push(key);if(current.length===size){result.push(current);current=[];}
 }
 if(current.length)result.push(current);
 return result;
}
const identity=t=>JSON.stringify([t.section,t.tab,t.title,t.api_headers??t.headers]);
export function mergeChunks(contract,chunks,capturedAt=new Date().toISOString(),brand='演示品牌丙'){
 assertSourceBrand(brand);
 const expected=new Map(),seen=new Set(),datasets=[];
 for(const t of contract){
  const canonical=identity(t);
  for(const candidate of [t,...(t.source_variants??[]).map(v=>({...t,...v,api_headers:v.api_headers??v.headers}))]){
   const key=identity(candidate);
   if(expected.has(key)&&expected.get(key)!==canonical)throw Error('ambiguous_contract');
   expected.set(key,canonical);
  }
 }
 for(const c of chunks){
  if(c.schema_version!==1||c.test_only!==true||c.brand_name!==brand)throw Error('invalid_chunk_scope');
  for(const d of c.datasets){
   const key=identity(d);
   const canonical=expected.get(key);
   if(!canonical||seen.has(canonical)||(d.status!=='complete'&&!approvedUnavailable(d,brand)&&!approvedFailed(d,contract.find(t=>identity(t)===canonical),brand,capturedAt)))throw Error('incomplete_or_duplicate_chunk');
   seen.add(canonical);datasets.push(d);
  }
 }
 if(seen.size!==contract.length||!Number.isFinite(Date.parse(capturedAt)))throw Error('incomplete_snapshot');
 return {schema_version:1,test_only:true,brand_name:brand,captured_at:capturedAt,datasets};
}

export function recoverFailedTab(contract,checkpoint,brand,code,runId,startedAt,failedAt){
 assertSourceBrand(brand);
 const begun=Date.parse(checkpoint?.startedAt),start=Date.parse(startedAt),end=Date.parse(failedAt);
 if(!checkpoint||checkpoint.brand!==brand||!Array.isArray(checkpoint.datasets)||
    ![begun,start,end].every(Number.isFinite)||begun<start||begun>end)throw Error('failed_checkpoint_scope_unverified');
 const result=failedTab(contract,code,runId,startedAt,failedAt,brand),seen=new Set();
 for(const d of checkpoint.datasets){
  if(d.status!=='complete'){
   if(!contract.some(t=>t.section===d.section&&t.tab===d.tab))throw Error('failed_checkpoint_scope_unverified');
   continue;
  }
  const matches=contract.filter(t=>[t,...(t.source_variants??[]).map(v=>({...t,...v,api_headers:v.api_headers??v.headers}))].some(t=>identity(t)===identity(d)));
  if(matches.length!==1){
   const known=contract.filter(t=>[t,...(t.source_variants??[]).map(v=>({...t,...v}))].some(t=>t.section===d.section&&t.tab===d.tab&&t.title===d.title));
   if(code!=='SOURCE_SCHEMA_MISMATCH'||matches.length||known.length!==1)throw Error('failed_checkpoint_schema_unverified');
   const key=identity(known[0]);if(seen.has(key))throw Error('failed_checkpoint_duplicate');seen.add(key);
   // A known report with unverified columns is unavailable, not an empty success.
   // Keep none of its values; the parent has freshly verified source authority.
   continue;
  }
  const t=matches[0],key=identity(t);
  if(seen.has(key))throw Error('failed_checkpoint_duplicate');seen.add(key);
  if(d.status==='complete'){
   if(d.failureReason||!Array.isArray(d.rows))throw Error('failed_checkpoint_inconsistent');
   // Preserve only this run's completed card. The full payload still passes
   // the existing source column/date/brand/precision parser before any upload.
   mergeChunks([t],[{schema_version:1,test_only:true,brand_name:brand,datasets:[d]}],failedAt,brand);
   result[contract.indexOf(t)]=d;
  }
 }
 return result;
}
