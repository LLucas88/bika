import test from 'node:test';import assert from 'node:assert/strict';
import {failedDataset,approvedFailed,failureFromProgress,reconcileCategory,failedTab} from '../partial_failures.mjs';
import {unavailable} from '../partial_category.mjs';
import fs from 'node:fs';
const tables=JSON.parse(fs.readFileSync(new URL('../quark-all-contract.json',import.meta.url))).tables;
const id='11111111-1111-4111-8111-111111111111',a='2026-11-10T01:00:00Z',b='2026-11-10T01:30:00Z';
test('failed metadata is approved-brands-only, has no rows and requires bounded evidence',()=>{
 const d=failedDataset(tables[0],'SOURCE_TIMEOUT',id,a,b);
 assert(approvedFailed(d,tables[0],'演示品牌乙',b));
 assert(!('rows' in d));assert(approvedFailed(d,tables[0],'演示品牌丙',b));assert(!approvedFailed(d,tables[0],'unknown',b));
 assert(!approvedFailed({...d,rows:[]},tables[0],'演示品牌乙',b));
 assert(!approvedFailed(d,tables[0],'演示品牌乙','2026-11-11T01:30:00Z'));
});
test('authentication and scope errors cannot be partial exports',()=>{
 for(const c of ['LOGIN_REQUIRED','APPROVED_BRAND_NOT_AVAILABLE','LOGIN_OR_REPORT_NOT_READY'])assert.throws(()=>failureFromProgress(c,[]));
 assert.throws(()=>failureFromProgress('COLLECTION_HAS_FAILED_TABS',[{event:'tab_retry_pending',error_code:'EMPTY_QUERY_SCOPE_UNVERIFIED'}]));
 assert.equal(failureFromProgress('COLLECTION_HAS_FAILED_TABS',[{event:'tab_retry_pending',error_code:'EMPTY_QUERY_DATE_UNVERIFIED'}]),'EMPTY_QUERY_DATE_UNVERIFIED');
});
test('missing overview does not claim freshly verified missing category',()=>{
 const t=tables.find(t=>t.sheet_name==='T1-品类人群运营效率');
 const d=reconcileCategory([unavailable(t)],tables,id,a,b)[0];
 assert.equal(d.reason_code,'SOURCE_DEPENDENCY_UNAVAILABLE');assert(approvedFailed(d,t,'演示品牌乙',b));
});

test('identical captions retain category headers and table identity',()=>{
 const t=tables.find(t=>t.sheet_name==='T1-人群时段-品类维度');
 const d=reconcileCategory([unavailable(t)],tables,id,a,b)[0];
 assert.deepEqual(d.headers,t.api_headers??t.headers);assert(approvedFailed(d,t,'演示品牌乙',b));
});
test('failed tab keeps category dependency and records brand query failure separately',()=>{
 const ts=tables.filter(t=>t.section==='TRUST1.0诊断'&&t.tab==='人群时段');
 const ds=failedTab(ts,'EMPTY_QUERY_DATE_UNVERIFIED',id,a,b);
 assert.equal(ds.filter(d=>d.reason_code==='SOURCE_CATEGORY_MISSING').length,1);
 assert.equal(ds.filter(d=>d.reason_code==='SOURCE_DATE_UNCONFIRMED').length,1);
 assert.equal(failureFromProgress('COLLECTION_HAS_FAILED_TABS',[{event:'tab_retry_pending',error_code:'EMPTY_QUERY_DATE_UNVERIFIED'},{event:'tab_retry_pending',error_code:'TARGET_CRASHED'}]),'EMPTY_QUERY_DATE_UNVERIFIED');
});
