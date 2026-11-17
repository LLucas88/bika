import {assertSourceBrand} from './source_brands.mjs';
const dateKey=v=>typeof v==='string'?v.replace(/[-/\s]/g,''):
 v?.start&&v?.end?dateKey(v.start)+'~'+dateKey(v.end):'';
export function approvedEmptyContract(params,body,expected,widget,contract){
 const headers=['用户类型_品牌名','用户类型_商品名',...['会员','新客','老客'].flatMap(group=>['单商品平均用户实付','单商品平均平补','单商品平均商补','订单量'].map(label=>group+'_'+label))];
 const guids=['mmrixefme_eo0m6n','mmrixej3g_8fz6xw','mmrixdx8q_tsnsfy','__pivotsigma__','mmrixe1ue_o5g8en','mmrixui49_sin05l','mmrixfr97_nbgnr6','mmrixf0km_h8kvqw'];
 const fields=params.configs?.filter(c=>c.type==='field')??[],v=body.data?.value,date=expected.dateSelection;
 if(expected.brand!=='演示品牌乙'||expected.section!=='货品洞察'||expected.tab!=='货品风向标'||widget!=='mmrixdp46_3hllcb'||
    fields.length!==1||fields[0].datasetGuid!==90000004||JSON.stringify(fields[0].config?.guids)!==JSON.stringify(guids)||
    body.success!==true||body.data?.hasVisibility!==true||body.data?.pollKey||v?.page?.count!==0||v?.page?.offset!==0||
    !Number.isSafeInteger(v?.page?.limit)||v.page.limit<=0||!(v.summaries===undefined||Array.isArray(v.summaries)&&v.summaries.length===0)||
    !['columns','rows','values'].every(k=>Array.isArray(v?.[k])&&v[k].length===0)||
    !date||!['selected','already_latest'].includes(date.status)||!/^\d{4}(0[1-9]|1[0-2])$/.test(date.selectedDate)||
    contract.length!==1||contract[0].sheet_name!=='货品-货品风向标-TOP50货品经营MTD'||JSON.stringify(contract[0].headers)!==JSON.stringify(headers))
   throw Error('empty_contract_fallback_not_approved');
 return {headers:contract[0].headers,schema_provenance:{kind:'verified_report_contract',contract_id:'wind-14-20261106',
   source_headers_returned:false,notice:'字段来自已核验报表结构，本次源响应未返回表头'},
   proof:{widget_id:widget,dataset_id:90000004,field_guids:guids}};
}
export function verifyEmptyQuery(params,body,expected,startedAt){
 assertSourceBrand(expected.brand);
 const conditions=params.configs?.filter(c=>c.type==='condition')??[];
 if(conditions.filter(c=>c.config?.value===expected.brand).length!==1||
    body.success!==true||body.data?.hasVisibility!==true||body.data?.pollKey||
    body.data?.value?.page?.count!==0||body.data?.value?.page?.offset!==0||
    !Number.isFinite(startedAt)||startedAt<expected.notBefore)throw Error('empty_query_scope_unverified');
 const date=expected.dateSelection;
 if(date&&(!['selected','already_latest'].includes(date.status)||!date.selectedDate||!conditions.some(c=>dateKey(c.config?.value)===dateKey(date.selectedDate))))throw Error('empty_query_date_unverified');
 return {version:1,brand:expected.brand,source_response_success:true,source_visibility:true,source_count:0,
  query_started_at:new Date(startedAt).toISOString(),date_mode:date?'explicit_selection':'source_report_default',
  selected_date:date?.selectedDate??null};
}

export function adaptVerifiedEmpty(text){
 const anchor="    if (!leafIds.length && !(section.name === 'TRUST1.0诊断' && tabName === '竞对运营效率')) {";
 if(text.split(anchor).length!==2)throw Error('empty_capture_anchor_changed');
 return text.replace(anchor,anchor+`
      if(config.apiEmptyCapture && queryEmpty && !loading && !tableState.queryFailed){
        const verified=await config.apiEmptyCapture({cards:activeCards,section:section.name,tab:tabName,
          brand:checkpoint.brand,dateSelection:latestDateSelection,filters});
        checkpoint.datasets=checkpoint.datasets.filter(d=>!(d.section===section.name&&d.tab===tabName&&d.status!=='unavailable'));
        checkpoint.datasets.push(...verified);await saveCheckpoint();return verified;
      }
 `);
}
