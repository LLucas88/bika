// Synthetic failure fixtures, never represented as real business evidence.
import test from 'node:test';
import assert from 'node:assert/strict';
import {assembleTable,sourceDateKey,tableHeaders} from '../quark_table.mjs';
test('explicit pivot total permits empty ancestor, ordinary null is rejected',()=>{
 const p=page(0,['2'],1);p.data.value.columns[0].cells.unshift(null);
 assert.throws(()=>assembleTable([p]));
 p.data.value.columns[0].total=true;
 assert.deepEqual(tableHeaders(assembleTable([p]).columns),['总计_fixture']);
});
test('date comparison supports raw midnight without changing original values',()=>{
 assert.equal(sourceDateKey('2025-10-29 00:00:00'),'20251029');
 assert.equal(sourceDateKey('20251029'),'20251029');
 assert.equal(sourceDateKey('2025-10-29 12:34:56'),'');
 assert.equal(sourceDateKey('2026-10-29'),'20261029');
});
const page=(offset,values,count=2)=>({success:true,data:{hasVisibility:true,value:{columns:[{cells:[{props:{label:'fixture',hasPermission:true}}]}],page:{offset,limit:1,count},values:values.map(v=>[{v}])}}});
test('preserves decimal strings and source metadata',()=>{
 const t=assembleTable([page(0,['1.234567890123456789']),page(1,['2'])]);
 assert.equal(t.rows[0][0].v,'1.234567890123456789');assert.equal(t.columns[0].cells[0].props.label,'fixture');
});
test('reject missing page',()=>assert.throws(()=>assembleTable([page(0,['1'])])));
test('reject repeated offset',()=>assert.throws(()=>assembleTable([page(0,['1']),page(0,['1'])])));
test('reject changing count',()=>assert.throws(()=>assembleTable([page(0,['1']),page(1,['2'],3)])));
test('reject denied response',()=>{const p=page(0,['1'],1);p.success=false;assert.throws(()=>assembleTable([p]));});
test('reject changed column',()=>{const p=page(1,['2']);p.data.value.columns[0].cells[0].props.label='other';assert.throws(()=>assembleTable([page(0,['1']),p]));});
test('reject wrong width',()=>{const p=page(0,['1'],1);p.data.value.values[0].push({v:'2'});assert.throws(()=>assembleTable([p]));});
test('reject column permission denial',()=>{const p=page(0,['1'],1);p.data.value.columns[0].cells[0].props.hasPermission=false;assert.throws(()=>assembleTable([p]));});
test('pivot row dimensions are retained before metric cells',()=>{
 const p=page(0,['1.2345'],1);p.data.value.rows=[{cells:[{props:{label:'fixture brand',hasPermission:true},value:'fixture A'}]}];
 const t=assembleTable([p]);assert.equal(t.rows[0][0].v,'fixture A');assert.equal(t.rows[0][1].v,'1.2345');assert.equal(t.columns.length,2);
});
test('reject missing pivot dimension row',()=>{
 const p=page(0,['1'],1);p.data.value.rows=[];assert.throws(()=>assembleTable([p]));
});
test('source grand total is retained separately from pagination count',()=>{
 const p=page(0,['10'],1);
 p.data.value.rows=[{total:true,cells:[null]},{cells:[{props:{label:'brand',hasPermission:true},value:'fixture'}]}];
 p.data.value.values.unshift([{v:'10'}]);
 const t=assembleTable([p]);assert.equal(t.source_total,1);assert.equal(t.row_count,2);
 assert.deepEqual(t.rows[0],[{v:null},{v:'10'}]);assert.deepEqual(t.row_metadata,[{total:true},{total:false}]);
});
