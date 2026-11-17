import test from 'node:test';import assert from 'node:assert/strict';import {EventEmitter} from 'node:events';
import {classifyGrowthResponse,attachGrowthFailureGuard} from '../source_query_failure.mjs';
const params={configs:[{type:'condition',config:{value:'演示品牌丙'}}]};
const denied={success:false,code:133009,message:'fixture ODPS-0130013 permission denied'};
test('only verified source permission failure returns fixed diagnostic',()=>{
 assert.deepEqual(classifyGrowthResponse(params,denied,'演示品牌丙'),{status:'failed',error_code:'SOURCE_QUERY_PERMISSION_DENIED',source_code:'133009'});
 for(const b of [{...denied,code:1},{...denied,message:'timeout'},{success:false},{success:true,data:{hasVisibility:false}}])
  assert.notEqual(classifyGrowthResponse(params,b,'演示品牌丙')?.status,'failed');
});
test('wrong or ambiguous brand is never classified as target failure',()=>{
 for(const configs of [[],[{type:'condition',config:{value:'演示品牌甲'}}],[...params.configs,...params.configs],
  [...params.configs,{type:'condition',config:{value:'演示品牌甲'}}],[...params.configs,{type:'condition',config:{value:['演示品牌丙']}}]])
 assert.equal(classifyGrowthResponse({configs},denied,'演示品牌丙'),null);
});
test('guard checks only the active growth card and never treats failure as empty',async()=>{
 const page=new EventEmitter(),guard=attachGrowthFailureGuard(page,'演示品牌丙');
 const req={url:()=> 'https://quark.alibaba.com/fbi/.json?event_submit_doGetWidgetData=1&_widgetId=mmpuws7hx_ayrppt',
 method:()=> 'POST',postData:()=>new URLSearchParams({params:JSON.stringify(params)}).toString()};
 page.emit('request',req);page.emit('response',{request:()=>req,json:async()=>denied});
 const scope={section:'会员成长',tab:'会员等级人群消费力',cards:[{id:'mmpuws7hx_ayrppt'}]};
 await guard.assert({...scope,section:'其他'});await guard.assert({...scope,cards:[]});
 await assert.rejects(guard.assert(scope),/^Error: SOURCE_QUERY_PERMISSION_DENIED$/);
 const newer={...req};page.emit('request',newer);page.emit('response',{request:()=>newer,json:async()=>({success:true,data:{pollKey:'fixture'}})});
 await guard.assert(scope);
});
test('late older failure cannot override a newer successful request',async()=>{
 const page=new EventEmitter(),guard=attachGrowthFailureGuard(page,'演示品牌丙');
 const make=()=>({url:()=> 'https://quark.alibaba.com/fbi/.json?event_submit_doGetWidgetData=1&_widgetId=mmpuws7hx_ayrppt',method:()=> 'POST',postData:()=>new URLSearchParams({params:JSON.stringify(params)}).toString()});
 const old=make(),fresh=make();page.emit('request',old);page.emit('request',fresh);
 page.emit('response',{request:()=>fresh,json:async()=>({success:true,data:{}})});
 page.emit('response',{request:()=>old,json:async()=>denied});
 await guard.assert({section:'会员成长',tab:'会员等级人群消费力',cards:[{id:'mmpuws7hx_ayrppt'}]});
});
