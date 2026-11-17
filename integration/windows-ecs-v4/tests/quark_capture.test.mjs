// Explicit synthetic transport fixtures; not real-platform acceptance.
import test from 'node:test';
import assert from 'node:assert/strict';
import {attachQuarkCapture} from '../quark_capture.mjs';
function fixture(precision=false,pendingOnce=false,nativeVisible=false){
 let callback,onRequest,seen; const requests=[];
 const page={on:(event,cb)=>{if(event==='request')onRequest=cb;else callback=cb;}};
 const api=attachQuarkCapture(page);
 const params={secureParams:'fixture-secret',pollKey:'prior-page-poll-key',configs:[{datasetGuid:1,type:'fixture-page',config:{offset:0,limit:15}}]};
 const body={success:true,data:{value:{columns:[{cells:[{props:{label:'fixture',hasPermission:true}}]}],page:{count:2,offset:0,limit:15},values:[[{v:'1.00000000000000001'}],[{v:'2'}]]}}};
 if(precision){body.data.hasVisibility=true;params.configs.push({type:'condition',config:{value:'演示品牌丙'}},{type:'condition',config:{value:{start:'2025-11-06',end:'2026-11-05'}}});}
 if(nativeVisible)body.data.hasVisibility=true;
 const req={url:()=> 'https://quark.alibaba.com/fbi/.json?event_submit_doGetWidgetData=1&_widgetId=fixture-widget',method:()=> 'POST',postData:()=>new URLSearchParams({params:JSON.stringify(params)}).toString(),timing:()=>({startTime:1}),allHeaders:async()=>({':authority':'quark.alibaba.com',cookie:'fixture-cookie','content-type':'application/x-www-form-urlencoded'}),frame:()=>({evaluate:async(_,args)=>{seen=args;requests.push(args);return pendingOnce&&requests.length===1?{success:true,data:{hasVisibility:true,pollKey:"new-current-page-key"}}:structuredClone(body);}})};
 onRequest(req);callback({request:()=>req,json:async()=>structuredClone(body)});
 return {api,params,requests,getSeen:()=>seen};
}
test('existing observed pagination does not require page-two button',async()=>{
 const {api}=fixture();await api.learnPagination({locator:()=>{throw Error('must not operate page');}});
});
test('complete permitted native table matching visible count avoids redundant query',async()=>{
 const {api,getSeen}=fixture(false,false,true);
 const result=await api.capture('fixture-widget',{total:2});
 assert.equal(result.row_count,2);assert.equal(result.rows[0][0].v,'1.00000000000000001');
 assert.equal(getSeen(),undefined);
});
test('native table without a matching visible count still requires a fresh query',async()=>{
 const {api,getSeen}=fixture(false,false,true);
 await api.capture('fixture-widget',{});assert(getSeen());
});
test('freshness uses local request event even when browser timing clock differs',async()=>{
 const notBefore=Date.now()-1,{api,getSeen}=fixture(true);
 const result=await api.capture('fixture-widget',{total:2},{notBefore,brand:'演示品牌丙',range:{start:'2025-11-06',end:'2026-11-05'}});
 assert(Date.parse(result.query_proof.query_started_at)>=notBefore);
 assert.equal(getSeen(),undefined,'complete fresh native response does not require replay');
});
test('source-tab capture dispatches fresh brand proof without DOM row rendering',async()=>{
 const notBefore=Date.now()-1,{api,getSeen}=fixture(true);
 const result=await api.capture('fixture-widget',{}, {kind:'source_tab',tab:'会员特价菜核销明细-日',brand:'演示品牌丙',notBefore});
 assert.equal(result.query_proof.kind,'source_tab');assert.equal(result.row_count,2);
 assert.equal(result.query_proof.query_execution,'fresh_native');
 assert.equal(result.query_proof.observed_request_started_at,result.query_proof.query_started_at);
 assert.equal(getSeen(),undefined);
 await assert.rejects(()=>api.capture('fixture-widget',{}, {kind:'source_tab',tab:'会员特价菜核销明细-日',brand:'演示品牌乙',notBefore}),/source_tab_query_scope_unverified/);
});
test('preserve query scope and decimal value; strip transport headers',async()=>{
 const {api,params,getSeen}=fixture();const result=await api.capture('fixture-widget',{total:2});
 assert.equal(result.rows[0][0].v,'1.00000000000000001');
 const request=getSeen();assert.equal(request.headers.cookie,undefined);assert.equal(request.headers[':authority'],undefined);
 const sent=JSON.parse(new URLSearchParams(request.body).get('params'));
 assert.equal(sent.pollKey,undefined,'new page query must not reuse the previous page pending key');
 assert.equal(sent.secureParams,params.secureParams);assert.equal(sent.configs[0].datasetGuid,1);assert.equal(sent.configs[0].config.limit,199);
 assert.equal(params.configs[0].config.limit,15);
});
test('never invent an unobserved widget request',async()=>{
 const {api}=fixture();await assert.rejects(()=>api.capture('unknown',{total:2}),/unobserved_widget/);
});
test('report recycling removes responses and pagination from previous document',async()=>{
 const {api}=fixture(false,false,true);await api.reset();
 await assert.rejects(()=>api.capture('fixture-widget',{total:2}),/unobserved_widget/);
 await assert.rejects(()=>api.learnPagination({locator:()=>({count:async()=>0})}),/pagination_example_unavailable/);
});
test('reject table count drift',async()=>{
 const {api}=fixture();await assert.rejects(()=>api.capture('fixture-widget',{total:3}),/visible_total_changed/);
});

test('transport follows returned poll key while preserving query scope',async()=>{
 const {api,requests}=fixture(false,true);
 const result=await api.capture('fixture-widget',{total:2});
 assert.equal(result.row_count,2);assert.equal(requests.length,2);
 const first=JSON.parse(new URLSearchParams(requests[0].body).get('params'));
 const second=JSON.parse(new URLSearchParams(requests[1].body).get('params'));
 assert.equal(first.pollKey,undefined);assert.equal(second.pollKey,'new-current-page-key');
 delete second.pollKey;assert.deepEqual(second,first);
});

// Synthetic clock and transport only; no source credentials, browser, or network.
function staleSourceFixture(t,{brand='演示品牌丙',replay,observeRequest=true,widget='fixture-widget'}={}){
 let now=1000,onRequest,onResponse;const requests=[];
 t.mock.method(Date,'now',()=>now);
 t.mock.method(globalThis,'setTimeout',(callback,ms,...args)=>{now+=ms;queueMicrotask(()=>callback(...args));return 1;});
 const page={on:(event,callback)=>{if(event==='request')onRequest=callback;else onResponse=callback;}};
 const api=attachQuarkCapture(page);
 const params={configs:[{datasetGuid:1,type:'fixture-page',config:{offset:0,limit:15}},
  {type:'condition',config:{value:brand}},{type:'condition',config:{value:{start:'2025-11-06',end:'2026-11-05'}}}]};
 const table=value=>({success:true,data:{hasVisibility:true,value:{
  columns:[{cells:[{props:{label:'fixture',hasPermission:true}}]}],
  page:{count:1,offset:0,limit:15},values:[[{v:value}]]}}});
 const native=table('old-native'),fresh=table('fresh-query');
 const req={url:()=> 'https://quark.alibaba.com/fbi/.json?event_submit_doGetWidgetData=1&_widgetId='+widget,
  method:()=> 'POST',postData:()=>new URLSearchParams({params:JSON.stringify(params)}).toString(),
  timing:()=>({startTime:1}),allHeaders:async()=>({'content-type':'application/x-www-form-urlencoded'}),
  frame:()=>({evaluate:async(_fn,args)=>{requests.push({...args,startedAt:now});return replay?replay(structuredClone(fresh),requests.length):structuredClone(fresh);}})};
 if(observeRequest)onRequest(req);
 onResponse({request:()=>req,json:async()=>structuredClone(native)});
 now=1500;
 return {api,requests,params,expected:{kind:'source_tab',tab:'会员特价菜核销明细-月',brand:'演示品牌丙',notBefore:1400},now:()=>now};
}

test('stale source-tab native response is a template only: immediately execute a new query and use its values/time',async t=>{
 const f=staleSourceFixture(t),result=await f.api.capture('fixture-widget',{},f.expected);
 assert.equal(f.requests.length,1);assert.equal(result.rows[0][0].v,'fresh-query');
 assert.equal(f.requests[0].startedAt,1500,'do not spend 30 seconds waiting for a native request that may stay cached');
 assert.equal(Date.parse(result.query_proof.query_started_at),f.requests[0].startedAt);
 assert.equal(result.query_proof.query_execution,'replayed_observed_request');
 assert.equal(Date.parse(result.query_proof.observed_request_started_at),1000);
 const sent=JSON.parse(new URLSearchParams(f.requests[0].body).get('params'));
 assert.deepEqual(sent.configs.filter(c=>c.type==='condition'),f.params.configs.filter(c=>c.type==='condition'));
 assert.equal(f.requests[0].url,'https://quark.alibaba.com/fbi/.json?event_submit_doGetWidgetData=1&_widgetId=fixture-widget');
});

for(const bad of ['wrong_brand','missing_observed_time','invalid_boundary']){
 test('stale source-tab template rejects '+bad+' before sending a query',async t=>{
  const f=staleSourceFixture(t,{brand:bad==='wrong_brand'?'演示品牌乙':'演示品牌丙',observeRequest:bad!=='missing_observed_time'});
  if(bad==='invalid_boundary')f.expected.notBefore=NaN;
  await assert.rejects(()=>f.api.capture('fixture-widget',{},f.expected));
  assert.equal(f.requests.length,0);
 });
}

for(const bad of ['failed','visibility','column_permission','pagination','timeout','pending_timeout']){
 test('fresh source-tab replay rejects '+bad+' instead of accepting old values or zero rows',async t=>{
  const f=staleSourceFixture(t,{replay:body=>{
   if(bad==='failed')body.success=false;
   if(bad==='visibility')body.data.hasVisibility=false;
   if(bad==='column_permission')body.data.value.columns[0].cells[0].props.hasPermission=false;
   if(bad==='pagination')body.data.value.page.count=-1;
   if(bad==='timeout')throw Object.assign(Error('synthetic_timeout'),{name:'TimeoutError'});
   if(bad==='pending_timeout')return {success:true,data:{hasVisibility:true,pollKey:'synthetic-pending'}};
   return body;
  }});
  await assert.rejects(()=>f.api.capture('fixture-widget',{},f.expected));
  assert.ok(f.requests.length>=1,'must validate the actual new response, not merely reject its old template');
  if(bad==='pending_timeout')assert.ok(f.requests.length>1,'pending responses must be polled, then fail closed');
 });
}

test('fresh source-tab replay follows pending response to new successful values',async t=>{
 const f=staleSourceFixture(t,{replay:(body,n)=>n===1?{success:true,data:{hasVisibility:true,pollKey:'synthetic-pending'}}:body});
 const result=await f.api.capture('fixture-widget',{},f.expected);
 assert.equal(result.rows[0][0].v,'fresh-query');assert.equal(f.requests.length,2);
 assert.equal(Date.parse(result.query_proof.query_started_at),1500);
 assert.equal(JSON.parse(new URLSearchParams(f.requests[1].body).get('params')).pollKey,'synthetic-pending');
});

test('precision marketing still rejects an old native request and must not use source-tab replay',async t=>{
 const f=staleSourceFixture(t);
 await assert.rejects(()=>f.api.capture('fixture-widget',{},
  {notBefore:1400,brand:'演示品牌丙',range:{start:'2025-11-06',end:'2026-11-05'}}),/precision_query_scope_unverified/);
 assert.equal(f.requests.length,0);
});

test('category capture always performs a new query on the verified overview card, even with a fresh native response',async t=>{
 const f=staleSourceFixture(t,{widget:'8qit0gjm'});
 const result=await f.api.capture('8qit0gjm',{}, {kind:'source_category',cardId:'8qit0gjm',brand:'演示品牌丙',notBefore:900});
 assert.equal(f.requests.length,1);assert.equal(result.rows[0][0].v,'fresh-query');
 assert.equal(result.query_proof.kind,'source_category');assert.equal(result.query_proof.card_id,'8qit0gjm');
 assert.equal(result.query_proof.query_execution,'replayed_observed_request');
 assert.equal(Date.parse(result.query_proof.query_started_at),1500);
 assert.equal(Date.parse(result.query_proof.observed_request_started_at),1000);
});
for(const bad of ['wrong_brand','wrong_card','failed','visibility','pending_timeout']){
 test('category transport rejects '+bad+' without falling back to native data',async t=>{
  const f=staleSourceFixture(t,{widget:'8qit0gjm',brand:bad==='wrong_brand'?'演示品牌乙':'演示品牌丙',replay:body=>{
   if(bad==='failed')body.success=false;
   if(bad==='visibility')body.data.hasVisibility=false;
   if(bad==='pending_timeout')return {success:true,data:{hasVisibility:true,pollKey:'synthetic-pending'}};
   return body;
  }});
  await assert.rejects(()=>f.api.capture('8qit0gjm',{},
   {kind:'source_category',cardId:bad==='wrong_card'?'unverified':'8qit0gjm',brand:'演示品牌丙',notBefore:1400}));
  assert.equal(f.requests.length===0,bad==='wrong_brand'||bad==='wrong_card');
 });
}
