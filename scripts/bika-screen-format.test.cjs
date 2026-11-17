const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),ts=require('typescript');
const compiled=ts.transpileModule(fs.readFileSync('apps/web/src/app/reports/_bika/screen-format.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
const exported={};new Function('exports',compiled)(exported);const {screenFormat,screenGMV}=exported;
test('two decimals retain null vs zero and suppress floating tails',()=>{
 assert.equal(screenFormat(null),'—');assert.equal(screenFormat(0),'0.00');assert.equal(screenFormat('14457.419999999986'),'14,457.42');assert.equal(screenFormat('0.2302',true),'23.02%');
});
test('GMV unit changes at one hundred million including exact boundary',()=>{
 assert.equal(screenGMV('1234567.89'),'139.42万');assert.equal(screenGMV('12000000'),'1,200.00万');assert.equal(screenGMV('99999999'),'10,000.00万');assert.equal(screenGMV('100000000'),'1.00亿');assert.equal(screenGMV('120000000'),'1.20亿');assert.equal(screenGMV(null),'—');
});
