import test from 'node:test';import assert from 'node:assert/strict';import {once} from 'node:events';
import {createPortal} from '../source_form_app.mjs';
import {request} from 'node:http';
const id='37cee1cf-de10-4401-b007-229cae9ad403';
async function harness(t,{failVerify=false,sendError=null}={}){
 const records=new Map(),calls=[],inputs=[];let attempts=0;
 const storage={read:async name=>records.get(name)||{},write:async(name,value)=>records.set(name,structuredClone(value)),summary:async()=>({collection:{}})};
 const portal=await createPortal({subject:'operator',html:'form-fixture',storage,
  makeAdapter:async()=>({sendSms:async(account,password)=>{inputs.push({account,password});calls.push('sms');if(sendError)throw Error(sendError);},submitCode:async()=>calls.push('login'),saveCandidate:async()=>calls.push('candidate'),close:async()=>calls.push('close')}),
  verifyCandidate:async()=>{calls.push('verify');if(failVerify&&attempts++===0)throw Error('BRAND_NOT_READY');},
  candidateFresh:async()=>calls.includes('candidate'),publish:async()=>calls.push('publish')});
 const server=portal.server;server.listen(0,'127.0.0.1');await once(server,'listening');
 t.after(async()=>{await portal.close();await new Promise(r=>server.close(r));});
 const headers={'x-forwarded-user':'operator','x-forwarded-email':'operator1@example.invalid','origin':'https://192.0.2.17','x-source-action':'1','content-type':'application/json'};
 const call=async(path,body,extra={})=>{const r=await fetch('http://127.0.0.1:'+server.address().port+'/source-session/'+path,{method:body===undefined?'GET':'POST',headers:{...headers,...extra},body:body===undefined?undefined:JSON.stringify(body)});return {status:r.status,data:await r.json()};};
 async function wait(stage){for(let n=0;n<50;n++){const r=await call('status');if(r.data.flow.stage===stage)return r.data;await new Promise(r=>setTimeout(r,10));}throw Error('stage timeout '+stage);}
 return {call,wait,calls,records,headers,inputs,port:server.address().port};
}
test('authentication, origin and arbitrary fields fail closed before source work',async t=>{
 const x=await harness(t);
 assert.equal((await x.call('status',undefined,{'x-forwarded-user':'other'})).status,403);
 assert.equal((await x.call('sms',{account:'fixture',password:'fixture-only',request_id:id},{origin:'https://wrong.example'})).status,403);
 assert.equal((await x.call('sms',{account:'fixture',password:'fixture-only',request_id:id,url:'http://other'})).status,422);
 assert.equal((await x.call('sms',{account:'fixture',password:'x'.repeat(9000),request_id:id})).status,413);
 assert.equal((await x.call('action',{kind:'text',text:'fixture'})).status,404);
 assert.equal((await x.call('screen')).status,404);
 assert.equal(x.calls.length,0);
});
test('UTF-8 credentials remain intact across network chunk boundaries',async t=>{
 const x=await harness(t),password='合成测试-password',body=Buffer.from(JSON.stringify({account:'fixture',password,request_id:id}));
 const split=body.indexOf(Buffer.from('合'))+1;
 const response=await new Promise((resolve,reject)=>{const req=request({hostname:'127.0.0.1',port:x.port,path:'/source-session/sms',method:'POST',headers:x.headers},res=>{res.resume();res.on('end',()=>resolve(res.statusCode));});req.on('error',reject);req.write(body.subarray(0,split));setTimeout(()=>req.end(body.subarray(split)),10);});
 assert.equal(response,202);await x.wait('sms_sent');assert.equal(x.inputs[0].password,password);
});
test('explicit SMS is sent once; only validated auth publishes after browser close',async t=>{
 const x=await harness(t);const body={account:'fixture',password:'never-return-this-password',request_id:id};
 assert.equal((await x.call('sms',body)).status,202);const state=await x.wait('sms_sent');
 assert.equal((await x.call('sms',body)).status,409);assert.equal(x.calls.filter(x=>x==='sms').length,1);
 assert.equal((await x.call('login',{code:'123456',request_id:id},{'x-source-session':'wrong'})).status,409);
 assert.equal((await x.call('login',{code:'123456',request_id:id},{'x-source-session':state.flow.id})).status,202);
 const result=await x.wait('verified');assert.deepEqual(x.calls,['sms','login','candidate','close','verify','publish']);
 assert(!JSON.stringify(result).includes(body.password));assert(!JSON.stringify([...x.records.values()]).includes(body.password));
});
test('failed brand verification cannot publish; retry reuses encrypted candidate',async t=>{
 const x=await harness(t,{failVerify:true});await x.call('sms',{account:'fixture',password:'fixture-only',request_id:id});const state=await x.wait('sms_sent');
 await x.call('login',{code:'123456',request_id:id},{'x-source-session':state.flow.id});await x.wait('failed');
 assert(!x.calls.includes('publish'));assert.equal((await x.call('retry',{})).status,202);await x.wait('verified');
 assert.equal(x.calls.filter(x=>x==='sms').length,1);assert.equal(x.calls.filter(x=>x==='publish').length,1);
});
test('server-side SMS cooldown survives saved ledger',async t=>{
 const x=await harness(t);x.records.set('sms-ledger.json',{last:Date.now(),ids:[],day:'2026-11-05',count:1});
 const r=await x.call('sms',{account:'fixture',password:'fixture-only',request_id:id});assert.equal(r.status,429);assert.equal(r.data.code,'SMS_COOLDOWN');
});
test('source error details and credentials never enter status or storage',async t=>{
 const secret='fixture-sensitive-password';const x=await harness(t,{sendError:'source private message '+secret});
 await x.call('sms',{account:'fixture',password:secret,request_id:id});const result=await x.wait('failed');
 assert.equal(result.flow.code,'SOURCE_UNAVAILABLE');assert(!JSON.stringify(result).includes(secret));
 assert(!JSON.stringify([...x.records.values()]).includes(secret));assert(!x.calls.includes('publish'));
});
