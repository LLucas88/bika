// Synthetic structural cases, not evidence of real source data.
import test from 'node:test';
import assert from 'node:assert/strict';
import {mergeChunks} from '../cloud_chunks.mjs';
import {verifyPrecisionQuery} from '../precision_marketing.mjs';
const contract=[{section:'fixture',tab:'fixture',title:'fixture',headers:['fixture']}];
const chunk=brand=>({schema_version:1,test_only:true,brand_name:brand,datasets:[{...contract[0],status:'complete'}]});
test('explicit brand scope merges only that brand',()=>{
 const out=mergeChunks(contract,[chunk('演示品牌甲')],'2026-11-06T01:00:00Z','演示品牌甲');
 assert.equal(out.brand_name,'演示品牌甲');
 assert.throws(()=>mergeChunks(contract,[chunk('演示品牌丙')],'2026-11-06T01:00:00Z','演示品牌甲'));
 assert.throws(()=>mergeChunks(contract,[chunk('unknown')],'2026-11-06T01:00:00Z','unknown'));
});
test('precision proof follows explicit authorized brand and rejects a foreign filter',()=>{
 const expected={brand:'演示品牌甲',notBefore:10,range:{start:'2025-11-06',end:'2026-11-05'}};
 const params={configs:[{type:'condition',config:{value:'演示品牌甲'}},{type:'condition',config:{value:expected.range}}]};
 const body={success:true,data:{hasVisibility:true}};
 assert.equal(verifyPrecisionQuery(params,body,expected,20).brand,'演示品牌甲');
 params.configs[0].config.value='演示品牌丙';
 assert.throws(()=>verifyPrecisionQuery(params,body,expected,20));
});
test('observed schema variant is one table, never an extra table or arbitrary schema',()=>{
 const c=[{...contract[0],source_variants:[{title:'observed',headers:['new']}]}];
 const ch=chunk('演示品牌甲');ch.datasets[0]={...ch.datasets[0],title:'observed',headers:['new']};
 assert.equal(mergeChunks(c,[ch],'2026-11-06T01:00:00Z','演示品牌甲').datasets.length,1);
 assert.throws(()=>mergeChunks(c,[ch,chunk('演示品牌甲')],'2026-11-06T01:00:00Z','演示品牌甲'));
 ch.datasets[0].headers=['unverified'];assert.throws(()=>mergeChunks(c,[ch],'2026-11-06T01:00:00Z','演示品牌甲'));
});
