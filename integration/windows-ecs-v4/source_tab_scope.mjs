// Keep cached tables in inactive parent tabs out of the current collection.
// Source field contracts remain unchanged; a wrong visible table stays unready.
export function sourceCardIsActive(card,sectionRoot){
 const rect=card.getBoundingClientRect();
 if(rect.width<=0||rect.height<=0)return false;
 for(let node=card;node;node=node.parentElement){
  const style=node.ownerDocument.defaultView.getComputedStyle(node);
  if(node.hidden||node.getAttribute('aria-hidden')==='true'||style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse')return false;
  if(node.classList.contains('quark-tabs-tab-pane')&&!node.classList.contains('quark-tabs-tab-pane-active'))return false;
  if(node===sectionRoot)return true;
 }
 return false;
}

export function sourceTabCardMatches(section,tab,cardId){
 // Observed on the real source report on 2026-11-07. A source redesign must
 // be reviewed, rather than silently relabeling the monthly card as daily.
 if(section!=='会员营销活动')return true;
 const expectedCard={
  '会员特价菜核销明细-日':'mmo2i4d3h_b8fnsm',
  '会员特价菜核销明细-月':'mmejmemb9_csk977',
 }[tab];
 return !expectedCard||cardId===expectedCard;
}

export function adaptSourceTabScope(text){
 text=text.replace(/\r\n/g,'\n');
 const start='  async function getActiveLeafCards(sectionId) {';
 const end='\n  function requiredCard(card) {';
 const capture='  async function captureTab(section, tabName) {';
 if(text.includes('let sourceTabExpectation = null;')||text.split(start).length!==2||text.split(capture).length!==2)throw Error('source_tab_scope_anchor_changed');
 const at=text.indexOf(start),last=text.indexOf(end,at);
 if(last<0)throw Error('source_tab_scope_anchor_changed');
 let block=text.slice(at,last);
 const evaluate='    return evaluateWithRetry(parent, (node) => {';
 const filter='        .filter((card) => {';
 const tail='    });\n  }\n';
 if(block.split(evaluate).length!==2||block.split(filter).length!==2||!block.endsWith(tail))throw Error('source_tab_scope_anchor_changed');
 block=block.replace(evaluate,`    const candidates = await evaluateWithRetry(parent, (node) => {\n      const activeSourceCard = ${sourceCardIsActive.toString()};`);
 block=block.replace(filter,filter+'\n          if (!activeSourceCard(card,node)) return false;');
 block=block.slice(0,-tail.length)+`    });
    if (!sourceTabExpectation || sourceTabExpectation.sectionId !== sectionId) return candidates;
    const scope = sourceTabExpectation;
    if (scope.sectionName !== '会员营销活动' || !['会员特价菜核销明细-日','会员特价菜核销明细-月'].includes(scope.tabName)) return candidates;
    const snapshot = await tabSnapshot(sectionId,scope.tabName);
    if (snapshot.requestedMatches.length !== 1 || !snapshot.targetActive) return [];
    const verified = [];
    for (const card of candidates) {
      if (!sourceTabCardGuard(scope.sectionName,scope.tabName,card.id)) continue;
      // Matrix-free empty cards still require the separate scoped API proof.
      verified.push(card);
    }
    return verified;
  }
`;
 text=text.slice(0,at)+'  let sourceTabExpectation = null;\n  const sourceTabCardGuard = '+sourceTabCardMatches.toString()+';\n'+block+text.slice(last);
 return text.replace(capture,capture+"\n    sourceTabExpectation = {sectionId:section.id,sectionName:section.name,tabName};");
}
