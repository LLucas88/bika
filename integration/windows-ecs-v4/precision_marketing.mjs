// Current source contract, approved 2026-11-06. Empty is a result, not a skipped table.
import fs from 'node:fs/promises';
import {assertSourceBrand} from './source_brands.mjs';

export function couponRange(now=new Date()){
 const p=Object.fromEntries(new Intl.DateTimeFormat('en-US',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now).map(x=>[x.type,x.value]));
 const end=Date.UTC(+p.year,+p.month-1,+p.day)-86400000;
 const iso=t=>new Date(t).toISOString().slice(0,10);
 return {start:iso(end-364*86400000),end:iso(end)};
}

export function verifyPrecisionQuery(params,body,expected,startedAt){
 assertSourceBrand(expected.brand);
 const conditions=params.configs?.filter(c=>c.type==='condition')??[];
 const brands=conditions.filter(c=>c.config?.value===expected.brand);
 const dates=conditions.filter(c=>c.config?.value?.start&&c.config?.value?.end);
 if(brands.length!==1||dates.length!==1||
    dates[0].config.value.start!==expected.range.start||dates[0].config.value.end!==expected.range.end||
    body.success!==true||body.data?.hasVisibility!==true||!Number.isFinite(startedAt)||startedAt<expected.notBefore)
  throw Error('precision_query_scope_unverified_'+JSON.stringify({brand:brands.length,date:dates.length,
   start:dates[0]?.config.value.start===expected.range.start,end:dates[0]?.config.value.end===expected.range.end,
   success:body.success===true,visible:body.data?.hasVisibility===true,fresh:startedAt>=expected.notBefore}));
 return {version:1,brand:expected.brand,filter_header:'发券日期',date_start:expected.range.start,date_end:expected.range.end,
  source_response_success:true,source_visibility:true,query_started_at:new Date(startedAt).toISOString()};
}

export async function capturePrecisionMarketing({page,reportFrame,section,apiCapture,brand='演示品牌丙'}){
 assertSourceBrand(brand);
 const parent=reportFrame.locator('[id="'+section.id+'"]');
 await parent.scrollIntoViewIfNeeded();
 const tab=parent.locator('.quark-tab-item-wrap').filter({hasText:/^\s*精准营销\s*$/});
 if(await tab.count()!==1)throw Error('precision_tab_ambiguous');
 await tab.click();
 const cards=parent.locator('.quark-tabs-tab-pane-active .fbi-card-container');
 const deadline=Date.now()+30000;let filter;
 while(Date.now()<deadline){
  if(await cards.count()===1)await cards.first().scrollIntoViewIfNeeded();
  const filters=parent.locator('.fbi-filter-container');
  const indices=await filters.evaluateAll(ns=>ns.map((n,i)=>({i,ok:n.querySelector('.fbi-filter-header')?.innerText?.trim()==='发券日期'&&!!n.closest('.quark-tabs-tab-pane-active')&&n.querySelectorAll('input').length===2})).filter(x=>x.ok).map(x=>x.i));
  if(indices.length===1){filter=filters.nth(indices[0]);break;}
  if(indices.length>1)throw Error('precision_date_ambiguous');
  await page.waitForTimeout(250);
 }
 if(!filter||await cards.count()!==1)throw Error('precision_controls_not_ready');
 const cardId=await cards.first().getAttribute('id');
 const range=couponRange(),desired=[range.start,range.end].map(v=>v.replaceAll('-',''));
 const initial=await filter.locator('input').evaluateAll(ns=>ns.map(n=>n.value));
 await filter.locator('.ant-calendar-range-picker-input').first().click();
 if(JSON.stringify(initial)===JSON.stringify(desired)){
  // Selecting an unchanged preset may emit no request. A native temporary
  // selection forces a fresh query; only the final 365-day result is captured.
  await reportFrame.getByText('过去30天',{exact:true}).filter({visible:true}).click();
  await filter.locator('.ant-calendar-range-picker-input').first().click();
 }
 const preset=reportFrame.getByText('过去365天',{exact:true}).filter({visible:true});
 await preset.waitFor({state:'visible',timeout:10000});
 const notBefore=Date.now();
 await preset.click();
 const actual=await filter.locator('input').evaluateAll(ns=>ns.map(n=>n.value));
 if(JSON.stringify(actual)!==JSON.stringify(desired))throw Error('precision_date_range_unverified');
 const raw=await apiCapture(cardId,{}, {notBefore,brand,range});
 const contract=JSON.parse(await fs.readFile(new URL('./quark-all-contract.json',import.meta.url),'utf8')).tables.find(t=>t.section===section.name&&t.tab==='精准营销');
 if(JSON.stringify(raw.headers)!==JSON.stringify(contract.api_headers??contract.headers))throw Error('precision_schema_changed');
 return {section:section.name,tab:'精准营销',cardId,title:'精准营销',headers:raw.headers,
  rows:raw.rows.map(r=>r.map(c=>c.v)),total:raw.row_count,status:'complete',failureReason:'',
  filters:[{header:'发券日期',value:actual.join('~')}],
  latestDateSelection:{status:'selected',selectedDate:actual.join('~'),label:'精准营销发券日期（2026-11-05授权变更，原为活动开始日期）',mode:'preset_range',presetText:'过去365天',reason:''},
  sourceColumns:raw.columns,rowMetadata:raw.row_metadata,sourceTotal:raw.source_total,
  precision:'source_unchanged',extractionMethod:'quark_api',source_schema_version:2,source_empty:raw.row_count===0,source_query_proof:raw.query_proof};
}
