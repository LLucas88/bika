import test from 'node:test';
import assert from 'node:assert/strict';
import {verifyEmptyQuery} from '../verified_empty.mjs';
const expected={brand:'演示品牌乙',notBefore:100,dateSelection:null};
const params=()=>({configs:[{type:'condition',config:{value:'演示品牌乙'}}]});
const body=()=>({success:true,data:{hasVisibility:true,value:{page:{count:0,offset:0,limit:10}}}});
test('successful scoped zero uses explicit source default date mode',()=>{
 assert.equal(verifyEmptyQuery(params(),body(),expected,110).date_mode,'source_report_default');
});
for(const key of ['denied','failed','poll','nonzero','foreign','stale','unconfirmed_date'])test('empty rejects '+key,()=>{
 const p=params(),b=body(),e={...expected};let at=110;
 if(key==='denied')b.data.hasVisibility=false;
 if(key==='failed')b.success=false;
 if(key==='poll')b.data.pollKey='pending';
 if(key==='nonzero')b.data.value.page.count=1;
 if(key==='foreign')p.configs[0].config.value='演示品牌丙';
 if(key==='stale')at=90;
 if(key==='unconfirmed_date')e.dateSelection={status:'selected',selectedDate:'20261105'};
 assert.throws(()=>verifyEmptyQuery(p,b,e,at));
});
test('explicit date selection must match the actual query condition',()=>{
 const p=params();p.configs.push({type:'condition',config:{value:'20261105'}});
 assert.equal(verifyEmptyQuery(p,body(),{...expected,dateSelection:{status:'selected',selectedDate:'20261105'}},110).selected_date,'20261105');
});
test('already latest still verifies the exact source month',()=>{
 const p=params();p.configs.push({type:'condition',config:{value:'202611'}});
 const e={...expected,dateSelection:{status:'already_latest',selectedDate:'202611'}};
 assert.equal(verifyEmptyQuery(p,body(),e,110).selected_date,'202611');
 assert.throws(()=>verifyEmptyQuery(p,body(),{...e,dateSelection:{...e.dateSelection,selectedDate:'202610'}},110));
});
