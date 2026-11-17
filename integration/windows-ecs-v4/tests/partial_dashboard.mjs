// Synthetic browser test; fixture routes only.
import fs from 'node:fs';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const html=fs.readFileSync('/code/deploy/identity/data_dashboard.html','utf8').replace('__BOOTSTRAP_JSON__',JSON.stringify({choices:[{tenant:'fixture-t',brand:'fixture-b',name:'合成测试品牌'}]}));
 await page.route('**/*',route=>route.fulfill({contentType:route.request().url().endsWith('/access')?'text/html':'application/json',body:route.request().url().endsWith('/access')?html:JSON.stringify({brand_count:1,latest:{sheet_count:31,expected_sheet_count:36,unavailable_count:5,collection_status:'partial',business_rows:31,captured_at:'2026-11-10T03:00:00Z'},snapshots:1,stored_rows:31,warnings:['合成验收'],sheets:[{sheet_name:'缺失表',row_count:null,collection_status:'unavailable',reason_code:'SOURCE_CATEGORY_MISSING',source_empty:false},{sheet_name:'超时表',row_count:null,collection_status:'unavailable',reason_code:'SOURCE_QUERY_FAILED'},{sheet_name:'日期失败表',row_count:null,collection_status:'unavailable',reason_code:'SOURCE_DATE_UNCONFIRMED'},{sheet_name:'依赖失败表',row_count:null,collection_status:'unavailable',reason_code:'SOURCE_DEPENDENCY_UNAVAILABLE'},{sheet_name:'真实空表',row_count:0,source_empty:true}],records:[{batch_id:'fixture',status:'succeeded',collection_status:'partial'}]})}));
 await page.goto('https://fixture.invalid/access');
 await page.waitForFunction(()=>document.getElementById('status').textContent.includes('31 / 36'));
 assert.match(await page.locator('#brand-overview').innerText(),/部分完成/);
 assert.match(await page.locator('#sheets').innerText(),/缺失表\s+—\s+源品类缺失，未采集/);
 assert.match(await page.locator('#sheets').innerText(),/真实空表\s+0\s+业务快照（源端空表/);
 assert.match(await page.locator('#records').innerText(),/已入库（部分完成）/);
 assert.match(await page.locator('#sheets').innerText(),/超时表\s+—\s+查询失败，未采集/);
 assert.match(await page.locator('#sheets').innerText(),/日期失败表\s+—\s+日期条件未确认，未采集/);
 assert.match(await page.locator('#sheets').innerText(),/依赖失败表\s+—\s+品类依赖未能确认，未采集/);
 assert.deepEqual(errors,[]);
 console.log('PASS partial counts, missing is dash, true empty is zero, batch partial, no page errors');
}finally{await browser.close();}
