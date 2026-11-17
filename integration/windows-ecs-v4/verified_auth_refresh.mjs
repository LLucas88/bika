import {sourceLoginRequired} from './cloud_failure.mjs';
export async function preserveVerifiedAuth({context,url,brand,listBrands,save,now=Date.now,sleep=ms=>new Promise(r=>setTimeout(r,ms))}){
 if(!context)return false;
 let probe;
 try{
  probe=await context.newPage();
  await probe.goto(url,{waitUntil:'domcontentloaded',timeout:20000});
  if(sourceLoginRequired(probe.url()))return false;
  const frame=probe.frameLocator('iframe#content-frame').frameLocator('iframe.fbi-report-iframe');
  let ok=false;const end=now()+15000;
  while(now()<end){try{if((await listBrands(frame)).includes(brand)){ok=true;break;}}catch{}await sleep(500);}
  if(!ok||sourceLoginRequired(probe.url()))return false;
  await save(context);return true;
 }catch{return false;}finally{if(probe)await probe.close().catch(()=>{});}
}
