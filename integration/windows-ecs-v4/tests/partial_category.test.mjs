import test from 'node:test';import assert from 'node:assert/strict';
import fs from 'node:fs';
import {missingForTab,approvedUnavailable,keepAvailableCards} from '../partial_category.mjs';
import {mergeChunks} from '../cloud_chunks.mjs';
const contract=JSON.parse(fs.readFileSync(new URL('../quark-all-contract.json',import.meta.url))).tables;
test('missing category only authorizes five exact tables for Xia',()=>{
 const missing=contract.flatMap(t=>missingForTab('演示品牌乙',t.section,t.tab));
 assert.equal(new Set(missing.map(x=>JSON.stringify(x))).size,5);
 for(const d of missing){assert(approvedUnavailable(d,'演示品牌乙'));assert(!approvedUnavailable(d,'演示品牌丙'));assert(!('rows' in d));assert(!approvedUnavailable({...d,rows:[]},'演示品牌乙'));}
 assert.equal(missingForTab('演示品牌丙','TRUST1.0诊断','品类人群运营效率').length,0);
});
test('brand timeslot card is retained',()=>assert.deepEqual(keepAvailableCards([{id:'d3rs2bvf'},{id:'mmem66hkk_hfjbfq'}],'演示品牌乙'),[{id:'mmem66hkk_hfjbfq'}]));
test('merge permits approved missing without masking arbitrary errors',()=>{
 const t=contract.filter(t=>t.sheet_name==='T1-品类人群运营效率'),d=missingForTab('演示品牌乙',t[0].section,t[0].tab);
 const p={schema_version:1,test_only:true,brand_name:'演示品牌乙',datasets:d};
 assert.equal(mergeChunks(t,[p],new Date().toISOString(),'演示品牌乙').datasets[0].status,'unavailable');
 assert.throws(()=>mergeChunks(t,[{...p,datasets:[{...d[0],status:'failed'}]}],new Date().toISOString(),'演示品牌乙'));
});

test('empty query only expects available tables and cannot remove brand timeslot',async()=>{
 const {keepAvailableTables}=await import('../partial_category.mjs');
 const contracts=[{sheet_name:'T1-人群时段-品牌维度'},{sheet_name:'T1-人群时段-品类维度'}];
 assert.deepEqual(keepAvailableTables(contracts,'演示品牌乙'),[contracts[0]]);
 assert.deepEqual(keepAvailableTables(contracts,'演示品牌丙'),contracts);
});
