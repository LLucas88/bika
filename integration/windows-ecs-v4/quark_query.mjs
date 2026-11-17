// Follow the source page's observed GetWidgetData polling protocol.
// Never turn an error, permission denial, timeout, or missing page into an empty table.
export async function queryUntilComplete(fetchOnce,{sleep=ms=>new Promise(r=>setTimeout(r,ms)),now=Date.now,timeoutMs=60000,maxAttempts=31}={}){
 const deadline=now()+timeoutMs;
 let pollKey;
 for(let attempt=0;attempt<maxAttempts;attempt++){
  const remaining=deadline-now();
  if(remaining<=0)throw Error('source_query_pending_timeout');
  const response=await fetchOnce(Math.min(30000,remaining),pollKey);
  if(response?.success!==true||response.data?.hasVisibility!==true||!response.data?.pollKey)return response;
  pollKey=response.data.pollKey;
  if(attempt+1===maxAttempts)break;
  await sleep(Math.min(2000,Math.max(0,deadline-now())));
 }
 throw Error('source_query_pending_timeout');
}
