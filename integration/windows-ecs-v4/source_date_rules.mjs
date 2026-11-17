// Explicitly approved 2026-11-05: precision marketing now uses coupon issue date.
export function adaptPrecisionMarketingDate(source){
 const matches=[...source.matchAll(/header:\s*"活动开始日期",\s*presetText:\s*"过去365天",\s*label:\s*"精准营销活动开始日期",/g)];
 if(matches.length!==1)throw Error('precision_marketing_date_anchor_changed');
 const old=matches[0][0],updated=old.replace('"活动开始日期"','"发券日期"').replace('"精准营销活动开始日期"','"精准营销发券日期（2026-11-05授权变更，原为活动开始日期）"');
 return source.replace(old,updated).replaceAll('精准营销活动开始日期未选择','精准营销发券日期未选择');
}

