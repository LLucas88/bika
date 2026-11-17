import http from 'node:http';import crypto from 'node:crypto';
import {allowedRequest,allowedMutation} from './source_login_policy.mjs';
import {validForm,sendAllowance,collectingNow} from './source_form_policy.mjs';
const SAFE=new Set(['SOURCE_CREDENTIALS_REJECTED','SOURCE_CODE_REJECTED','SOURCE_RATE_LIMIT','SOURCE_EXTRA_VERIFICATION','SOURCE_REQUEST_NOT_CONFIRMED','SOURCE_UNAVAILABLE','SOURCE_CONFIG_NOT_READY','BRAND_NOT_READY','LOGIN_REQUIRED','CANDIDATE_EXPIRED']);
export async function createPortal({subject,html,storage,makeAdapter,verifyCandidate,candidateFresh,publish,audit=()=>{}}){
 let adapter=null,id=null,deadline=0,busy=false,job=Promise.resolve(),closed=false;
 let flow=await storage.read('form-status.json');
 if(!['verified','failed','expired'].includes(flow.stage))flow={stage:'idle'};
 const update=async(stage,code=null)=>{flow={stage,code,at:new Date().toISOString()};await storage.write('form-status.json',flow);audit(stage,code);};
 async function release(){const old=adapter;adapter=null;id=null;if(old)await old.close().catch(()=>{});}
 async function verify(){await update('verifying');await verifyCandidate();await publish();await update('verified');}
 const timer=setInterval(()=>{if(adapter&&!busy&&Date.now()>deadline){busy=true;job=release().then(()=>update('expired','SESSION_EXPIRED')).finally(()=>{busy=false;});job.catch(()=>{});}},3000);timer.unref();
 function reply(res,status,value,type='application/json'){
  res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"});
  res.end(type==='application/json'?JSON.stringify(value):value);
 }
 async function readBody(req){const parts=[];let size=0;for await(const chunk of req){size+=chunk.length;if(size>8192)throw Error('BODY_LIMIT');parts.push(chunk);}return JSON.parse(Buffer.concat(parts).toString('utf8'));}
 function background(fn,{allowCodeRetry=false}={}){
  job=(async()=>{try{await fn();}catch(e){const code=SAFE.has(e?.message)?e.message:'SOURCE_UNAVAILABLE';
   if(allowCodeRetry&&code==='SOURCE_CODE_REJECTED'&&adapter&&Date.now()<deadline)await update('sms_sent',code);
   else{await release();await update('failed',code);}
  }finally{busy=false;}})();job.catch(()=>{});
 }
 const server=http.createServer(async(req,res)=>{
  if(!allowedRequest(req,subject))return reply(res,403,{code:'OPERATOR_REQUIRED'});
  if(req.method==='GET'&&req.url==='/source-session/')return reply(res,200,html,'text/html; charset=utf-8');
  if(req.method==='GET'&&req.url==='/source-session/status'){
   try{return reply(res,200,{flow:{...flow,id:adapter?id:null,busy,expires_in:adapter?Math.max(0,Math.floor((deadline-Date.now())/1000)):0},candidate_available:await candidateFresh(),...await storage.summary()});}
   catch{return reply(res,503,{code:'STATUS_UNAVAILABLE'});}
  }
  const action=req.url?.startsWith('/source-session/')?req.url.slice('/source-session/'.length):'';
  if(!['sms','login','retry','cancel'].includes(action))return reply(res,404,{code:'NOT_FOUND'});
  if(!allowedMutation(req))return reply(res,403,{code:'CSRF_DENIED'});
  if(closed||busy)return reply(res,409,{code:'BUSY'});
  busy=true;let handedOff=false,b;
  try{
   try{b=await readBody(req);}catch(e){return reply(res,e.message==='BODY_LIMIT'?413:422,{code:'INVALID_INPUT'});}
   if(!validForm(action,b))return reply(res,422,{code:'INVALID_INPUT'});
   if(action==='cancel'){await release();await update('idle');return reply(res,200,{cancelled:true});}
   if(collectingNow((await storage.summary()).collection))return reply(res,409,{code:'COLLECTION_ACTIVE'});
   if(action==='sms'){
    const allowed=sendAllowance(await storage.read('sms-ledger.json'),b.request_id,Date.now());
    if(!allowed.ok)return reply(res,allowed.code==='REQUEST_ALREADY_HANDLED'?409:429,{code:allowed.code,retry_after:allowed.retry_after});
    await storage.write('sms-ledger.json',allowed.ledger);
    await release();id=crypto.randomUUID();deadline=Date.now()+15*60*1000;
    await update('preparing_sms');handedOff=true;
    background(async()=>{try{adapter=await makeAdapter();await adapter.sendSms(b.account.trim(),b.password);await update('sms_sent');}finally{b.account='';b.password='';}});
    return reply(res,202,{accepted:true});
   }
   if(action==='login'){
    if(!adapter||req.headers['x-source-session']!==id||Date.now()>deadline||flow.stage!=='sms_sent')return reply(res,409,{code:'SESSION_EXPIRED'});
    await update('authenticating');handedOff=true;
    background(async()=>{try{await adapter.submitCode(b.code);await adapter.saveCandidate();await release();await verify();}finally{b.code='';}},{allowCodeRetry:true});
    return reply(res,202,{accepted:true});
   }
   if(!await candidateFresh())return reply(res,409,{code:'CANDIDATE_EXPIRED'});
   await release();await update('verifying');handedOff=true;background(verify);
   return reply(res,202,{accepted:true});
  }catch{return reply(res,503,{code:'SOURCE_UNAVAILABLE'});}
  finally{if(!handedOff)busy=false;}
 });
 server.requestTimeout=15000;server.headersTimeout=10000;
 return {server,close:async()=>{closed=true;clearInterval(timer);await job;await release();}};
}
