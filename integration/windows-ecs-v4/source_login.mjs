// Private upstream of the dedicated MFA proxy. No published ports or request/body logs.
import http from 'node:http';
import fs from 'node:fs/promises';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {allowedRequest,allowedMutation,validAction} from './source_login_policy.mjs';
import {saveEncryptedAuthState,restoreEncryptedAuthState} from '/collector/src/auth_state.mjs';
import {listBrands} from '/collector/src/scraper.mjs';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const subject=(await fs.readFile('/run/operator_subject','utf8')).trim();
const state='/state/collector',prefix='/source-session/';
const pageHTML=await fs.readFile(new URL('./source_login.html',import.meta.url));
process.umask(0o077);
let session=null,busy=false;
const audit=(event)=>console.log(JSON.stringify({event,at:new Date().toISOString(),test_only:true}));
async function close(){const old=session;session=null;if(old)await old.browser.close().catch(()=>{});}
setInterval(()=>{if(session && Date.now()>session.deadline && !busy)close().then(()=>audit('SOURCE_LOGIN_EXPIRED')).catch(()=>{});},5000).unref();
function answer(res,status,body,type='application/json'){res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"});res.end(type==='application/json'?JSON.stringify(body):body);}
http.createServer(async(req,res)=>{
 if(!allowedRequest(req,subject))return answer(res,403,{code:'OPERATOR_REQUIRED'});
 if(req.url===prefix && req.method==='GET')return answer(res,200,pageHTML,'text/html; charset=utf-8');
 if(!['start','screen','action','save','cancel'].some(k=>req.url===prefix+k))return answer(res,404,{code:'NOT_FOUND'});
 if(req.url!==prefix+'screen' && !allowedMutation(req))return answer(res,403,{code:'CSRF_DENIED'});
 if(req.url===prefix+'screen' && req.method!=='GET')return answer(res,405,{code:'METHOD_DENIED'});
 if(busy)return answer(res,409,{code:'BUSY'});
 busy=true;
 try{
  if(session && Date.now()>session.deadline)await close();
  if(req.url===prefix+'start'){
   if(session)return answer(res,409,{code:'SESSION_ALREADY_ACTIVE_WAIT_UP_TO_15_MINUTES'});
   const browser=await chromium.launch({headless:true});
   session={browser,id:crypto.randomUUID(),deadline:Date.now()+15*60*1000};
   const context=await browser.newContext({viewport:{width:1280,height:900},locale:'zh-CN',acceptDownloads:false});
   context.setDefaultTimeout(4000);
   const page=await context.newPage();Object.assign(session,{context,page});
   const current=session;
   page.on('crash',()=>{if(session===current)session.crashed=true;});
   browser.on('disconnected',()=>{if(session===current)session.crashed=true;});
   context.on('page',p=>{if(p!==page)p.close().catch(()=>{});});
   // Operator cannot use the portal as an arbitrary URL navigator.
   await context.route('**/*',async route=>{
    const request=route.request();
    if(request.isNavigationRequest()&&request.frame()===page.mainFrame()){
     const u=new URL(request.url());if(u.protocol!=='https:'||u.hostname!=='xy.ele.me')return route.abort();
    }
    return route.continue();
   });
   let restored=false;
   const draft=state+'/reauth-candidate.bin';
   try{if(Date.now()-(await fs.stat(draft)).mtimeMs<3600000)restored=(await restoreEncryptedAuthState(context,draft)).restored;}catch{}
   const target=restored?JSON.parse(await fs.readFile('/collector/config.json','utf8')).url:'https://xy.ele.me/login/moziWB';
   if(new URL(target).origin!=='https://xy.ele.me')throw Error();
   await page.goto(target,{waitUntil:'domcontentloaded',timeout:45000});
   audit('SOURCE_LOGIN_STARTED');return answer(res,200,{id:session.id,expires_in:900});
  }
  if(!session || req.headers['x-source-session']!==session.id)return answer(res,409,{code:'START_NEW_SESSION'});
  if(session.crashed||!session.browser.isConnected()){
   await close();audit('SOURCE_LOGIN_BROWSER_CLOSED');return answer(res,410,{code:'SOURCE_BROWSER_CLOSED'});
  }
  if(req.url===prefix+'screen')return answer(res,200,await session.page.screenshot({type:'jpeg',quality:75}),'image/jpeg');
  if(req.url===prefix+'cancel'){await close();audit('SOURCE_LOGIN_CANCELLED');return answer(res,200,{closed:true});}
  if(req.url===prefix+'action'){
   let data='';for await(const chunk of req){data+=chunk;if(Buffer.byteLength(data)>8192)return answer(res,413,{code:'TOO_LARGE'});}
   let a;try{a=JSON.parse(data);}catch{return answer(res,400,{code:'INVALID_INPUT'});}
   if(!validAction(a))return answer(res,400,{code:'INVALID_INPUT'});
   if(a.kind==='click')await session.page.mouse.click(a.x,a.y);
   if(a.kind==='drag'){
    await session.page.mouse.move(a.points[0].x,a.points[0].y);await session.page.mouse.down();
    try{for(const p of a.points.slice(1)){await session.page.mouse.move(p.x,p.y);await new Promise(r=>setTimeout(r,20));}}
    finally{await session.page.mouse.up();}
   }
   if(a.kind==='text')await session.page.keyboard.insertText(a.text);
   if(a.kind==='key')await session.page.keyboard.press(a.key);
   return answer(res,200,{ok:true});
  }
  if(req.url===prefix+'save'){
   audit('SOURCE_LOGIN_SAVE_REQUESTED');
   if(new URL(session.page.url()).pathname.startsWith('/login'))return answer(res,422,{code:'LOGIN_OR_APPROVED_BRAND_NOT_READY'});
   // Draft is encrypted and never triggers collection; approved brand still must pass below.
   const draft=state+'/reauth-candidate.bin';
   await saveEncryptedAuthState(session.context,draft+'.partial');
   await fs.rename(draft+'.partial',draft);
   audit('SOURCE_LOGIN_ENCRYPTED_DRAFT_SAVED');
   const config=JSON.parse(await fs.readFile('/collector/config.json','utf8'));
   const url=new URL(config.url);if(url.origin!=='https://xy.ele.me')throw Error();
   await session.page.goto(config.url,{waitUntil:'domcontentloaded',timeout:45000});
   const frame=session.page.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
   let found=false;
   const deadline=Date.now()+60000;
   while(Date.now()<deadline){
    if(new URL(session.page.url()).pathname.startsWith('/login'))break;
    try{if((await listBrands(frame)).includes('演示品牌丙')){found=true;break;}}catch{}
    await new Promise(r=>setTimeout(r,1000));
   }
   if(!found){audit('SOURCE_LOGIN_BRAND_NOT_READY');return answer(res,422,{code:'LOGIN_OR_APPROVED_BRAND_NOT_READY'});}
   if(Date.now()>session.deadline){await close();return answer(res,409,{code:'START_NEW_SESSION'});}
   const candidate=state+'/auth-state.reauth.partial';
   await saveEncryptedAuthState(session.context,candidate);
   try{await fs.copyFile(state+'/auth-state.bin',state+'/auth-state.before-'+Date.now()+'.bin');}catch(e){if(e.code!=='ENOENT')throw e;}
   await fs.chmod(candidate,0o600);await fs.rename(candidate,state+'/auth-state.bin');
   await close();
   await fs.writeFile(state+'/reauth-ready.json',JSON.stringify({at:new Date().toISOString(),brand:'演示品牌丙',test_only:true}),{mode:0o600});
   await fs.unlink(draft).catch(()=>{});
   audit('SOURCE_LOGIN_SAVED_BRAND_VERIFIED');return answer(res,200,{saved:true,brand:'演示品牌丙'});
  }
 }catch{
  // Never emit Playwright errors: these may contain input values or authenticated URLs.
  if(req.url===prefix+'start')await close().catch(()=>{});
  if(session&&(session.crashed||!session.browser.isConnected())){await close();audit('SOURCE_LOGIN_BROWSER_CLOSED');return answer(res,410,{code:'SOURCE_BROWSER_CLOSED'});}
  if(req.url===prefix+'save')audit('SOURCE_LOGIN_SAVE_FAILED');
  answer(res,503,{code:'SOURCE_LOGIN_ACTION_FAILED'});
 }finally{busy=false;}
}).listen(3000,'0.0.0.0',()=>audit('SOURCE_LOGIN_READY'));
process.on('SIGTERM',async()=>{await close();process.exit(0);});
