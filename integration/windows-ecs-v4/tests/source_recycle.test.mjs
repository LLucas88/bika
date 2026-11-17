import test from 'node:test';
import assert from 'node:assert/strict';
import {shouldRecycleReport,assertRecycledScope,adaptCompetitorRecycle} from '../source_recycle.mjs';
test('refresh at two completed competitors, never discard or skip one',()=>{
 assert.deepEqual(Array.from({length:17},(_,i)=>i).filter(shouldRecycleReport),[2,4,6,8,10,12,14,16]);
 assert.throws(()=>shouldRecycleReport(-1));
});
test('same ordered source scope and date accepted; missing or changed rejected',()=>{
 const date={status:'selected',selectedDate:'20261105',mode:'latest'};
 assertRecycledScope(['a','b'],['a','b'],date,{...date});
 for(const scope of [[],['a'],['b','a'],['a','c']])assert.throws(()=>assertRecycledScope(['a','b'],scope,date,date),/scope_changed/);
 assert.throws(()=>assertRecycledScope(['a'],['a'],date,{...date,selectedDate:'20261106'}),/date_changed/);
});
test('only exact original competitor loop is adapted, Windows endings supported',()=>{
 const original="      const competitorFilter = await findActiveFilter(section, '竞对品牌', 'select');\n      for (const competitor of competitors) {\n        ORIGINAL_CAPTURE();\n      }";
 for(const source of [original,original.replaceAll('\n','\r\n')]){
  const result=adaptCompetitorRecycle(source);
  assert(result.includes('let competitorFilter'));assert(result.includes('await config.recycleReport()'));
  assert(result.includes('assertRecycledScope('));assert(result.includes('ORIGINAL_CAPTURE();'));
  assert.throws(()=>adaptCompetitorRecycle(result),/anchor_changed/);
 }
 assert.throws(()=>adaptCompetitorRecycle('changed source'),/anchor_changed/);
});

test('selected and already-latest describe the same verified date',()=>{
 const a={status:'already_latest',selectedDate:'20261031',mode:'latest_select'};
 assert.doesNotThrow(()=>assertRecycledScope(['a'],['a'],a,{...a,status:'selected'}));
 for(const b of [{...a,status:'failed'},{...a,selectedDate:''},{...a,mode:'other'}])
  assert.throws(()=>assertRecycledScope(['a'],['a'],a,b));
});
