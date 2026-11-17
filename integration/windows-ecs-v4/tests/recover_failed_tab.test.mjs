import test from 'node:test';import assert from 'node:assert/strict';
import {recoverFailedTab} from '../cloud_chunks.mjs';
const t=(title)=>({section:'fixture-section',tab:'fixture-tab',title,headers:['品牌名'],sheet_name:title});
const contract=[t('A'),t('B')],start='2026-11-16T01:00:00Z',end='2026-11-16T01:10:00Z',id='11111111-1111-4111-8111-111111111111';
const complete={...t('A'),status:'complete',rows:[['演示品牌丙']],failureReason:''};
const cp={brand:'演示品牌丙',startedAt:'2026-11-16T01:01:00Z',datasets:[complete]};
test('a valid table survives a different table failure in the same tab',()=>{
 const ds=recoverFailedTab(contract,cp,'演示品牌丙','SOURCE_QUERY_PERMISSION_DENIED',id,start,end);
 assert.equal(ds[0],complete);assert.equal(ds[1].status,'unavailable');assert.equal(ds[1].reason_code,'SOURCE_QUERY_FAILED');assert(!('rows'in ds[1]));
});
test('foreign, stale, duplicated or unverified checkpoint is fatal',()=>{
 for(const bad of [null,{...cp,brand:'演示品牌甲'},{...cp,startedAt:'2026-11-15T01:00:00Z'},{...cp,datasets:[complete,complete]},{...cp,datasets:[{...complete,failureReason:'failed'}]}])
 assert.throws(()=>recoverFailedTab(contract,bad,'演示品牌丙','SOURCE_TIMEOUT',id,start,end));
});
test('authentication failure cannot yield partial tables',()=>{
 assert.throws(()=>recoverFailedTab(contract,cp,'演示品牌丙','LOGIN_REQUIRED',id,start,end));
});

test('failed placeholder with no verified headers remains unavailable',()=>{
 const bad={section:'fixture-section',tab:'fixture-tab',title:'missing',headers:[],status:'no-table'};
 const ds=recoverFailedTab(contract,{...cp,datasets:[complete,bad]},'演示品牌丙','SOURCE_TIMEOUT',id,start,end);
 assert.equal(ds[0],complete);assert.equal(ds[1].status,'unavailable');
});

test('known report with unverified headers is missing, never retained as valid data',()=>{const ds=recoverFailedTab(contract,{...cp,datasets:[{...complete,headers:[],rows:[]}]},'演示品牌丙','SOURCE_SCHEMA_MISMATCH',id,start,end);assert.equal(ds[0].status,'unavailable');assert(!('rows' in ds[0]));assert.equal(ds[0].failure_evidence.error_code,'SOURCE_SCHEMA_MISMATCH');});

test('schema recovery still rejects unknown report and duplicate claims',()=>{for(const datasets of [[{...complete,title:'unknown',headers:[]}],[{...complete,headers:[]},complete],[{...complete,tab:'foreign',headers:[]}]])assert.throws(()=>recoverFailedTab(contract,{...cp,datasets},'演示品牌丙','SOURCE_SCHEMA_MISMATCH',id,start,end));});
