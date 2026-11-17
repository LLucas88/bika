// Anonymous read-only source preflight. Never submits an account, password or SMS request.
import {createRequire} from 'node:module';
import {prepareLogin} from '../source_form_adapter.mjs';
const {chromium}=createRequire('/collector/package.json')('playwright-core');
let adapter;
try{
 adapter=await prepareLogin({chromium,saveCandidate:async()=>{throw Error('PREFLIGHT_MUST_NOT_SAVE');}});
 const result=await adapter.inspect();
 if(!Object.values(result).every(v=>v===true))throw Error('PREFLIGHT_FAILED');
 console.log(JSON.stringify({anonymous_preflight:result,sms_sent:false,credentials_submitted:false}));
}catch(e){console.log(JSON.stringify({anonymous_preflight:false,code:['SOURCE_CONFIG_NOT_READY','SOURCE_UNAVAILABLE','PREFLIGHT_FAILED'].includes(e.message)?e.message:'PREFLIGHT_FAILED'}));process.exitCode=1;}
finally{await adapter?.close();}
