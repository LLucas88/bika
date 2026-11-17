import fs from 'node:fs';
const tables=JSON.parse(fs.readFileSync(new URL('./quark-all-contract.json',import.meta.url))).tables;
export const POLICY='xia-category-missing-20261110';
export const missingCards=new Map([
 ['T1-品类人群运营效率','6wddx6nr'],['T1-人群时段-品类维度','d3rs2bvf'],
 ['T2-经营概览-品类环比TOP30','0x7rl4wp'],['T2-时段下钻-品类环比TOP30','ctyfm91f'],
 ['T2-城市下钻-品类环比TOP30','g0oi0ym4']]);
export const partialBrand=brand=>brand==='演示品牌乙';
export function unavailable(t){return {section:t.section,tab:t.tab,title:t.title,headers:t.api_headers??t.headers,
 status:'unavailable',reason_code:'SOURCE_CATEGORY_MISSING',policy_id:POLICY,schema_provenance:'approved_report_contract'};}
export function approvedUnavailable(d,brand){
 return partialBrand(brand)&&tables.some(t=>missingCards.has(t.sheet_name)&&
 Object.keys(d).length===8&&Object.entries(unavailable(t)).every(([k,v])=>JSON.stringify(d[k])===JSON.stringify(v)));
}
export function missingForTab(brand,section,tab){
 return partialBrand(brand)?tables.filter(t=>missingCards.has(t.sheet_name)&&t.section===section&&t.tab===tab).map(unavailable):[];
}
export function keepAvailableCards(cards,brand){
 return partialBrand(brand)?cards.filter(c=>![...missingCards.values()].includes(c.id)):cards;
}
export const keepAvailableTables=(tables,brand)=>partialBrand(brand)?tables.filter(t=>!missingCards.has(t.sheet_name)):tables;
export function adaptPartialCategory(text){
 const replace=(a,b)=>{if(text.split(a).length!==2)throw Error('partial_anchor_changed');text=text.replace(a,b);};
 replace('  async function captureTab(section, tabName) {',`  async function captureTab(section, tabName) {
    const unavailableTables=missingForTab(checkpoint.brand,section.name,tabName);
    checkpoint.datasets.push(...unavailableTables);
    if(partialBrand(checkpoint.brand)&&section.name==='TRUST1.0诊断'&&tabName==='品类人群运营效率'){
      await saveCheckpoint();return unavailableTables;
    }`);
 replace('if (!categoryResolved && (','if (!partialBrand(checkpoint.brand) && !categoryResolved && (');
 const start=text.indexOf('  async function captureTab(section, tabName) {');
 const end=text.indexOf('  async function resolveBrandCategory()',start);
 let block=text.slice(start,end);
 if(block.split('activeCards = await getActiveLeafCards(section.id);').length!==3)throw Error('partial_cards_anchor_changed');
 block=block.replaceAll('activeCards = await getActiveLeafCards(section.id);','activeCards = keepAvailableCards(await getActiveLeafCards(section.id),checkpoint.brand);');
 block=block.replace('activeCards.length >= 2 && leafIds.length >= 2','activeCards.length >= (partialBrand(checkpoint.brand)?1:2) && (leafIds.length >= (partialBrand(checkpoint.brand)?1:2) || (partialBrand(checkpoint.brand)&&activeCards.every(c=>c.empty)&&queryEmpty&&!queryFailed))');
 const anchor="if (found && ['complete', 'complete_with_summary'].includes(found.status)) continue;";
 if(block.split(anchor).length!==2)throw Error('partial_dimension_anchor_changed');
 block=block.replace(anchor,"if (found && (['complete', 'complete_with_summary'].includes(found.status) || approvedUnavailable(found,checkpoint.brand))) continue;");
 text=text.slice(0,start)+block+text.slice(end);
 return text;
}
