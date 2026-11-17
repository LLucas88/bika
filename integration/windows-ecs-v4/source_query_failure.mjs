// Fail closed on a current, source-observed permission rejection.
// No source response text, SQL, credentials, or query parameters are retained.
import {sourceBrands,assertSourceBrand} from './source_brands.mjs';
const widget='mmpuws7hx_ayrppt';
export function classifyGrowthResponse(params,body,brand){
 assertSourceBrand(brand);
 const conditions=Array.isArray(params?.configs)?params.configs.filter(c=>c.type==='condition'):[];
 const values=conditions.map(c=>c.config?.value);
 if(values.filter(v=>v===brand).length!==1||values.filter(v=>sourceBrands.includes(v)).length!==1||
    values.some(v=>Array.isArray(v)&&v.some(x=>sourceBrands.includes(x))))return null;
 if(body?.success===true)return {status:body.data?.pollKey?'pending':'other'};
 if(body?.success!==false||String(body.code)!=='133009')return null;
 const text=JSON.stringify(Object.fromEntries(Object.entries(body).filter(([k])=>/error|message|msg|exception/i.test(k))));
 if(!/ODPS-0130013|ODPS-0420095/i.test(text)||!/permission|privilege|access\s*denied|权限/i.test(text))return null;
 return {status:'failed',error_code:'SOURCE_QUERY_PERMISSION_DENIED',source_code:'133009'};
}
export function attachGrowthFailureGuard(page,brand){
 assertSourceBrand(brand);
 const pending=new Set(),order=new WeakMap();let sequence=0,latest=null;
 const onRequest=req=>order.set(req,++sequence);
 const onResponse=res=>{
  const req=res.request();let u;
  try{u=new URL(req.url());}catch{return;}
  if(u.hostname!=='quark.alibaba.com'||u.pathname!=='/fbi/.json'||!u.searchParams.has('event_submit_doGetWidgetData')||
     u.searchParams.get('_widgetId')!==widget||req.method()!=='POST')return;
  const task=(async()=>{
   try{
    const params=JSON.parse(new URLSearchParams(req.postData()).get('params')||'{}'),body=await res.json();
    const result=classifyGrowthResponse(params,body,brand),index=order.get(req);
    if(result&&Number.isSafeInteger(index)&&(!latest||index>=latest.index))latest={...result,index};
   }catch{/* Ambiguous responses stay on the existing strict collection path. */}
  })();pending.add(task);task.finally(()=>pending.delete(task));
 };
 page.on('request',onRequest);page.on('response',onResponse);
 return {async assert(value){
  if(value?.section!=='会员成长'||value.tab!=='会员等级人群消费力'||
     !value.cards?.some(c=>c.id===widget))return;
  await Promise.allSettled([...pending]);
  if(latest?.status==='failed')throw Error(latest.error_code);
 }};
}
