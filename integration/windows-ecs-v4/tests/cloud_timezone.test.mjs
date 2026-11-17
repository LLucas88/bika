// Regression for both real collector context creation sites. Browser clock proof
// is recorded separately; these synthetic dates are not source collection data.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';

const source=await fs.readFile(new URL('../unattended_api_collect.mjs',import.meta.url),'utf8');
const calls=[...source.matchAll(/browser\.newContext\((\{.*?\})\)/gs)];
assert.equal(calls.length,2,'both initial and recycled browser contexts must be covered');
const day=(instant,zone)=>{
 const p=Object.fromEntries(new Intl.DateTimeFormat('en-US',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(instant)).map(p=>[p.type,p.value]));
 return `${p.year}-${p.month}-${p.day}`;
};
for(const [index,call] of calls.entries())test(`${index?'recycled':'initial'} context keeps Beijing source-calendar dates`,()=>{
 const options=vm.runInNewContext('('+call[1]+')');
 // Without an override, the verified Linux image uses UTC.
 const zone=options.timezoneId??'UTC';
 assert.equal(day('2026-11-06T17:00:00Z',zone),'2026-11-07');
 assert.equal(day('2026-11-06T15:59:59Z',zone),'2026-11-06');
 assert.equal(day('2026-12-31T16:00:00Z',zone),'2027-01-01');
 assert.equal(options.timezoneId,'Asia/Shanghai');
});
