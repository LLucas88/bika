import test from 'node:test';import assert from 'node:assert/strict';
import {couponRange,verifyPrecisionQuery} from '../precision_marketing.mjs';
test('coupon range uses Beijing day and includes exactly 365 days',()=>{
 assert.deepEqual(couponRange(new Date('2026-11-05T16:00:00Z')),{start:'2025-11-06',end:'2026-11-05'});
 assert.deepEqual(couponRange(new Date('2026-11-05T15:59:59Z')),{start:'2025-11-05',end:'2026-11-04'});
});
const expected={brand:'演示品牌丙',range:{start:'2025-11-06',end:'2026-11-05'},notBefore:1000};
const params=()=>({configs:[{type:'condition',config:{value:'演示品牌丙'}},{type:'condition',config:{value:{...expected.range}}}]});
const body=()=>({success:true,data:{hasVisibility:true}});
test('query proof requires actual observed brand, range, successful visible response',()=>{
 assert.equal(verifyPrecisionQuery(params(),body(),expected,1001).filter_header,'发券日期');
});
for(const bad of ['brand','range','old_request','visibility','failed','duplicate_date'])test('reject unverified precision query '+bad,()=>{
 const p=params(),b=body();let started=1001;
 if(bad==='brand')p.configs[0].config.value='other';
 if(bad==='range')p.configs[1].config.value.start='2026-10-01';
 if(bad==='old_request')started=999;
 if(bad==='visibility')b.data.hasVisibility=false;
 if(bad==='failed')b.success=false;
 if(bad==='duplicate_date')p.configs.push(p.configs[1]);
 assert.throws(()=>verifyPrecisionQuery(p,b,expected,started),/scope_unverified/);
});
