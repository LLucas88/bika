// Atomic encrypted-state publication. All writers share the same lock protocol.
import fs from 'node:fs/promises';import crypto from 'node:crypto';
export async function fingerprint(file){try{return crypto.createHash('sha256').update(await fs.readFile(file)).digest('hex');}catch(e){if(e.code==='ENOENT')return null;throw e;}}
export async function publishAuth(candidate,target,expected){
 const lock=target+'.lock',until=Date.now()+10000;
 while(true){try{await fs.mkdir(lock,{mode:0o700});break;}catch(e){if(e.code!=='EEXIST'||Date.now()>until)throw Error('AUTH_STATE_LOCK_BUSY');await new Promise(r=>setTimeout(r,30));}}
 const tmp=target+'.'+crypto.randomUUID()+'.partial';
 try{
  if(expected!==null&&await fingerprint(target)!==expected)return false;
  await fs.copyFile(candidate,tmp);await fs.chmod(tmp,0o600);await fs.rename(tmp,target);return true;
 }finally{await fs.unlink(tmp).catch(()=>{});await fs.rmdir(lock);}
}
