import fs from 'node:fs';
import crypto from 'node:crypto';
const key=()=>fs.readFileSync('/run/secrets/session_key');
export function seal(text,k){
 const iv=crypto.randomBytes(12),c=crypto.createCipheriv('aes-256-gcm',k,iv);
 const ciphertext=Buffer.concat([c.update(text,'utf8'),c.final()]);
 return JSON.stringify({v:1,iv:iv.toString('base64'),tag:c.getAuthTag().toString('base64'),data:ciphertext.toString('base64')});
}
export function open(text,k){
 const x=JSON.parse(text);if(x.v!==1)throw Error('unsupported_encrypted_session');
 const d=crypto.createDecipheriv('aes-256-gcm',k,Buffer.from(x.iv,'base64'));d.setAuthTag(Buffer.from(x.tag,'base64'));
 return Buffer.concat([d.update(Buffer.from(x.data,'base64')),d.final()]).toString('utf8');
}
export const protectTextForCurrentUser=text=>seal(text,key());
export const unprotectTextForCurrentUser=text=>open(text,key());
