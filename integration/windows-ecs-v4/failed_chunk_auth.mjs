// Only a new successful source/brand preflight can recover interrupted browser jobs.
export async function confirmFailureAuth({code,brand,started,read,probe,now=Date.now}){
 if(['LOGIN_REQUIRED','APPROVED_BRAND_NOT_AVAILABLE'].includes(code))return false;
 const valid=(p,after)=>p?.verified===true&&(!p.brand||p.brand===brand)&&Number.isFinite(Date.parse(p.at))&&Date.parse(p.at)>=after&&Date.parse(p.at)<=now();
 const initial=await read();
 if(code!=='LOGIN_OR_REPORT_NOT_READY'&&valid(initial,started))return true;
 if(!['CHUNK_TIMEOUT','CHUNK_TERMINATED','LOGIN_OR_REPORT_NOT_READY','SOURCE_SCHEMA_MISMATCH'].includes(code))return false;
 const since=now();
 try{if(!await probe())return false;}catch{return false;}
 const proof=await read();
 return proof?.brand===brand&&valid(proof,since);
}
