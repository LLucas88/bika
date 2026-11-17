import test from 'node:test';import assert from 'node:assert/strict';
import {validForm,sendAllowance,sourceError,collectingNow,loginConfigReady} from '../source_form_policy.mjs';
const id='37cee1cf-de10-4401-b007-229cae9ad403',now=Date.parse('2026-11-05T09:00:00Z');
test('observed source configuration envelope, not component state names',()=>{
 assert(loginConfigReady({data:{result:{encrypt:true,publicKey:'fixture-public-key'}}}));
 assert(!loginConfigReady({result:{isNeedEncrypt:true}}));
 assert(!loginConfigReady({data:{result:{encrypt:true}}}));
 assert(!loginConfigReady({data:{result:null}}));
});
test('fixed form fields; arbitrary source URLs and extra fields denied',()=>{
 const b={account:'fixture-only',password:'fixture-not-a-real-password',request_id:id};
 assert(validForm('sms',b));assert(!validForm('sms',{...b,url:'http://other'}));assert(!validForm('sms',{...b,password:''}));
 assert(validForm('login',{code:'123456',request_id:id}));assert(!validForm('login',{code:'123',request_id:id}));
 assert(!validForm('login',{code:123456,request_id:id}));assert(!validForm('login',{code:'123456',request_id:'arbitrary'}));
 assert(validForm('retry',{}));assert(!validForm('retry',{brand:'other'}));
});
test('explicit SMS send idempotency and server-side throttle',()=>{
 const r=sendAllowance({},id,now);assert(r.ok);assert.equal(r.ledger.count,1);
 assert.equal(sendAllowance(r.ledger,id,now+70000).code,'REQUEST_ALREADY_HANDLED');
 assert.equal(sendAllowance(r.ledger,'other',now+1000).code,'SMS_COOLDOWN');
 assert.equal(sendAllowance({...r.ledger,count:15},'other',now+70000).code,'SMS_DAILY_LIMIT');
 assert(sendAllowance({...r.ledger,count:15},'other',now+86400000).ok);
});
test('source errors become fixed codes, no arbitrary response echoed',()=>{
 assert.equal(sourceError('fixture 账号不存在'),'SOURCE_CREDENTIALS_REJECTED');
 assert.equal(sourceError('验证码已过期'),'SOURCE_CODE_REJECTED');
 assert.equal(sourceError('需要滑块安全验证'),'SOURCE_EXTRA_VERIFICATION');
 assert.equal(sourceError('private unexpected detail'),'SOURCE_REQUEST_NOT_CONFIRMED');
});
test('new auth work defers while approved current collection runs',()=>{
 const s={status:'collecting',test_only:true,brand:'演示品牌丙',checked_at:'2026-11-05T08:59:00Z'};
 assert(collectingNow(s,now));assert(!collectingNow({...s,status:'blocked'},now));assert(!collectingNow(s,now+3*3600000));
});
