const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
export function loginConfigReady(data){
 const config=data?.data?.result;
 return typeof config?.encrypt==='boolean'&&(!config.encrypt||typeof config.publicKey==='string'&&config.publicKey.length>0);
}
export function validForm(action,b){
 if(!b||typeof b!=='object'||Array.isArray(b))return false;
 const keys=Object.keys(b).sort().join(',');
 if(action==='sms')return keys==='account,password,request_id'&&typeof b.account==='string'&&b.account.trim().length>0&&b.account.length<=128&&typeof b.password==='string'&&b.password.length>0&&b.password.length<=256&&uuid.test(b.request_id);
 if(action==='login')return keys==='code,request_id'&&typeof b.code==='string'&&/^\d{4,8}$/.test(b.code)&&uuid.test(b.request_id);
 return ['retry','cancel'].includes(action)&&keys==='';
}
export function sendAllowance(ledger,id,now){
 const day=new Date(now+8*3600000).toISOString().slice(0,10);
 if(ledger.ids?.includes(id))return {ok:false,code:'REQUEST_ALREADY_HANDLED'};
 if(now-Number(ledger.last||0)<60000)return {ok:false,code:'SMS_COOLDOWN',retry_after:Math.ceil((60000-(now-ledger.last))/1000)};
 if(ledger.day===day&&ledger.count>=15)return {ok:false,code:'SMS_DAILY_LIMIT'};
 return {ok:true,ledger:{day,count:ledger.day===day?ledger.count+1:1,last:now,ids:[...(ledger.ids||[]),id].slice(-64)}};
}
export function sourceError(text){
 if(/滑块|滑动|安全验证|人机|重置密码|新用户/.test(text))return 'SOURCE_EXTRA_VERIFICATION';
 if(/密码|用户名|账号不存在|账户不存在/.test(text))return 'SOURCE_CREDENTIALS_REJECTED';
 if(/验证码.*(错误|无效|过期)|校验码/.test(text))return 'SOURCE_CODE_REJECTED';
 if(/频繁|次数|上限|稍后/.test(text))return 'SOURCE_RATE_LIMIT';
 return 'SOURCE_REQUEST_NOT_CONFIRMED';
}
export function collectingNow(s,now=Date.now()){
 return s?.status==='collecting'&&s.test_only===true&&s.brand==='演示品牌丙'&&now-Date.parse(s.checked_at)>=0&&now-Date.parse(s.checked_at)<2*3600000;
}
