// Internal deployment probe: rejection-only POSTs, no real login or SMS submission.
import fs from 'node:fs';import assert from 'node:assert/strict';
const base='http://127.0.0.1:3000/source-session/';
const headers={'x-forwarded-user':fs.readFileSync('/run/operator_subject','utf8').trim(),'x-forwarded-email':'operator1@example.invalid'};
const checks=[];
assert.equal((await fetch(base+'status')).status,403);checks.push('anonymous_denied');
assert.equal((await fetch(base+'status',{headers:{...headers,'x-forwarded-user':'wrong-fixture'}})).status,403);checks.push('different_operator_denied');
const page=await fetch(base,{headers});assert.equal(page.status,200);const html=await page.text();assert(html.includes('登录并开始采集')&&!html.includes('id="screen"'));checks.push('ordinary_form_served');
assert((page.headers.get('content-security-policy')||'').includes("frame-ancestors 'none'"));assert.equal(page.headers.get('cache-control'),'no-store');checks.push('no_store_and_frame_protection');
const status=await fetch(base+'status',{headers});assert.equal(status.status,200);const s=await status.json();assert(s.queue_available);assert(s.auth.saved_at);assert(s.last_success?.status==='succeeded');checks.push('real_auth_and_ingestion_receipt_visible');
for(const action of ['action','screen','start','save'])assert.equal((await fetch(base+action,{headers})).status,404);checks.push('old_remote_control_routes_removed');
const b=JSON.stringify({account:'fixture',password:'fixture',request_id:'37cee1cf-de10-4401-b007-229cae9ad403'});
assert.equal((await fetch(base+'sms',{method:'POST',headers:{...headers,'content-type':'application/json','origin':'https://wrong.invalid','x-source-action':'1'},body:b})).status,403);checks.push('cross_origin_rejected');
const invalid=await fetch(base+'sms',{method:'POST',headers:{...headers,'content-type':'application/json','origin':'https://192.0.2.17','x-source-action':'1'},body:'{"url":"http://wrong.invalid"}'});assert.equal(invalid.status,422);checks.push('arbitrary_source_denied');
console.log(JSON.stringify({checks,count:checks.length,auth_saved_at:s.auth.saved_at,collection:s.collection,last_success:s.last_success,counts:s.counts,sms_sent:false}));
