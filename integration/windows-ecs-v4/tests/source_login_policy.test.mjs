import test from 'node:test';
import assert from 'node:assert/strict';
import {allowedRequest,allowedMutation,validAction,ORIGIN,EMAIL} from '../source_login_policy.mjs';
test('exact operator subject and email; missing identity denied',()=>{
 assert.equal(allowedRequest({headers:{}},'operator'),false);
 assert.equal(allowedRequest({headers:{'x-forwarded-email':EMAIL,'x-forwarded-user':'other'}},'operator'),false);
 assert.equal(allowedRequest({headers:{'x-forwarded-email':EMAIL,'x-forwarded-user':'operator'}},'operator'),true);
 assert.equal(allowedRequest({headers:{'x-forwarded-email':EMAIL,'x-forwarded-user':''}},''),false);
});
test('operator drag is bounded, no generated challenge solution',()=>{
 assert.equal(validAction({kind:'drag',points:[{x:1,y:2},{x:90,y:2}]}),true);
 assert.equal(validAction({kind:'drag',points:[{x:1,y:2},{x:9000,y:2}]}),false);
 assert.equal(validAction({kind:'drag',points:Array(65).fill({x:1,y:2})}),false);
});
test('mutations require exact origin and non-simple request',()=>{
 const r={method:'POST',headers:{origin:ORIGIN,'x-source-action':'1','content-type':'application/json'}};
 assert.equal(allowedMutation(r),true);
 for(const key of ['origin','x-source-action','content-type'])assert.equal(allowedMutation({...r,headers:{...r.headers,[key]:'wrong'}}),false);
 assert.equal(allowedMutation({...r,method:'GET'}),false);
});
test('input bounds and navigation shortcuts denied',()=>{
 for(const a of [{kind:'click',x:-1,y:0},{kind:'click',x:1280,y:0},{kind:'key',key:'Control+L'},{kind:'navigate',url:'http://localhost'},{kind:'text',text:'x'.repeat(257)},null])assert.equal(validAction(a),false);
 for(const a of [{kind:'click',x:20,y:30},{kind:'text',text:'test仅为单元测试'},{kind:'key',key:'Tab'}])assert.equal(validAction(a),true);
});
