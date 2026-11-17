// Synthetic DOM/state regression; real source tab acceptance is separate.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {spawnSync} from 'node:child_process';
import {sourceCardIsActive,sourceTabCardMatches,adaptSourceTabScope} from '../source_tab_scope.mjs';

function node(parent=null,classes=[],style={}){
 const n={parentElement:parent,style:{display:'block',visibility:'visible',...style},hidden:false,
  ownerDocument:{defaultView:{getComputedStyle:n=>n.style}},classList:{contains:k=>classes.includes(k)},
  getAttribute:()=>null,getBoundingClientRect:()=>({width:100,height:40})};
 return n;
}
test('nested active pane inside inactive outer pane is rejected',()=>{
 const root=node(),outer=node(root,['quark-tabs-tab-pane']),inner=node(outer,['quark-tabs-tab-pane','quark-tabs-tab-pane-active']);
 assert.equal(sourceCardIsActive(node(inner),root),false);
});
test('visible active panes are accepted, hidden ancestors and zero-area cards rejected',()=>{
 const root=node(),pane=node(root,['quark-tabs-tab-pane','quark-tabs-tab-pane-active']),card=node(pane);
 assert.equal(sourceCardIsActive(card,root),true);
 pane.style.display='none';assert.equal(sourceCardIsActive(card,root),false);
 pane.style.display='block';card.getBoundingClientRect=()=>({width:0,height:0});assert.equal(sourceCardIsActive(card,root),false);
 assert.equal(sourceCardIsActive(node(),root),false);
});
test('selected day label cannot authorize a still-rendered monthly table',()=>{
 assert.equal(sourceTabCardMatches('会员营销活动','会员特价菜核销明细-日','mmejmemb9_csk977'),false);
 assert.equal(sourceTabCardMatches('会员营销活动','会员特价菜核销明细-日','mmo2i4d3h_b8fnsm'),true);
 assert.equal(sourceTabCardMatches('会员营销活动','会员特价菜核销明细-月','mmo2i4d3h_b8fnsm'),false);
 assert.equal(sourceTabCardMatches('会员营销活动','会员特价菜核销明细-月','mmejmemb9_csk977'),true);
 assert.equal(sourceTabCardMatches('会员营销活动','会员特价菜核销明细-日','unknown'),false);
 // This guard does not reinterpret pivot/merged headers in unrelated tables.
 assert.equal(sourceTabCardMatches('TRUST1.0诊断','人群画像','other'),true);
});
test('adapter applies to original source and resulting module parses',async()=>{
 const root=process.env.COLLECTOR_TEST_ROOT??'D:/Codex/2026-07-24/https-xy-ele-me-crm-brand-2/outputs/轩辕品牌复盘自动采集程序-v2.10.11-2026-09-28';
 const original=await fs.readFile(root+'/src/scraper.mjs','utf8');
 const adapted=adaptSourceTabScope(original);
 const result=spawnSync(process.execPath,['--check','--input-type=module'],{input:adapted,encoding:'utf8'});
 assert.equal(result.status,0,result.stderr);
 assert.throws(()=>adaptSourceTabScope(adapted),/anchor/);
});

test('unrelated tabs keep visible candidates when selection CSS is unavailable',async()=>{
 const root=process.env.COLLECTOR_TEST_ROOT??'D:/Codex/2026-07-24/https-xy-ele-me-crm-brand-2/outputs/轩辕品牌复盘自动采集程序-v2.10.11-2026-09-28';
 const adapted=adaptSourceTabScope(await fs.readFile(root+'/src/scraper.mjs','utf8'));
 const start=adapted.indexOf('  async function getActiveLeafCards(sectionId) {');
 const end=adapted.indexOf('\n  function requiredCard(card) {',start);
 const create=new Function('reportFrame','evaluateWithRetry','sourceTabExpectation','tabSnapshot','sourceTabCardGuard',
  adapted.slice(start,end)+'\nreturn getActiveLeafCards;');
 for(const [sectionName,tabName] of [['经营','城市'],['TRUST1.0诊断','人群画像'],['会员营销活动','开卡礼核销明细-日']]){
  const candidates=[{id:'synthetic-visible-card',hasMatrix:true}];let snapshots=0;
  const get=create({locator:()=>({})},async()=>candidates,{sectionId:'fixture-section',sectionName,tabName},
   async()=>{snapshots++;return {requestedMatches:[{index:0}],targetActive:false};},sourceTabCardMatches);
  assert.deepEqual(await get('fixture-section'),candidates);
  assert.equal(snapshots,0,'unrelated table must retain original content-switch fallback');
 }
});
