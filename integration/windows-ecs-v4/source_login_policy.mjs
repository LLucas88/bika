export const ORIGIN='https://192.0.2.17';
export const EMAIL='operator1@example.invalid';
export function allowedRequest(req, subject) {
 return Boolean(subject) && req.headers['x-forwarded-email']===EMAIL && req.headers['x-forwarded-user']===subject;
}
export function allowedMutation(req) {
 return req.method==='POST' && req.headers.origin===ORIGIN && req.headers['x-source-action']==='1' && req.headers['content-type']==='application/json';
}
export function validAction(a) {
 if (!a || typeof a!=='object' || Array.isArray(a)) return false;
 if(a.kind==='click')return Number.isInteger(a.x)&&Number.isInteger(a.y)&&a.x>=0&&a.x<1280&&a.y>=0&&a.y<900;
 if(a.kind==='drag')return Array.isArray(a.points)&&a.points.length>=2&&a.points.length<=64&&a.points.every(p=>validAction({kind:'click',x:p?.x,y:p?.y}));
 if(a.kind==='text')return typeof a.text==='string'&&a.text.length>0&&a.text.length<=256&&!/[\x00-\x08\x0b-\x1f]/.test(a.text);
 if(a.kind==='key')return ['Tab','Shift+Tab','Enter','Backspace','Delete','ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Escape'].includes(a.key);
 return false;
}
