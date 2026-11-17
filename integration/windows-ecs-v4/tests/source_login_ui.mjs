import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const browser=await chromium.launch({headless:true});
try {
 const p=await browser.newPage();let expired=false,slow=false,pending=false,saves=0;const actions=[];
 await p.route('https://ui-test.invalid/**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname;
  if(path==='/source-session/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('/code/source_login.html','utf8')});
  if(path.endsWith('/start'))return route.fulfill({json:{id:'ui-fixture-only'}});
  if(path.endsWith('/save')){saves++;return route.fulfill({json:{saved:true}});}
  if(path.endsWith('/screen')){if(slow){pending=true;await new Promise(r=>setTimeout(r,1500));pending=false;}return expired?route.fulfill({status:409,json:{code:'START_NEW_SESSION'}}):route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="900"><rect width="1280" height="900" fill="white"/></svg>'});}
  if(path.endsWith('/action'))actions.push(req.postDataJSON());
  return route.fulfill({json:{ok:true}});
 });
 await p.goto('https://ui-test.invalid/source-session/');await p.getByRole('button',{name:'开始云端登录'}).click();await p.waitForTimeout(2000);
 await p.locator('#screen').click({position:{x:300,y:400}});await p.locator('#type').fill('ui-fixture-only');await p.getByRole('button',{name:'发送输入内容',exact:true}).click();await p.waitForTimeout(2000);
 assert(actions.some(a=>a.kind==='click'));assert(actions.some(a=>a.text==='ui-fixture-only'));
 slow=true;while(!pending)await p.waitForTimeout(50);
 await p.getByRole('button',{name:'验证并保存登录态'}).click();
 await p.waitForTimeout(3000);assert.equal(saves,1,'save during screenshot must execute exactly once');
 slow=false;await p.getByRole('button',{name:'开始云端登录'}).click();await p.waitForTimeout(1700);
 expired=true;await p.waitForTimeout(2500);
 assert.equal(await p.locator('#screen').getAttribute('src'),null,'expired screenshot must be cleared');
 assert.match(await p.locator('#status').innerText(),/过期/,'expiry must be visible');
 console.log('PASS click, input, queued save exactly once, expired screenshot cleared, visible expiry');
} finally {await browser.close();}
