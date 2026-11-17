import test from 'node:test';import assert from 'node:assert/strict';
import {adaptPrecisionMarketingDate} from '../source_date_rules.mjs';
const old='header: "活动开始日期",\n      presetText: "过去365天",\n      label: "精准营销活动开始日期",';
test('only approved date rule changes; range and unrelated tabs stay intact',()=>{
 const other='header: "统计日期", presetText: "过去90天"';
 const result=adaptPrecisionMarketingDate(old+'\n'+other);
 assert(result.includes('header: "发券日期"'));assert(result.includes('presetText: "过去365天"'));assert(result.includes(other));assert(result.includes('原为活动开始日期'));
});
test('changed or ambiguous original rule is rejected',()=>{
 assert.throws(()=>adaptPrecisionMarketingDate('other'),/anchor_changed/);assert.throws(()=>adaptPrecisionMarketingDate(old+old),/anchor_changed/);
});
test('Windows source line endings are preserved and supported',()=>{
 const result=adaptPrecisionMarketingDate(old.replaceAll('\n','\r\n'));
 assert(result.includes('header: "发券日期",\r\n'));assert(result.includes('过去365天'));
});
