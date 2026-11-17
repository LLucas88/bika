import {confirmFailureAuth} from './failed_chunk_auth.mjs';
import {fingerprint,publishAuth} from './source_auth_store.mjs';
import {failedTab,failureFromProgress,reconcileCategory} from './partial_failures.mjs';
// Only this parent can publish a completed receipt. Child files never enter the sender queue.
import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {groups,mergeChunks,recoverFailedTab} from './cloud_chunks.mjs';
import {safeSourceFailure,retryableSourceFailure} from './cloud_failure.mjs';
import {boundedCommand,childExitFailure} from './cloud_process.mjs';
import {assertSourceBrand} from './source_brands.mjs';

const [source='/collector',state='/state/collector',brand='演示品牌丙']=process.argv.slice(2);
assertSourceBrand(brand);
if(process.platform!=='linux'||source!=='/collector'||state!=='/state/collector')throw Error('unapproved_cloud_collector');
process.umask(0o077);
const startedAt=new Date().toISOString(),runId=crypto.randomUUID();
const atomic=async(file,data)=>{const temp=file+'.partial';await fs.writeFile(temp,JSON.stringify(data),{mode:0o600});await fs.rename(temp,file);};
const status=async(value)=>atomic(path.join(state,'collection-status.json'),{...value,plan_version:brand==='演示品牌乙'?3:2,brand,test_only:true,started_at:startedAt,checked_at:new Date().toISOString(),run_id:runId});
let child, failedChunk = null, sourceFailure = null;
let authGeneration=await fingerprint(path.join(state,'auth-state.bin'));
async function renewFrom(dir){const target=path.join(state,'auth-state.bin');if(!await publishAuth(path.join(dir,'auth-state.bin'),target,authGeneration))throw Error('SOURCE_SESSION_CHANGED');authGeneration=await fingerprint(target);}
process.on('SIGTERM',()=>{if(child)child.kill('SIGTERM');process.exit(143);});
try{
 await fs.mkdir(state,{recursive:true});
 const contract=JSON.parse(await fs.readFile(new URL('./quark-all-contract.json',import.meta.url),'utf8')).tables;
 const plan=groups(contract,brand==='演示品牌乙'?1:2),chunks=[],completedTabs=[];
 await status({status:'collecting',completed_chunks:0,total_chunks:plan.length});
 const run=path.join(state,'runs',runId);await fs.mkdir(run,{recursive:true});
 await atomic(path.join(state,'checkpoint.json'),{startedAt,runStatus:'in_progress',datasets:[],completedTabs:[],errors:[]});
 for(let i=0;i<plan.length;i++){
  failedChunk = i + 1;
  let dir,completed=false,failureCode=null,authVerified=false;
  for(let attempt=0;attempt<(brand==='演示品牌乙'?1:2);attempt++){
   dir=path.join(run,String(i+1)+(attempt?'-retry':''));await fs.mkdir(dir,{recursive:true});
   await fs.copyFile(path.join(state,'auth-state.bin'),path.join(dir,'auth-state.bin'));
   const outcome=await new Promise((resolve,reject)=>{
   const bounded=boundedCommand(process.execPath,[fileURLToPath(new URL('./unattended_api_collect.mjs',import.meta.url)),source,dir,brand,'collect',JSON.stringify(plan[i])]);
   child=spawn(bounded.command,bounded.args,{stdio:['ignore','pipe','pipe']});
   // Drain but never forward source/browser output into the system journal.
   child.stdout.resume();child.stderr.resume();child.once('error',()=>reject(Error('chunk_spawn_failed')));child.once('exit',(code,signal)=>resolve({code,signal}));
   });child=null;
   const exitFailure=childExitFailure(outcome.code,outcome.signal);
   let s;
   if(exitFailure==='CHUNK_TIMEOUT'||exitFailure==='CHUNK_TERMINATED')s={status:'blocked',error_code:exitFailure};
   else{
    try{s=JSON.parse(await fs.readFile(path.join(dir,'collection-status.json'),'utf8'));}
    catch{s={status:'blocked',error_code:'COLLECTION_FAILED'};}
    if(exitFailure&&!s.error_code)s={status:'blocked',error_code:exitFailure};
   }
   if(outcome.code===0&&s.status==='exported'&&s.test_only===true){
    try{
     const payload=JSON.parse(await fs.readFile(path.join(dir,'api-datasets.json'),'utf8'));
     mergeChunks(contract.filter(t=>plan[i].includes(t.section+'|'+t.tab)),[payload],payload.captured_at,brand);
    }catch{s={status:'blocked',error_code:'SOURCE_SCHEMA_MISMATCH'};}
   }
   sourceFailure = s.error_code ? safeSourceFailure(s.error_code) : null;
   authVerified=false;
   authVerified=await confirmFailureAuth({code:s.error_code,brand,started:Date.parse(startedAt),
    read:async()=>{try{return JSON.parse(await fs.readFile(path.join(dir,'auth-refresh.json'),'utf8'));}catch{return null;}},
    probe:async()=>{
     const bounded=boundedCommand(process.execPath,[fileURLToPath(new URL('./unattended_api_collect.mjs',import.meta.url)),source,dir,brand,'preflight'],180);
     const result=await new Promise((resolve,reject)=>{child=spawn(bounded.command,bounded.args,{stdio:'ignore'});child.once('error',reject);child.once('exit',(code)=>resolve(code));});child=null;
     let checked;try{checked=JSON.parse(await fs.readFile(path.join(dir,'collection-status.json'),'utf8'));}catch{return false;}
     if(checked.error_code==='LOGIN_REQUIRED')sourceFailure='LOGIN_REQUIRED';
     return result===0&&checked.status==='preflight_passed'&&checked.brand===brand;
    }});
   if(authVerified)await renewFrom(dir);
   if(outcome.code===0&&s.status==='exported'&&s.test_only===true){completed=true;break;}
   if(brand==='演示品牌乙'||attempt===1||!retryableSourceFailure(s.error_code)){
    if(!authVerified)throw Error('failed_chunk_auth_unverified');
    let progress=[];try{progress=(await fs.readFile(path.join(dir,'progress.jsonl'),'utf8')).trim().split('\n').filter(Boolean).map(JSON.parse);}catch{}
    failureCode=failureFromProgress(s.error_code==='LOGIN_OR_REPORT_NOT_READY'&&authVerified?'SOURCE_REPORT_NOT_READY':s.error_code,progress);
    break;
   }
   await status({status:'collecting',completed_chunks:i,total_chunks:plan.length,retrying_chunk:i+1});
   console.log('CLOUD_CHUNK_RETRY_WAIT '+(i+1));
   await new Promise(resolve=>setTimeout(resolve,60000));
  }
  if(!completed){
   if(!failureCode||!authVerified)throw Error('chunk_collection_failed');
   const failedAt=new Date().toISOString();
   const tables=contract.filter(t=>plan[i].includes(t.section+'|'+t.tab));
   let failedCheckpoint;
   try{failedCheckpoint=JSON.parse(await fs.readFile(path.join(dir,'checkpoint.json'),'utf8'));}
   catch(error){
    if(error.code!=='ENOENT'||failureCode!=='SOURCE_REPORT_NOT_READY'||!authVerified)throw error;
    // No table was queried before readiness failed. Fresh same-brand preflight
    // authorizes only unavailable metadata; never invent rows or reuse history.
    failedCheckpoint={brand,startedAt:failedAt,datasets:[]};
   }
   chunks.push({schema_version:1,test_only:true,brand_name:brand,captured_at:failedAt,
     datasets:recoverFailedTab(tables,failedCheckpoint,brand,failureCode,runId,startedAt,failedAt)});
   completedTabs.push(...plan[i]);
   await atomic(path.join(state,'checkpoint.json'),{startedAt,runStatus:'in_progress',completedTabs,datasets:chunks.flatMap(c=>c.datasets),errors:[]});
   await status({status:'collecting',completed_chunks:i+1,total_chunks:plan.length});
   console.log('CLOUD_TAB_UNAVAILABLE '+failureCode);continue;
  }
  const c=JSON.parse(await fs.readFile(path.join(dir,'api-datasets.json'),'utf8'));
  const checkpoint=JSON.parse(await fs.readFile(path.join(dir,'checkpoint.json'),'utf8'));
  if(checkpoint.errors.length||checkpoint.completedTabs.length!==plan[i].length||plan[i].some(k=>!checkpoint.completedTabs.includes(k)))throw Error('chunk_page_coverage_failed');
  chunks.push(c);completedTabs.push(...plan[i]);
  await renewFrom(dir);
  await atomic(path.join(state,'checkpoint.json'),{startedAt,runStatus:'in_progress',completedTabs,datasets:chunks.flatMap(c=>c.datasets),errors:[]});
  await status({status:'collecting',completed_chunks:i+1,total_chunks:plan.length});
  console.log('CLOUD_CHUNK_COMPLETED '+(i+1)+'/'+plan.length);
 }
 const capturedAt=new Date().toISOString();
 if(brand==='演示品牌乙'){
  const reconciled=reconcileCategory(chunks.flatMap(c=>c.datasets),contract,runId,startedAt,capturedAt);
  chunks.splice(0,chunks.length,{schema_version:1,test_only:true,brand_name:brand,captured_at:capturedAt,datasets:reconciled});
 }
 const payload=mergeChunks(contract,chunks,capturedAt,brand);
 if(!payload.datasets.some(d=>d.status==='complete'))throw Error('no_available_tables');
 const output=path.join(state,'api-datasets.json');await atomic(output,payload);
 await atomic(path.join(state,'checkpoint.json'),{startedAt,runStatus:'accepted_for_export',completedTabs,datasets:payload.datasets,errors:[]});
 await status({status:'exported',completed_chunks:plan.length,total_chunks:plan.length,table_count:payload.datasets.length,available_table_count:payload.datasets.filter(d=>d.status==='complete').length,unavailable_table_count:payload.datasets.filter(d=>d.status==='unavailable').length,unavailable_reasons:[...new Set(payload.datasets.filter(d=>d.status==='unavailable').map(d=>d.reason_code))],collection_status:payload.datasets.some(d=>d.status==='unavailable')?'partial':'complete',output_path:output,completed_at:payload.captured_at});
 console.log('CLOUD_FULL_SNAPSHOT_EXPORTED');
}catch{
 await status({status:'blocked',error_code:sourceFailure==='LOGIN_REQUIRED'?'LOGIN_REQUIRED':'CLOUD_CHUNK_FAILED',source_error_code:sourceFailure,failed_chunk:failedChunk,collected:false});
 console.log('CLOUD_CHUNK_FAILED_NO_PARTIAL_HANDOFF');process.exitCode=2;
}
