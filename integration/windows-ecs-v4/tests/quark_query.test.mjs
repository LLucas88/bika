// Synthetic transport tests; real-source verification is separate.
import test from 'node:test';
import assert from 'node:assert/strict';
import {queryUntilComplete} from '../quark_query.mjs';
const pending={success:true,data:{hasVisibility:true,pollKey:'fixture'}};
test('pending source query is retried unchanged until a complete response',async()=>{
 let calls=0;const keys=[],complete={success:true,data:{hasVisibility:true,value:{page:{count:0}}}};
 assert.equal(await queryUntilComplete(async(timeout,key)=>{keys.push(key);return ++calls<3?pending:complete;},{sleep:async()=>{}}),complete);assert.equal(calls,3);
 assert.deepEqual(keys,[undefined,'fixture','fixture']);
});
test('pending forever fails closed with bounded attempts',async()=>{
 let calls=0;await assert.rejects(queryUntilComplete(async()=>{calls++;return pending;},{sleep:async()=>{},maxAttempts:3}),/pending_timeout/);assert.equal(calls,3);
});
test('deadline stops repeated pending queries',async()=>{
 let time=0,calls=0;await assert.rejects(queryUntilComplete(async()=>{calls++;return pending;},{now:()=>time,sleep:async ms=>{time+=ms;},timeoutMs:1}),/pending_timeout/);assert.equal(calls,1);
});
test('default attempts permit a slow source result after 24 seconds within the deadline',async()=>{
 let time=0,calls=0;const complete={success:true,data:{hasVisibility:true,value:{page:{count:4}}}};
 const result=await queryUntilComplete(async()=>++calls<14?pending:complete,{now:()=>time,sleep:async ms=>{time+=ms;}});
 assert.equal(result,complete);assert.equal(calls,14);assert.equal(time,26000);
});
test('errors and permission denials are not retried or replaced',async()=>{
 for(const response of [{success:false},{success:true,data:{hasVisibility:false,pollKey:'fixture'}}]){
  let calls=0;assert.equal(await queryUntilComplete(async()=>{calls++;return response;}),response);assert.equal(calls,1);
 }
});
