// Four source-observed cards only. Query their API response without waiting for
// the browser to render all table rows; every other table keeps its existing path.
import fs from 'node:fs/promises';
import {assertSourceBrand,sourceBrands} from './source_brands.mjs';

const sectionName='会员营销活动';
const cards=Object.freeze({
 '会员特价菜核销明细-日':'mmo2i4d3h_b8fnsm',
 '会员特价菜核销明细-月':'mmejmemb9_csk977',
 '开卡礼核销明细-日':'mmo2i9nf1_vvw1x0',
 '开卡礼核销明细-月':'mmfc0rlyb_h5pqyn',
});
// Both pairs and their card IDs were confirmed on the source DOM, 2026-11-07.
// Do not pick the first non-target tab: it could belong to a different report.
const oppositeTabs=Object.freeze({
 '会员特价菜核销明细-日':'会员特价菜核销明细-月',
 '会员特价菜核销明细-月':'会员特价菜核销明细-日',
 '开卡礼核销明细-日':'开卡礼核销明细-月',
 '开卡礼核销明细-月':'开卡礼核销明细-日',
});
const validTime=value=>Number.isFinite(value)&&value>=0&&value<=8.64e15;

export function verifySourceTabQuery(params,body,expected,startedAt){
 assertSourceBrand(expected?.brand);
 const conditions=Array.isArray(params?.configs)?params.configs.filter(c=>c.type==='condition'):[];
 const matching=conditions.filter(c=>c.config?.value===expected.brand);
 const approved=conditions.filter(c=>sourceBrands.includes(c.config?.value));
 const multiple=conditions.some(c=>Array.isArray(c.config?.value)&&c.config.value.some(v=>sourceBrands.includes(v)));
 if(expected.kind!=='source_tab'||!Object.hasOwn(cards,expected.tab)||matching.length!==1||approved.length!==1||multiple||
    body?.success!==true||body.data?.hasVisibility!==true||body.data?.pollKey||
    !validTime(expected.notBefore)||!validTime(startedAt)||startedAt<expected.notBefore)
  throw Error('source_tab_query_scope_unverified_'+JSON.stringify({kind:expected.kind==='source_tab',tab:Object.hasOwn(cards,expected.tab),
   matching:matching.length,approved:approved.length,multiple,success:body?.success===true,visible:body?.data?.hasVisibility===true,
   pending:!!body?.data?.pollKey,valid_start:validTime(startedAt),valid_boundary:validTime(expected.notBefore),fresh:startedAt>=expected.notBefore}));
 return {version:1,kind:'source_tab',brand:expected.brand,tab:expected.tab,
  source_response_success:true,source_visibility:true,query_started_at:new Date(startedAt).toISOString(),
  date_mode:'source_report_default',selected_date:null};
}

export async function captureVerifiedSourceTab({page,reportFrame,section,tabName,apiCapture,brand}){
 if(section?.name!==sectionName||!Object.hasOwn(cards,tabName))return null;
 assertSourceBrand(brand);
 if(typeof apiCapture!=='function')throw Error('source_tab_api_unavailable');
 const parent=reportFrame.locator('[id="'+section.id+'"]');
 if(await parent.count()!==1)throw Error('source_tab_section_ambiguous');
 await parent.scrollIntoViewIfNeeded();
 const readScope=()=>parent.evaluate((node,{tabName})=>{
  const normalize=v=>(v||'').replace(/\s+/g,' ').trim();
  const active=n=>{
   const r=n.getBoundingClientRect();if(r.width<=0||r.height<=0)return false;
   for(let p=n;p;p=p.parentElement){
    const s=getComputedStyle(p);
    if(p.hidden||p.getAttribute('aria-hidden')==='true'||s.display==='none'||['hidden','collapse'].includes(s.visibility))return false;
    if(p.classList.contains('quark-tabs-tab-pane')&&!p.classList.contains('quark-tabs-tab-pane-active'))return false;
    if(p===node)return true;
   }
   return false;
  };
  const targets=[...node.querySelectorAll('.quark-tab-item-wrap')].filter(n=>normalize(n.innerText||n.textContent)===tabName&&active(n));
  return {matches:targets.length,selected:targets.length===1&&(targets[0].getAttribute('aria-selected')==='true'||targets[0].classList.contains('quark-tab-item-active')),
   active_card_ids:[...node.querySelectorAll('.fbi-card-container[id]')].filter(active).map(n=>n.id)};
 },{tabName});
 const exactTab=name=>parent.locator('.quark-tab-item-wrap').filter({hasText:new RegExp('^\\s*'+name+'\\s*$')});
 const target=exactTab(tabName);
 if(await target.count()!==1)throw Error('source_tab_target_ambiguous');
 const initial=await readScope();
 if(initial.matches!==1)throw Error('source_tab_target_unverified');
 if(initial.selected){
  const other=exactTab(oppositeTabs[tabName]);
  if(await other.count()!==1)throw Error('source_tab_reset_ambiguous');
  await other.click({timeout:10000});
  const deadline=Date.now()+10000;let state=await readScope();
  while(state.selected&&Date.now()<deadline){await page.waitForTimeout(100);state=await readScope();}
  if(state.selected)throw Error('source_tab_reset_unverified');
 }
 // A fresh native click/query is required; cached prior responses are rejected.
 const notBefore=Date.now();
 await target.click({timeout:10000});
 const deadline=Date.now()+15000;let state=await readScope();
 while(!(state.matches===1&&state.selected&&state.active_card_ids.includes(cards[tabName]))&&Date.now()<deadline){
  await page.waitForTimeout(100);state=await readScope();
 }
 if(state.matches!==1||!state.selected||!state.active_card_ids.includes(cards[tabName]))throw Error('source_tab_card_unverified');
 // The source lazily requests off-screen cards. Wake only the verified card;
 // do not wait for its matrix rows to render before accepting the API response.
 const card=parent.locator('[id="'+cards[tabName]+'"]');
 if(await card.count()!==1)throw Error('source_tab_card_unverified');
 await card.scrollIntoViewIfNeeded();
 const raw=await apiCapture(cards[tabName],{}, {kind:'source_tab',brand,tab:tabName,notBefore});
 const contract=JSON.parse(await fs.readFile(new URL('./quark-all-contract.json',import.meta.url),'utf8')).tables.filter(t=>t.section===sectionName&&t.tab===tabName);
 if(contract.length!==1||JSON.stringify(raw?.headers)!==JSON.stringify(contract[0].api_headers??contract[0].headers))throw Error('source_tab_schema_changed');
 const proof=raw.query_proof,startedAt=Date.parse(proof?.query_started_at);
 if(proof?.version!==1||proof.kind!=='source_tab'||proof.brand!==brand||proof.tab!==tabName||
    proof.source_response_success!==true||proof.source_visibility!==true||!validTime(startedAt)||startedAt<notBefore||
    proof.date_mode!=='source_report_default'||proof.selected_date!==null)throw Error('source_tab_query_proof_missing');
 if(!Number.isSafeInteger(raw.row_count)||raw.row_count<0||!Array.isArray(raw.rows)||raw.rows.length!==raw.row_count||
    !Number.isSafeInteger(raw.source_total)||raw.source_total<0||
    !Array.isArray(raw.columns)||raw.columns.length!==raw.headers.length||
    !Array.isArray(raw.row_metadata)||raw.row_metadata.length!==raw.rows.length||
    raw.rows.some(row=>!Array.isArray(row)||row.length!==raw.headers.length||row.some(c=>!c||!Object.hasOwn(c,'v')))||
    (raw.row_count===0&&raw.source_total!==0))throw Error('source_tab_rows_unverified');
 return {section:sectionName,tab:tabName,cardId:cards[tabName],title:contract[0].title,headers:raw.headers,
  rows:raw.rows.map(row=>row.map(cell=>cell.v)),total:raw.row_count,status:'complete',failureReason:'',
  filters:[],latestDateSelection:null,sourceColumns:raw.columns,rowMetadata:raw.row_metadata,sourceTotal:raw.source_total,
  precision:'source_unchanged',extractionMethod:'quark_api',source_empty:raw.row_count===0,source_query_proof:proof,
  ...(raw.row_count===0?{empty_query_proof:{version:1,brand,source_response_success:true,source_visibility:true,
   source_count:0,query_started_at:proof.query_started_at,date_mode:'source_report_default',selected_date:null}}:{})};
}
