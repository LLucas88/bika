import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {approvedEmptyContract} from '../verified_empty.mjs';
const table=JSON.parse(fs.readFileSync(new URL('../quark-all-contract.json',import.meta.url))).tables.find(t=>t.tab==='货品风向标');
const guids=['mmrixefme_eo0m6n','mmrixej3g_8fz6xw','mmrixdx8q_tsnsfy','__pivotsigma__','mmrixe1ue_o5g8en','mmrixui49_sin05l','mmrixfr97_nbgnr6','mmrixf0km_h8kvqw'];
function fixture(){return [{configs:[{type:'field',datasetGuid:90000004,config:{guids}}]},
 {success:true,data:{hasVisibility:true,value:{columns:[],rows:[],values:[],page:{count:0,offset:0,limit:20}}}},
 {brand:'演示品牌乙',section:'货品洞察',tab:'货品风向标',dateSelection:{status:'already_latest',selectedDate:'202611'}},'mmrixdp46_3hllcb',[table]];}
test('approved zero retains contract fields without fabricating response columns',()=>{
 const x=approvedEmptyContract(...fixture());assert.deepEqual(x.headers,table.headers);
 assert.equal(x.schema_provenance.source_headers_returned,false);assert.equal(x.proof.dataset_id,90000004);
});
for(const change of ['brand','table','widget','fields','dataset','nonzero','permission','missing','date','limit','summary','contract'])test('reject empty fallback '+change,()=>{
 const f=fixture();f[0]=structuredClone(f[0]);f[1]=structuredClone(f[1]);f[2]=structuredClone(f[2]);
 if(change==='brand')f[2].brand='演示品牌甲';if(change==='table')f[2].tab='其他';if(change==='widget')f[3]='other';
 if(change==='fields')f[0].configs[0].config.guids.pop();if(change==='dataset')f[0].configs[0].datasetGuid=1;
 if(change==='nonzero')f[1].data.value.values=[[{v:1}]];if(change==='permission')f[1].data.hasVisibility=false;
 if(change==='missing')delete f[1].data.value.columns;if(change==='date')f[2].dateSelection.selectedDate='unknown';
 if(change==='limit')f[1].data.value.page.limit=0;if(change==='summary')f[1].data.value.summaries=[[{v:1}]];
 if(change==='contract'){f[4]=structuredClone(f[4]);f[4][0].headers[0]='changed';}
 assert.throws(()=>approvedEmptyContract(...f));
});
