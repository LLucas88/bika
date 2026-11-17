// Offline browser fixtures verify the ordinary form, not real SMS delivery or business data.
import fs from 'node:fs';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const b=await chromium.launch({headless:true});const checks=[];
try{
 const p=await b.newPage();let sms=0,login=0;const actions=[];
 let status={flow:{stage:'idle',busy:false},collection:{status:'blocked',error_code:'LOGIN_REQUIRED'},auth:{requires_login:true},last_success:null};
 await p.route('https://form-fixture.invalid/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/source-session/')return route.fulfill({contentType:'text/html',body:fs.readFileSync(new URL('../source_form.html',import.meta.url),'utf8')});
  if(path.endsWith('/status'))return route.fulfill({json:status});
  const data=route.request().postDataJSON();actions.push(path);
  if(path.endsWith('/sms')){sms++;assert.equal(data.account,'fixture-account');assert.equal(data.password,'fixture-password');status.flow={stage:'sms_sent',id:'fixture-session',busy:false,at:new Date().toISOString()};}
  else if(path.endsWith('/login')){login++;assert.equal(data.code,'123456');assert.equal(route.request().headers()['x-source-session'],'fixture-session');status={...status,flow:{stage:'verified',busy:false,at:new Date().toISOString()},auth:{saved_at:new Date().toISOString(),requires_login:false},collection:{status:'collecting',completed_chunks:0,total_chunks:8}};}
  else throw Error('unexpected fixture action');
  return route.fulfill({status:202,json:{accepted:true}});
 });
 await p.goto('https://form-fixture.invalid/source-session/');await p.waitForFunction(()=>document.querySelector('#authorization').open);
 assert.equal(await p.locator('img,canvas,iframe').count(),0);checks.push('ordinary_form_no_remote_screen');
 await p.locator('#sms').click();assert.equal(sms,0);checks.push('empty_credentials_do_not_send');
 await p.locator('#account').fill('fixture-account');await p.locator('#password').fill('fixture-password');await p.locator('#sms').click();
 await p.waitForFunction(()=>!document.querySelector('#login').disabled);assert.equal(sms,1);checks.push('one_explicit_sms_request');
 assert(await p.locator('#sms').isDisabled());checks.push('sms_cooldown_visible');
 await p.locator('#code').fill('123456');await p.locator('#login').click();await p.waitForFunction(()=>document.querySelector('#message').textContent.includes('授权已保存'));
 assert.equal(login,1);assert.equal(sms,1);assert.equal(await p.locator('#password').inputValue(),'');assert.equal(await p.locator('#code').inputValue(),'');checks.push('submit_clears_secrets_and_starts_automatic_flow');
 assert(!actions.some(x=>/screen|action|save|start/.test(x)));checks.push('no_coordinate_or_manual_save_actions');
 status={flow:{stage:'idle',busy:false},auth:{saved_at:'2026-11-05T09:02:32Z',requires_login:false},collection:{status:'exported',completed_at:'2026-11-05T10:00:00Z'},last_success:{captured_at:'2026-11-05T10:00:00Z',status:'succeeded'},latest:{captured_at:'2026-11-05T10:00:00Z',status:'succeeded'},counts:{tables:36,rows:1}};
 await p.locator('#refresh').click();await p.waitForFunction(()=>document.querySelector('#task').textContent.includes('入库均已完成'));
 assert.match(await p.locator('#latest').innerText(),/36 张表/);checks.push('confirmed_ingestion_distinct_from_login');
 status={...status,flow:{stage:'failed',code:'BRAND_NOT_READY',at:new Date().toISOString()},candidate_available:true,collection:{status:'blocked'}};
 await p.locator('#refresh').click();await p.waitForFunction(()=>!document.querySelector('#retry').hidden);assert.match(await p.locator('#message').innerText(),/无需重新输入密码/);checks.push('candidate_retry_without_sms');
 status={...status,flow:{stage:'idle'},collection:{status:'blocked',error_code:'CLOUD_CHUNK_FAILED',source_error_code:'SOURCE_QUERY_PERMISSION_DENIED',checked_at:new Date().toISOString()}};
 await p.locator('#refresh').click();await p.waitForFunction(()=>document.querySelector('#task').textContent.includes('源平台报表查询权限被拒绝'));
 assert.match(await p.locator('#task').innerText(),/重新登录不能修复/);checks.push('source_permission_error_not_login_expiry');
 console.log(JSON.stringify({offline_ui_checks:checks,count:checks.length,real_sms_tested:false}));
}finally{await b.close();}
