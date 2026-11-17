// Keep a long competitor traversal from retaining every report render in Chromium.
export function shouldRecycleReport(completed){
 if(!Number.isSafeInteger(completed)||completed<0)throw Error('invalid_recycle_progress');
 return completed>0&&completed%2===0;
}
export function assertRecycledScope(before,after,beforeDate,afterDate){
 if(!Array.isArray(before)||!before.length||JSON.stringify(before)!==JSON.stringify(after))throw Error('recycled_competitor_scope_changed');
 const date=d=>{
  if(d==null)return 'null';
  if(!['selected','already_latest'].includes(d.status)||typeof d.selectedDate!=='string'||!d.selectedDate)
   throw Error('recycled_source_date_unverified');
  return JSON.stringify([d.selectedDate,d.mode??null]);
 };
 if(date(beforeDate)!==date(afterDate))throw Error('recycled_source_date_changed');
}
export function adaptCompetitorRecycle(source){
 const nl=source.includes('\r\n')?'\r\n':'\n';
 const filter="      const competitorFilter = await findActiveFilter(section, '竞对品牌', 'select');";
 const loop='      for (const competitor of competitors) {';
 if(source.split(filter).length!==2||source.split(loop).length!==2)throw Error('competitor_recycle_anchor_changed');
 return source.replace(filter,filter.replace('const competitorFilter','let competitorFilter')).replace(loop,loop+[
  '',
  '        if (config.recycleReport && shouldRecycleReport(processedCompetitors.length)) {',
  '          const recycled = await config.recycleReport();',
  "          if (!recycled?.page || !recycled?.reportFrame) throw Error('recycled_browser_missing');",
  '          page = recycled.page;',
  '          reportFrame = recycled.reportFrame;',
  '          await openTab(section, tabName);',
  '          await waitForTables(Math.min(30_000, totalWaitMs));',
  '          const refreshedDate = await applyDateSelectionRule(section, tabName);',
  "          competitorFilter = await findActiveFilter(section, '竞对品牌', 'select');",
  '          const refreshedCompetitors = await availableCompetitors(competitorFilter);',
  '          assertRecycledScope(competitors, refreshedCompetitors, latestDateSelection, refreshedDate);',
  '          await waitForTables(Math.min(30_000, totalWaitMs));',
  '        }',
 ].join(nl));
}
