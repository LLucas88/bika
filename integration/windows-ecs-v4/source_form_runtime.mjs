import {publishAuth} from './source_auth_store.mjs';
import fs from 'node:fs/promises';import {createRequire} from 'node:module';
import {createPortal} from './source_form_app.mjs';import {prepareLogin} from './source_form_adapter.mjs';
import {saveEncryptedAuthState,restoreEncryptedAuthState} from '/collector/src/auth_state.mjs';
import {listBrands} from '/collector/src/scraper.mjs';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const root='/state/collector',draft=root+'/reauth-candidate.bin';
let countCache=null;
process.umask(0o077);
const read=async name=>{try{const x=JSON.parse(await fs.readFile(root+'/'+name,'utf8'));return x&&typeof x==='object'?x:{};}catch{return {};}};
const write=async(name,value)=>{const file=root+'/'+name;await fs.writeFile(file+'.partial',JSON.stringify(value),{mode:0o600});await fs.rename(file+'.partial',file);};
async function fresh(){try{const age=Date.now()-(await fs.stat(draft)).mtimeMs;return age>=0&&age<3600000;}catch{return false;}}
async function saveCandidate(context){await saveEncryptedAuthState(context,draft+'.partial');await fs.rename(draft+'.partial',draft);}
async function summary(){
 const s=await read('collection-status.json'),auth=await read('reauth-ready.json');
 const collection=Object.fromEntries(['status','error_code','source_error_code','failed_chunk','started_at','checked_at','completed_at','completed_chunks','total_chunks','brand','test_only'].filter(k=>k in s).map(k=>[k,s[k]]));
 const receipt=await read('ingestion-status.json');
 const latest=receipt.latest||null,last_success=receipt.last_success||null,queue_available=receipt.queue_available===true;
 let counts=null;
 if(last_success){
  const stat=await fs.stat(root+'/api-datasets.json').catch(()=>null);
  if(stat&&countCache?.mtime!==stat.mtimeMs){const data=await read('api-datasets.json');countCache={mtime:stat.mtimeMs,at:Date.parse(data.captured_at),counts:Array.isArray(data.datasets)?{tables:data.datasets.length,rows:data.datasets.reduce((n,d)=>n+(Array.isArray(d.rows)?d.rows.length:0),0)}:null};}
  if(countCache?.at===Date.parse(last_success.captured_at))counts=countCache.counts;
 }
 const gate=await read('source-auth-blocked.json');
 const requires_login=(gate.reason==='LOGIN_REQUIRED'&&Date.parse(gate.at)>Date.parse(auth.at||0)) || (s.error_code==='LOGIN_REQUIRED'&&Date.parse(s.checked_at)>Date.parse(auth.at||0));
 return {collection,auth:{saved_at:auth.test_only===true&&auth.brand==='演示品牌丙'?auth.at:null,requires_login},latest,last_success,queue_available,receipt_checked_at:receipt.checked_at||null,counts};
}
async function verifyCandidate(){
 if(!await fresh())throw Error('CANDIDATE_EXPIRED');
 const browser=await chromium.launch({headless:true});
 try{
  const context=await browser.newContext({locale:'zh-CN',viewport:{width:1280,height:900},acceptDownloads:false});context.setDefaultTimeout(4000);
  if(!(await restoreEncryptedAuthState(context,draft)).restored)throw Error('LOGIN_REQUIRED');
  const page=await context.newPage(),cfg=JSON.parse(await fs.readFile('/collector/config.json','utf8'));
  if(new URL(cfg.url).origin!=='https://xy.ele.me')throw Error('SOURCE_UNAVAILABLE');
  await page.goto(cfg.url,{waitUntil:'domcontentloaded',timeout:60000});
  const frame=page.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
  let found=false;const deadline=Date.now()+90000;
  while(Date.now()<deadline){
   if(new URL(page.url()).pathname.startsWith('/login'))throw Error('LOGIN_REQUIRED');
   try{if((await listBrands(frame)).includes('演示品牌丙')){found=true;break;}}catch{}
   await new Promise(r=>setTimeout(r,1000));
  }
  if(!found)throw Error('BRAND_NOT_READY');
  await saveEncryptedAuthState(context,root+'/auth-state.verified.partial');
  try{await fs.copyFile(root+'/auth-state.bin',root+'/auth-state.before-'+Date.now()+'.bin');}catch(e){if(e.code!=='ENOENT')throw e;}
  await publishAuth(root+'/auth-state.verified.partial',root+'/auth-state.bin',null);
   await fs.unlink(root+'/auth-state.verified.partial').catch(()=>{});
 }finally{await browser.close().catch(()=>{});}
}
const portal=await createPortal({subject:(await fs.readFile('/run/operator_subject','utf8')).trim(),html:await fs.readFile(new URL('./source_form.html',import.meta.url)),
 storage:{read,write,summary},candidateFresh:fresh,makeAdapter:()=>prepareLogin({chromium,saveCandidate}),verifyCandidate,
 publish:async()=>{await write('reauth-ready.json',{at:new Date().toISOString(),brand:'演示品牌丙',test_only:true});await fs.unlink(draft).catch(()=>{});},
 audit:(stage,code)=>console.log(JSON.stringify({event:'SOURCE_FORM_STATE',stage,code,at:new Date().toISOString(),test_only:true}))});
portal.server.listen(3000,'0.0.0.0',()=>console.log('SOURCE_FORM_READY'));
process.on('SIGTERM',async()=>{await portal.close();process.exit(0);});
