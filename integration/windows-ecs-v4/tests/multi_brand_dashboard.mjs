// Offline synthetic UI test. No real login/session and no live HTTP requests.
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage();
 const choices=[{tenant:'fixture-t1',brand:'fixture-b1',name:'测试品牌甲'},{tenant:'fixture-t2',brand:'fixture-b2',name:'测试品牌乙'}];
 const html=(await fs.readFile('/ui/data_dashboard.html','utf8')).replace('__BOOTSTRAP_JSON__',JSON.stringify({choices}));
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());
  if(u.pathname==='/access')return route.fulfill({contentType:'text/html',body:html});
  assert(u.pathname.startsWith('/v1/data/tenants/fixture-'));
  const second=u.pathname.includes('fixture-b2');
  return route.fulfill({contentType:'application/json',body:JSON.stringify({brand_count:second?0:1,latest:second?null:{business_rows:3,sheet_count:36,captured_at:'2026-11-06T01:00:00Z'},stored_rows:second?0:3,snapshots:second?0:1,warnings:['合成测试数据','字段来自已核验报表结构，本次源响应未返回表头'],sheets:[{sheet_name:'合成空表示例',row_count:0,is_metadata:false,source_empty:true}],records:[]})});
 });
 await page.goto('https://fixture.invalid/access');
 await page.waitForFunction(()=>document.getElementById('account-summary').textContent.includes('完整入库 1 个'));
 assert.equal(await page.locator('#brand-overview tr').count(),2);
 assert((await page.locator('#brand-overview').innerText()).includes('尚无成功入库'));
 assert.equal(await page.locator('#rows').innerText(),'3');
 assert((await page.locator('#warnings').innerText()).includes('字段来自已核验报表结构，本次源响应未返回表头'));
 assert((await page.locator('#sheets').innerText()).includes('源端空表'));
 await page.locator('#brand').selectOption('1');
 await page.waitForFunction(()=>document.getElementById('rows').textContent==='0');
 assert((await page.locator('#latest').innerText()).includes('无'));
 console.log('PASS synthetic multi-brand overview, per-brand selection, empty brand distinguished');
}finally{await browser.close();}
