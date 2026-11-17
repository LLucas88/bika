// GNU timeout owns the process group, including the browser children.
export function boundedCommand(node,args,seconds=720){
 if(!Number.isSafeInteger(seconds)||seconds<1||seconds>720)throw Error('invalid_child_deadline');
 return {command:'/usr/bin/timeout',args:['--signal=TERM','--kill-after=5s',seconds+'s',node,...args]};
}
export function childExitFailure(code,signal){
 if(code===124)return 'CHUNK_TIMEOUT';
 if(signal||code===137||code===143)return 'CHUNK_TERMINATED';
 return code===0?null:'COLLECTION_FAILED';
}
export function safeCollectorProgress(message,allowed){
 if(typeof message!=='string')return null;
 const tab=/^\[\d+\/\d+\] 采集 (.+)（第 (\d+) 次）$/.exec(message);
 if(tab&&allowed.has(tab[1])&&+tab[2]>=1&&+tab[2]<=10)return {event:'tab_started',tab:tab[1],attempt:+tab[2]};
 const competitor=/^\s*竞对进度 (\d+)\/(\d+)：/.exec(message);
 if(competitor&&+competitor[1]<=+competitor[2]&&+competitor[2]<=1000)return {event:'competitor_progress',completed:+competitor[1],total:+competitor[2]};
 if(/^\s*失败原因：/.test(message)){
  const patterns=[
    ['EMPTY_CONTRACT_UNAPPROVED',/empty_contract_fallback_not_approved/],
    ['EMPTY_QUERY_SCOPE_UNVERIFIED',/empty_query_scope_unverified/],
    ['EMPTY_QUERY_DATE_UNVERIFIED',/empty_query_date_unverified/],
    ['EMPTY_TABLES_INCOMPLETE',/empty_tables_incomplete/],
    ['EMPTY_SCHEMA_UNVERIFIED',/empty_schema_unverified/],
    ['EMPTY_SOURCE_CHANGED',/empty_source_changed/],
    ['TARGET_CRASHED',/Target crashed/i],
    ['BROWSER_CLOSED',/Target.*closed|has been closed|browser.*closed/i],
    ['SOURCE_TIMEOUT',/超时|timeout|timed out/i],['SOURCE_EMPTY',/数据查询为空|取数失败/],
    ['RECYCLED_SCOPE_CHANGED',/recycled_competitor_scope_changed/],
    ['RECYCLED_DATE_CHANGED',/recycled_source_date_changed/],
    ['CATEGORY_MISSING',/品类/],['SOURCE_SCHEMA_MISMATCH',/schema|columns|表头|字段/i],
    ['REFERENCE_ERROR',/is not defined|Cannot access/],['TYPE_ERROR',/not a function|Cannot read properties/]];
  const known=patterns.find(([,re])=>re.test(message));
  return {event:'tab_retry_pending',error_code:known?.[0]??'SOURCE_QUERY_FAILED'};
 }
 return null;
}
