import {test} from 'node:test';import assert from 'node:assert/strict';
import {preserveVerifiedAuth} from '../verified_auth_refresh.mjs';
for(const [name,url,brands,throws,expected] of [
 ['authenticated brand','https://xy.ele.me/report',['演示品牌丙'],false,true],
 ['login redirect','https://xy.ele.me/login',[],false,false],
 ['missing brand','https://xy.ele.me/report',['other'],false,false],
 ['report timeout','https://xy.ele.me/report',[],true,false]
])test(name,async()=>{
 let saved=0,closed=0,time=0;
 const frame={frameLocator(){return frame;}};
 const page={goto:async()=>{},url:()=>url,frameLocator:()=>frame,close:async()=>{closed++;}};
 const result=await preserveVerifiedAuth({context:{newPage:async()=>page},url:'https://xy.ele.me/report',brand:'演示品牌丙',
 listBrands:async()=>{if(throws)throw Error('timeout');return brands;},save:async()=>{saved++;},now:()=>time,sleep:async ms=>{time+=ms;}});
 assert.equal(result,expected);assert.equal(saved,expected?1:0);assert.equal(closed,1);
});
test('session lost during verification is never saved',async()=>{
 let saved=0,checks=0;const frame={frameLocator(){return frame;}};
 const page={goto:async()=>{},url:()=>++checks===1?'https://xy.ele.me/report':'https://xy.ele.me/login',frameLocator:()=>frame,close:async()=>{}};
 assert.equal(await preserveVerifiedAuth({context:{newPage:async()=>page},url:'https://xy.ele.me/report',brand:'演示品牌丙',listBrands:async()=>['演示品牌丙'],save:async()=>{saved++;}}),false);assert.equal(saved,0);
});
