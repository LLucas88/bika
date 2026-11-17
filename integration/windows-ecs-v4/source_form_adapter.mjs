// Runs the platform's own login form and encryption logic. Never logs inputs, requests or responses.
import {sourceError,loginConfigReady} from './source_form_policy.mjs';
const pause=ms=>new Promise(r=>setTimeout(r,ms));
export async function prepareLogin({chromium,saveCandidate}){
 const browser=await chromium.launch({headless:true});
 try{
  const context=await browser.newContext({locale:'zh-CN',viewport:{width:1280,height:900},acceptDownloads:false});
  context.setDefaultTimeout(5000);const page=await context.newPage();let configured=false,extra=false;
  context.on('page',other=>{if(other!==page)other.close().catch(()=>{});});
  page.on('response',async r=>{try{
   if((r.url()+' '+(r.request().postData()||'')).includes('getLoginConfig')&&r.status()===200){
    configured=loginConfigReady(await r.json());
   }
  }catch{}});
  await context.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.hostname==='quark.alibaba.com')return route.abort();
   if(req.isNavigationRequest()&&req.frame()===page.mainFrame()){
    if(url.origin!=='https://xy.ele.me'){extra=true;return route.abort();}
    // Auth cookies have been installed before this navigation. Do not load the large dashboard here.
    if(!url.pathname.startsWith('/login'))return route.fulfill({status:200,contentType:'text/html',body:'<!doctype html><title>Authorization received</title>'});
   }
   return route.continue();
  });
  await page.goto('https://xy.ele.me/login/moziWB',{waitUntil:'domcontentloaded',timeout:45000});
  await page.locator('#username').waitFor({state:'visible'});
  const until=Date.now()+20000;while(!configured&&Date.now()<until)await pause(250);
  if(!configured)throw Error('SOURCE_CONFIG_NOT_READY');
  async function errorCode(){
   if(extra)return 'SOURCE_EXTRA_VERIFICATION';
   const message=await page.locator('.ant-message-error,.ant-form-item-explain-error,.ant-modal-body').allTextContents().catch(()=>[]);
   return sourceError(message.join(' '));
  }
  return {
   sendSms:async(account,password)=>{
    await page.locator('#username').fill(account);await page.locator('#password').fill(password);
    await page.getByRole('button',{name:'发送验证码',exact:true}).click();
    const until=Date.now()+30000;
    while(Date.now()<until){
     if(await page.getByRole('button',{name:/\d+s 后重试/}).isVisible().catch(()=>false))return;
     if(await page.locator('.ant-message-error').count())throw Error(await errorCode());
     await pause(300);
    }
    throw Error(await errorCode());
   },
   submitCode:async(code)=>{
    await page.locator('#captcha').fill(code);await page.getByRole('button',{name:/^登\s*录$/}).click();
    const until=Date.now()+35000;
    while(Date.now()<until){
     const u=new URL(page.url());
     if(u.origin==='https://xy.ele.me'&&!u.pathname.startsWith('/login'))return;
     if(extra||await page.locator('.ant-message-error').count())throw Error(await errorCode());
     await pause(300);
    }
    throw Error(await errorCode());
   },
   saveCandidate:()=>saveCandidate(context),
   close:()=>browser.close(),
   inspect:async()=>({configured,username:await page.locator('#username').count()===1,password:await page.locator('#password').count()===1,code:await page.locator('#captcha').count()===1})
  };
 }catch(e){await browser.close().catch(()=>{});throw Error(['SOURCE_CONFIG_NOT_READY'].includes(e.message)?e.message:'SOURCE_UNAVAILABLE');}
}
