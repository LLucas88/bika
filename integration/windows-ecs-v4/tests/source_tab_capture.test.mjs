import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {captureVerifiedSourceTab,verifySourceTabQuery} from '../source_tab_capture.mjs';

const section={id:'mmejmdqgi_1tk38k',name:'会员营销活动'};
const day='会员特价菜核销明细-日',month='会员特价菜核销明细-月';
const giftDay='开卡礼核销明细-日',giftMonth='开卡礼核销明细-月';
const ids={[day]:'mmo2i4d3h_b8fnsm',[month]:'mmejmemb9_csk977',[giftDay]:'mmo2i9nf1_vvw1x0',[giftMonth]:'mmfc0rlyb_h5pqyn'};
const expected={kind:'source_tab',brand:'演示品牌乙',tab:day,notBefore:1000};
const params=()=>({configs:[{type:'condition',config:{value:'演示品牌乙'}}]});
const body=()=>({success:true,data:{hasVisibility:true,value:{page:{count:1,offset:0,limit:199}}}});

test('source-tab proof binds approved brand, tab and fresh successful visible response',()=>{
 const proof=verifySourceTabQuery(params(),body(),expected,1001);
 assert.equal(proof.brand,'演示品牌乙');
 assert.equal(proof.tab,day);
 assert.equal(proof.query_started_at,'1970-01-01T00:00:01.001Z');
 assert.equal(proof.date_mode,'source_report_default');
 assert.equal(proof.selected_date,null);
});
for(const bad of ['wrong_brand','duplicate_brand','conflicting_brand','missing_conditions','failed','visibility','pending','old','missing_not_before','nan_start','unknown_tab','wrong_kind']){
 test('source-tab proof rejects '+bad,()=>{
  const p=params(),b=body(),e={...expected};let at=1001;
  if(bad==='wrong_brand')p.configs[0].config.value='演示品牌丙';
  if(bad==='duplicate_brand')p.configs.push(structuredClone(p.configs[0]));
  if(bad==='conflicting_brand')p.configs.push({type:'condition',config:{value:'演示品牌丙'}});
  if(bad==='missing_conditions')delete p.configs;
  if(bad==='failed')b.success=false;
  if(bad==='visibility')b.data.hasVisibility=false;
  if(bad==='pending')b.data.pollKey='unit-test-pending';
  if(bad==='old')at=999;
  if(bad==='missing_not_before')delete e.notBefore;
  if(bad==='nan_start')at=NaN;
  if(bad==='unknown_tab')e.tab='未核验页签';
  if(bad==='wrong_kind')e.kind='precision';
  assert.throws(()=>verifySourceTabQuery(p,b,e,at),/source_tab_query_scope_unverified/);
 });
}

const contracts=JSON.parse(await fs.readFile(new URL('../quark-all-contract.json',import.meta.url),'utf8')).tables;
function harness(target=day,{selected=target,empty=false,mutateRaw=()=>{}}={}){
 const events=[];let current=selected;
 const parent={
  count:async()=>1,scrollIntoViewIfNeeded:async()=>{},
  locator:selector=>selector.startsWith('[id=')?{count:async()=>1,scrollIntoViewIfNeeded:async()=>events.push('wake:'+ids[target])}:({filter:({hasText})=>{
   const name=Object.keys(ids).find(t=>hasText.test(t));
   return {count:async()=>name?1:0,click:async()=>{events.push('click:'+name);current=name;}};
  }}),
  evaluate:async(_fn,arg)=>({matches:1,selected:current===arg.tabName,active_card_ids:[ids[current]]}),
 };
 const apiCapture=async(card,visible,e)=>{
  events.push('capture:'+card);
  assert.deepEqual(visible,{});
  assert.equal(e.kind,'source_tab');assert.equal(e.tab,target);assert.equal(e.brand,'演示品牌乙');
  assert.ok(Number.isFinite(e.notBefore));assert.equal(current,target);assert.equal(card,ids[target]);
  const contract=contracts.find(t=>t.section===section.name&&t.tab===target);
  // Synthetic unit fixture only: precision preservation is checked without claiming source data.
  const row=contract.headers.map((_,i)=>({v:i===0?95.740741:null,fmt:'0.00'}));
  const query_proof=verifySourceTabQuery(params(),body(),e,Date.now());
  const raw={headers:[...contract.headers],rows:empty?[]:[row],columns:contract.headers.map(h=>({label:h})),row_metadata:empty?[]:[{total:false}],source_total:empty?0:1,row_count:empty?0:1,query_proof};
  mutateRaw(raw);return raw;
 };
 return {events,args:{page:{waitForTimeout:async()=>{}},reportFrame:{locator:()=>parent},section,tabName:target,apiCapture,brand:'演示品牌乙'}};
}
test('selected daily tab is switched away before fresh click; exact card and raw precision are retained',async()=>{
 const h=harness();const result=await captureVerifiedSourceTab(h.args);
 assert.deepEqual(h.events,['click:'+month,'click:'+day,'wake:'+ids[day],'capture:'+ids[day]]);
 assert.equal(result.rows[0][0],95.740741);assert.equal(result.precision,'source_unchanged');
 assert.equal(result.cardId,ids[day]);assert.equal(result.latestDateSelection,null);
 assert.deepEqual(result.filters,[]);assert.equal(result.source_query_proof.tab,day);
});
test('unselected monthly tab needs one exact click and retains source metadata',async()=>{
 const h=harness(month,{selected:day});const result=await captureVerifiedSourceTab(h.args);
 assert.deepEqual(h.events,['click:'+month,'wake:'+ids[month],'capture:'+ids[month]]);
 assert.equal(result.sourceTotal,1);assert.equal(result.rowMetadata.length,1);assert.equal(result.source_empty,false);
});
test('a verified zero-row result carries empty proof and never fills old rows',async()=>{
 const h=harness(day,{empty:true});const result=await captureVerifiedSourceTab(h.args);
 assert.deepEqual(result.rows,[]);assert.equal(result.source_empty,true);
 assert.equal(result.empty_query_proof.source_count,0);assert.equal(result.empty_query_proof.date_mode,'source_report_default');
 assert.equal(result.empty_query_proof.brand,'演示品牌乙');assert.equal(result.empty_query_proof.selected_date,null);
});
for(const bad of ['monthly_headers_as_daily','missing_query_proof','old_query_proof','wrong_proof_brand','row_count_mismatch','invalid_empty_total']){
 test('capture rejects '+bad,async()=>{
  const h=harness(day,{empty:bad==='invalid_empty_total',mutateRaw:raw=>{
   if(bad==='monthly_headers_as_daily')raw.headers=contracts.find(t=>t.tab===month).headers;
   if(bad==='missing_query_proof')delete raw.query_proof;
   if(bad==='old_query_proof')raw.query_proof.query_started_at='1970-01-01T00:00:00.000Z';
   if(bad==='wrong_proof_brand')raw.query_proof.brand='演示品牌丙';
   if(bad==='row_count_mismatch')raw.row_count=2;
   if(bad==='invalid_empty_total')raw.source_total=1;
  }});
  await assert.rejects(captureVerifiedSourceTab(h.args),/source_tab_/);
 });
}
test('unrelated tab or section returns null without opening the source page',async()=>{
 assert.equal(await captureVerifiedSourceTab({section,tabName:'精准营销'}),null);
 assert.equal(await captureVerifiedSourceTab({section:{name:'其他'},tabName:day}),null);
});
for(const [target,opposite] of [[giftDay,giftMonth],[giftMonth,giftDay],[month,day]]){
 test('selected '+target+' resets using only its explicit opposite tab',async()=>{
  const h=harness(target);const result=await captureVerifiedSourceTab(h.args);
  assert.notEqual(result,null);
  assert.deepEqual(h.events,['click:'+opposite,'click:'+target,'wake:'+ids[target],'capture:'+ids[target]]);
  assert.equal(result.cardId,ids[target]);assert.equal(result.source_query_proof.tab,target);
  assert.deepEqual(result.headers,contracts.find(t=>t.tab===target).headers);
 });
}
test('gift daily rejects the member monthly schema instead of relabeling it',async()=>{
 const h=harness(giftDay,{mutateRaw:raw=>{raw.headers=contracts.find(t=>t.tab===month).headers;}});
 await assert.rejects(captureVerifiedSourceTab(h.args),/source_tab_schema_changed/);
});
test('gift monthly verified empty result retains source default and no old rows',async()=>{
 const h=harness(giftMonth,{empty:true});const result=await captureVerifiedSourceTab(h.args);
 assert.notEqual(result,null);assert.deepEqual(result.rows,[]);
 assert.equal(result.empty_query_proof.source_count,0);assert.equal(result.latestDateSelection,null);
});
test('precision marketing remains outside this query-proof contract',()=>{
 assert.throws(()=>verifySourceTabQuery(params(),body(),{...expected,tab:'精准营销'},1001),/source_tab_query_scope_unverified/);
});
