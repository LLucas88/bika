// Read only the approved brand mapping; never infer aliases or a category from
// another brand, a placeholder heading, or positional column fallbacks.
import fs from 'node:fs';
import {tableHeaders} from './quark_table.mjs';
const registry=JSON.parse(fs.readFileSync(new URL('./approved-source-brands.json',import.meta.url),'utf8'));
const contract=JSON.parse(fs.readFileSync(new URL('./quark-all-contract.json',import.meta.url),'utf8')).tables
 .filter(t=>t.sheet_name==='T2-经营概览-品牌汇总');
export const CATEGORY_CARD_ID='8qit0gjm';
const validTime=value=>Number.isFinite(value)&&value>=0&&value<=8.64e15;
const compact=value=>String(value??'').replace(/\s+/g,'').trim();
const totals=new Set(['总计','合计','小计']);
const fail=code=>{throw Error(code);};

export function verifySourceCategoryQuery(params,body,expected,startedAt){
 const names=registry.brands.map(entry=>entry.name);
 const conditions=Array.isArray(params?.configs)?params.configs.filter(c=>c.type==='condition'):[];
 if(expected?.kind!=='source_category'||expected.cardId!==CATEGORY_CARD_ID||!names.includes(expected.brand)||
    conditions.filter(c=>c.config?.value===expected.brand).length!==1||
    conditions.filter(c=>names.includes(c.config?.value)).length!==1||
    conditions.some(c=>Array.isArray(c.config?.value)&&c.config.value.some(v=>names.includes(v)))||
    body?.success!==true||body.data?.hasVisibility!==true||body.data?.pollKey||
    !validTime(expected.notBefore)||!validTime(startedAt)||startedAt<expected.notBefore)
  fail('source_category_query_scope_unverified');
 return {version:1,kind:'source_category',card_id:CATEGORY_CARD_ID,brand:expected.brand,
  source_response_success:true,source_visibility:true,query_started_at:new Date(startedAt).toISOString()};
}

export function sourceCategoryFromApi(raw,brand,notBefore){
 const proof=raw?.query_proof,started=Date.parse(proof?.query_started_at),observed=Date.parse(proof?.observed_request_started_at);
 if(proof?.version!==1||proof.kind!=='source_category'||proof.card_id!==CATEGORY_CARD_ID||proof.brand!==brand||
    proof.source_response_success!==true||proof.source_visibility!==true||proof.query_execution!=='replayed_observed_request'||
    !validTime(notBefore)||!validTime(started)||started<notBefore||!validTime(observed)||observed>started)
  fail('source_category_query_proof_unverified');
 const names=contract[0]?.api_headers??contract[0]?.headers;
 if(contract.length!==1||names?.length!==75||JSON.stringify(raw.headers)!==JSON.stringify(names)||
    !Array.isArray(raw.columns)||raw.columns.length!==names.length||JSON.stringify(tableHeaders(raw.columns))!==JSON.stringify(names))
  fail('source_category_api_schema_unverified');
 if(raw.columns.some(c=>!Array.isArray(c.cells)||!c.cells.length||!c.cells.some(Boolean)||
    c.cells.some(v=>v===null?!c.total:v?.props?.hasPermission!==true)))fail('source_category_column_permission_unverified');
 if(!Number.isSafeInteger(raw.row_count)||raw.row_count<0||!Array.isArray(raw.rows)||raw.rows.length!==raw.row_count||
    !Array.isArray(raw.row_metadata)||raw.row_metadata.length!==raw.rows.length||
    raw.row_metadata.some(m=>typeof m?.total!=='boolean')||
    !Number.isSafeInteger(raw.source_total)||raw.source_total<0||raw.source_total!==raw.row_metadata.filter(m=>!m.total).length||
    raw.rows.some(row=>!Array.isArray(row)||row.length!==names.length||row.some(c=>!c||!Object.hasOwn(c,'v'))))
  fail('source_category_api_rows_unverified');
 const rows=raw.rows.map((row,i)=>({values:row.map(cell=>cell.v),total:raw.row_metadata[i].total}));
 const category=sourceCategoryFromOverview(raw.headers,rows,brand);
 return {category,proof:{version:1,kind:'source_category',card_id:CATEGORY_CARD_ID,
  query_execution:proof.query_execution,query_started_at:proof.query_started_at,
  observed_request_started_at:proof.observed_request_started_at,
  source_response_success:true,source_visibility:true,column_count:names.length,
  source_total:raw.source_total,row_count:raw.row_count}};
}

export function sourceCategoryFromOverview(headers,rows,brand){
 const matches=registry.brands?.filter(entry=>entry.name===brand)??[];
 if(registry.version!==1||matches.length!==1||!Array.isArray(matches[0].source_names)||
    !matches[0].source_names.includes(brand)||matches[0].source_names.some(name=>typeof name!=='string'||!name.trim()))
  fail('source_category_brand_unapproved');
 const names=new Set(matches[0].source_names.map(compact));
 if(!Array.isArray(headers)||!headers.length||headers.some(h=>typeof h!=='string')||!Array.isArray(rows))
  fail('source_category_schema_unverified');
 const normalized=headers.map(compact);
 const categoryIndices=normalized.flatMap((h,i)=>/(?:^|_)1\.5级品类$/.test(h)?[i]:[]);
 const brandIndices=normalized.flatMap((h,i)=>h.endsWith('品牌名')?[i]:[]);
 if(categoryIndices.length!==1||brandIndices.length!==1)fail('source_category_schema_unverified');
 const categoryIndex=categoryIndices[0],brandIndex=brandIndices[0],values=new Set();
 let currentBrandSeen=false;
 for(const item of rows){
  const row=Array.isArray(item)?item:item?.values;
  if(!Array.isArray(row)||row.length!==headers.length)fail('source_category_schema_unverified');
  const cells=row.map(compact);
  if(item?.total===true||totals.has(cells[0])||totals.has(cells[categoryIndex]))continue;
  if(!names.has(cells[brandIndex]))continue;
  currentBrandSeen=true;
  const value=cells[categoryIndex];
  if(!value||value==='1.5级品类'||normalized.includes(value))continue;
  values.add(value);
 }
 if(values.size>1)fail('source_category_conflicting_values');
 if(values.size===0)fail(currentBrandSeen?'source_category_not_ready':'source_category_brand_missing');
 return [...values][0];
}

export function adaptSourceCategory(source){
 const text=source.replace(/\r\n/g,'\n');
 const start='  async function resolveBrandCategory() {';
 const end='\n  async function run() {';
 const at=text.indexOf(start),last=text.indexOf(end,at);
 if(text.split(start).length!==2||last<0)throw Error('source_category_anchor_changed');
 const original=text.slice(at,last);
 if(original.split('        if (table?.rows?.length) return categoryFromOverview(table.headers, table.rows, checkpoint.brand);').length!==2)
  throw Error('source_category_anchor_changed');
 const block=`  async function resolveBrandCategory() {
    const section = config.sections.find(item => item.name === 'TRUST2.0');
    if (!section || typeof config.apiCapture !== 'function') throw Error('source_category_api_unavailable');
    await openTab(section, '经营概览');
    const deadline = Date.now() + 60_000;
    let categoryError = null;
    while (Date.now() < deadline) {
      const cards = await getActiveLeafCards(section.id);
      await wakeTableCards(cards);
      const matches = cards.filter(card => card.id === '${CATEGORY_CARD_ID}' && card.title.startsWith('TRUST2.0-经营概览--品牌'));
      if (matches.length > 1) throw Error('source_category_card_ambiguous');
      if (matches.length === 1) {
        await reportFrame.locator('[id="${CATEGORY_CARD_ID}"]').scrollIntoViewIfNeeded();
        const notBefore = Date.now();
        const raw = await config.apiCapture('${CATEGORY_CARD_ID}', {}, {kind:'source_category',cardId:'${CATEGORY_CARD_ID}',brand:checkpoint.brand,notBefore});
          try {
            const verified = sourceCategoryFromApi(raw, checkpoint.brand, notBefore);
            checkpoint.sourceCategoryProof = verified.proof;
            return verified.category;
          } catch (error) {
            if (!['source_category_not_ready','source_category_brand_missing'].includes(error.message)) throw error;
            categoryError = error;
          }
      }
      await delay(2_000);
    }
    if (categoryError) throw categoryError;
    throw Error('source_category_card_not_ready');
  }
`;
 return text.slice(0,at)+block+text.slice(last);
}
