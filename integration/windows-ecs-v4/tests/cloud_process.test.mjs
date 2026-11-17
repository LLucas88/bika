import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {boundedCommand,safeCollectorProgress,childExitFailure} from '../cloud_process.mjs';

test('forced signal exit is retryable, never mistaken for a still collecting status',()=>{
 assert.equal(childExitFailure(null,'SIGKILL'),'CHUNK_TERMINATED');
 assert.equal(childExitFailure(null,'SIGTERM'),'CHUNK_TERMINATED');
 assert.equal(childExitFailure(124,null),'CHUNK_TIMEOUT');
 assert.equal(childExitFailure(137,null),'CHUNK_TERMINATED');
 assert.equal(childExitFailure(2,null),'COLLECTION_FAILED');
 assert.equal(childExitFailure(0,null),null);
});

test('Linux forced-kill deadline reports the signal to retry classification',{skip:process.platform!=='linux'},async()=>{
 const command=boundedCommand(process.execPath,['-e',"process.on('SIGTERM',()=>{});setInterval(()=>{},1000);"],1);
 const p=spawn(command.command,command.args,{stdio:'ignore'});
 const result=await new Promise((resolve,reject)=>{p.once('error',reject);p.once('exit',(code,signal)=>resolve({code,signal}));});
 assert.equal(childExitFailure(result.code,result.signal),'CHUNK_TERMINATED');
});

test('child deadline is finite and process-group aware',()=>{
 const c=boundedCommand('/node',['script','approved']);
 assert.deepEqual(c,{command:'/usr/bin/timeout',args:['--signal=TERM','--kill-after=5s','720s','/node','script','approved']});
 for(const seconds of [0,-1,721,Infinity,1.5])assert.throws(()=>boundedCommand('/node',[],seconds));
});
test('progress records only known tab names and counters, never source error text',()=>{
 const allowed=new Set(['会员成长|会员等级人群消费力']);
 assert.deepEqual(safeCollectorProgress('[1/32] 采集 会员成长|会员等级人群消费力（第 2 次）',allowed),{event:'tab_started',tab:'会员成长|会员等级人群消费力',attempt:2});
 assert.deepEqual(safeCollectorProgress('  竞对进度 9/17：private-name',allowed),{event:'competitor_progress',completed:9,total:17});
 assert.deepEqual(safeCollectorProgress('  失败原因：private-token',allowed),{event:'tab_retry_pending',error_code:'SOURCE_QUERY_FAILED'});
 assert.equal(safeCollectorProgress('private-token',allowed),null);
 assert.equal(safeCollectorProgress('[1/32] 采集 secret（第 2 次）',allowed),null);
});
test('Linux deadline terminates both collector and its browser-like descendant',{skip:process.platform!=='linux'},async()=>{
 const script=`const {spawn}=require('node:child_process');const child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{stdio:'ignore'});console.log(child.pid);setInterval(()=>{},1000);`;
 const command=boundedCommand(process.execPath,['-e',script],1);let out='';
 const child=spawn(command.command,command.args,{stdio:['ignore','pipe','ignore']});child.stdout.on('data',v=>{out+=v;});
 const exit=await new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',resolve);});
 assert.equal(exit,124);
 const pid=Number(out.trim());assert(Number.isSafeInteger(pid)&&pid>1);
 try{const stat=fs.readFileSync('/proc/'+pid+'/stat','utf8');assert.equal(stat.split(') ')[1][0],'Z');}catch(error){if(error.code!=='ENOENT')throw error;}
});

test('source diagnostics expose only fixed codes',()=>{
 assert.deepEqual(safeCollectorProgress('  失败原因：采集超时｜secret URL',new Set()),{event:'tab_retry_pending',error_code:'SOURCE_TIMEOUT'});
 assert.deepEqual(safeCollectorProgress('  失败原因：recycled_competitor_scope_changed',new Set()),{event:'tab_retry_pending',error_code:'RECYCLED_SCOPE_CHANGED'});
});
