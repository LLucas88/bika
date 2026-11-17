// Synthetic DOM rows only; these tests do not claim real-platform acceptance.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {spawnSync} from 'node:child_process';
import {sourceCategoryFromOverview,sourceCategoryFromApi,adaptSourceCategory,verifySourceCategoryQuery} from '../source_category.mjs';
const root=process.env.COLLECTOR_TEST_ROOT??'D:/Codex/2026-07-24/https-xy-ele-me-crm-brand-2/outputs/轩辕品牌复盘自动采集程序-v2.10.11-2026-09-28';
const headers=['统计日期','1.5级品类','品牌名'];

test('a placeholder header row must never become a cached category',()=>{
 assert.throws(()=>sourceCategoryFromOverview(headers,[headers],'演示品牌乙'));
});
test('another brand cannot supply a category when the current brand row is missing',()=>{
 assert.throws(()=>sourceCategoryFromOverview(headers,[['20261106','合成品类甲','演示品牌丙']],'演示品牌乙'));
});
test('missing category or brand headers must not fall back to column positions',()=>{
 assert.throws(()=>sourceCategoryFromOverview(['日期','未知字段','未知名称'],[['20261106','合成品类甲','演示品牌乙']],'演示品牌乙'));
});
test('total rows cannot provide the matching brand category',()=>{
 assert.throws(()=>sourceCategoryFromOverview(headers,[['总计','合成品类甲','演示品牌乙']],'演示品牌乙'));
});

test('only aliases listed in the approved mapping are accepted',async()=>{
 const registry=JSON.parse(await fs.readFile(new URL('../approved-source-brands.json',import.meta.url),'utf8'));
 for(const entry of registry.brands)for(const alias of entry.source_names)
  assert.equal(sourceCategoryFromOverview(headers,[['20261106','合成品类甲',alias]],entry.name),'合成品类甲');
 assert.throws(()=>sourceCategoryFromOverview(headers,[['20261106','合成品类甲','演示品牌乙门店']],'演示品牌乙'),/brand_missing/);
 assert.throws(()=>sourceCategoryFromOverview(headers,[['20261106','合成品类甲','未批准品牌']],'未批准品牌'),/brand_unapproved/);
});
test('multiple current-brand rows may agree but conflicting categories are rejected',()=>{
 const a=['20261105','合成品类甲','演示品牌乙'],b=['20261106','合成品类甲','演示品牌乙'];
 assert.equal(sourceCategoryFromOverview(headers,[headers,['总计','合成品类乙','演示品牌乙'],a,b],'演示品牌乙'),'合成品类甲');
 assert.throws(()=>sourceCategoryFromOverview(headers,[a,['20261106','合成品类乙','演示品牌乙']],'演示品牌乙'),/conflicting_values/);
});
test('column identity follows explicit headers, not position',()=>{
 assert.equal(sourceCategoryFromOverview(['品牌名','统计日期','1.5级品类'],[['演示品牌乙','20261106','合成品类甲']],'演示品牌乙'),'合成品类甲');
 assert.throws(()=>sourceCategoryFromOverview(['品牌名','1.5级品类','1.5级品类'],[['演示品牌乙','合成品类甲','合成品类甲']],'演示品牌乙'),/schema_unverified/);
 assert.throws(()=>sourceCategoryFromOverview(headers,[['20261106','1.5级品类','演示品牌乙']],'演示品牌乙'),/not_ready/);
 assert.throws(()=>sourceCategoryFromOverview(headers,[['20261106','','演示品牌乙']],'演示品牌乙'),/not_ready/);
});

const original=await fs.readFile(root+'/src/scraper.mjs','utf8');
const apiHeaders=JSON.parse(await fs.readFile(new URL('../quark-all-contract.json',import.meta.url),'utf8')).tables
 .find(t=>t.sheet_name==='T2-经营概览-品牌汇总').api_headers;
function apiResult(brand='演示品牌乙',category='合成品类甲',at=1000){
 const row=Array.from({length:apiHeaders.length},()=>({v:null}));
 row[1]={v:category};row[2]={v:brand};
 const total=structuredClone(row);total[1].v='合成总计不可供品类';
 return {headers:apiHeaders,columns:apiHeaders.map(label=>({cells:[{props:{label,hasPermission:true}}]})),
  rows:[total,row],row_count:2,source_total:1,row_metadata:[{total:true},{total:false}],
  query_proof:{version:1,kind:'source_category',card_id:'8qit0gjm',brand,source_response_success:true,source_visibility:true,
   query_execution:'replayed_observed_request',query_started_at:new Date(at).toISOString(),observed_request_started_at:new Date(0).toISOString()}};
}
test('API category uses the exact 75-column contract and excludes the separate total row',()=>{
 const result=sourceCategoryFromApi(apiResult(),'演示品牌乙',900);
 assert.equal(result.category,'合成品类甲');assert.equal(result.proof.column_count,75);assert.equal(result.proof.source_total,1);
 assert.equal(result.proof.row_count,2);assert.equal(result.proof.card_id,'8qit0gjm');
 assert.equal(JSON.stringify(result.proof).includes('合成'),false,'proof must not contain category values');
});
for(const bad of ['wrong_card','wrong_brand','stale','native','permission','headers','row_metadata','conflict']){
 test('API category rejects '+bad,()=>{
  const raw=apiResult();
  if(bad==='wrong_card')raw.query_proof.card_id='unverified';
  if(bad==='wrong_brand')raw.query_proof.brand='演示品牌丙';
  if(bad==='stale')raw.query_proof.query_started_at=new Date(500).toISOString();
  if(bad==='native')raw.query_proof.query_execution='fresh_native';
  if(bad==='permission')raw.columns[0].cells[0].props.hasPermission=false;
  if(bad==='headers')raw.headers=['未知字段',...raw.headers.slice(1)];
  if(bad==='row_metadata')raw.source_total=2;
  if(bad==='conflict'){raw.row_metadata[0].total=false;raw.source_total=2;}
  assert.throws(()=>sourceCategoryFromApi(raw,'演示品牌乙',900));
 });
}
test('category query requires the observed card, a unique approved brand, success, visibility and freshness',()=>{
 const params={configs:[{type:'condition',config:{value:'演示品牌乙'}}]},body={success:true,data:{hasVisibility:true}};
 const expected={kind:'source_category',cardId:'8qit0gjm',brand:'演示品牌乙',notBefore:1000};
 assert.equal(verifySourceCategoryQuery(params,body,expected,1000).card_id,'8qit0gjm');
 for(const change of [p=>p.configs.push(p.configs[0]),p=>p.configs[0].config.value='演示品牌丙']){
  const p=structuredClone(params);change(p);assert.throws(()=>verifySourceCategoryQuery(p,body,expected,1000));
 }
 for(const b of [{success:false,data:{hasVisibility:true}},{success:true,data:{hasVisibility:false}},
  {success:true,data:{hasVisibility:true,pollKey:'synthetic'}}])assert.throws(()=>verifySourceCategoryQuery(params,b,expected,1000));
 assert.throws(()=>verifySourceCategoryQuery(params,body,{...expected,cardId:'unverified'},1000));
 assert.throws(()=>verifySourceCategoryQuery(params,body,expected,999));
});
function resolver(t,snapshots){
 let now=1000,reads=0;t.mock.method(Date,'now',()=>now);
 const adapted=adaptSourceCategory(original);
 const at=adapted.indexOf('  async function resolveBrandCategory() {'),end=adapted.indexOf('\n  async function run() {',at);
 const create=new Function('config','openTab','getActiveLeafCards','wakeTableCards','reportFrame','delay','checkpoint','sourceCategoryFromApi',
  adapted.slice(at,end)+'\nreturn resolveBrandCategory;');
 const checkpoint={brand:'演示品牌乙'};
 const run=create({sections:[{name:'TRUST2.0',id:'synthetic'}],apiCapture:async(card,visible,expected)=>{
   assert.equal(card,'8qit0gjm');assert.equal(expected.kind,'source_category');assert.equal(expected.notBefore,now);
   const raw=structuredClone(snapshots[Math.min(reads++,snapshots.length-1)]);
   raw.query_proof.query_started_at=new Date(now).toISOString();return raw;
  }},async()=>{},
  async()=>[{id:'8qit0gjm',title:'TRUST2.0-经营概览--品牌',hasMatrix:false}],async()=>{},
  {locator:()=>({scrollIntoViewIfNeeded:async()=>{}})},async ms=>{now+=ms;},
  checkpoint,sourceCategoryFromApi);
 return {run,checkpoint,reads:()=>reads,now:()=>now};
}
test('adapted resolver uses fresh API rows instead of waiting for DOM matrix rendering',async t=>{
 const placeholder=apiResult('演示品牌乙','1.5级品类');
 const f=resolver(t,[placeholder,apiResult()]);
 assert.equal(await f.run(),'合成品类甲');assert.equal(f.reads(),2);
 assert.equal(f.checkpoint.brandCategory,undefined,'only the caller may cache a successful return');
 assert.equal(f.checkpoint.sourceCategoryProof.query_execution,'replayed_observed_request');
 assert.equal(f.checkpoint.sourceCategoryProof.card_id,'8qit0gjm');
});
test('unresolved current-brand data is rejected at the existing 60-second deadline',async t=>{
 const empty=apiResult();empty.rows=[];empty.row_count=0;empty.row_metadata=[];empty.source_total=0;
 const f=resolver(t,[empty]);
 await assert.rejects(()=>f.run(),/source_category_brand_missing/);
 assert.equal(f.now(),61000);assert.equal(f.checkpoint.brandCategory,undefined);
 assert.equal(f.checkpoint.sourceCategoryProof,undefined);
});
test('conflicting genuine categories fail explicitly rather than being cached or retried as loading',async t=>{
 const conflict=apiResult();conflict.row_metadata[0].total=false;conflict.source_total=2;
 const f=resolver(t,[conflict]);
 await assert.rejects(()=>f.run(),/source_category_conflicting_values/);assert.equal(f.reads(),1);
});
test('adapter anchors match the untouched original and generated code parses',()=>{
 for(const source of [original,original.replace(/\r?\n/g,'\r\n')]){
  const adapted=adaptSourceCategory(source);
  assert.equal(spawnSync(process.execPath,['--check','--input-type=module'],{input:adapted,encoding:'utf8'}).status,0);
  assert.throws(()=>adaptSourceCategory(adapted),/anchor_changed/);
 }
 assert.throws(()=>adaptSourceCategory('different source'),/anchor_changed/);
});
