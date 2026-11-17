"""Short-lived, owner-scoped XLSX jobs in a dedicated Redis/Celery queue.

No source writes or shared session keys; jobs/files expire after ten minutes.
Worker and download independently re-evaluate active user and current grants.
"""
import json,os,logging
from uuid import UUID,uuid4
from urllib.parse import quote
from datetime import datetime,timezone
from celery import Celery
from redis import Redis
from fastapi import Depends,HTTPException,Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import text
from core.authz.identity import authenticated_identity,VerifiedIdentity
from core.authz.authorization import authorized
from core.authz.oidc import identity_engine

PREFIX='bi:collected-export:v1:'
TTL=600
URL=os.getenv('COLLECTED_EXPORT_REDIS_URL','redis://127.0.0.1:6379/15')
celery=Celery('collected_exports',broker=URL)
celery.conf.update(task_default_queue=os.getenv('COLLECTED_EXPORT_QUEUE','collected_exports_v1'),task_serializer='json',accept_content=['json'],
 task_ignore_result=True,worker_prefetch_multiplier=1,task_acks_late=True,task_reject_on_worker_lost=True,
 broker_transport_options={'visibility_timeout':300,'global_keyprefix':PREFIX+'broker:'},task_time_limit=240)

def redis_client():return Redis.from_url(URL,socket_timeout=10,socket_connect_timeout=5)
def key(job):return PREFIX+'job:'+str(job)
def authorize_export(identity,tenant,brand):
    import collected_reports as m
    with identity_engine().connect() as db:
        active=db.execute(text('SELECT 1 FROM bi.user_accounts WHERE id=:id AND oidc_issuer=:i AND oidc_subject=:s AND is_active'),
          {'id':identity.user_id,'i':identity.issuer,'s':identity.subject}).scalar()
    if not active:raise HTTPException(403,'account_inactive')
    with authorized(identity,tenant,'data.export') as (_,__,scope):m.reader.require_brand(scope,brand)
    return m.reader.bound(identity,tenant,brand)

def owned(identity,tenant,brand,batch,job):
    raw=redis_client().get(key(job))
    if not raw:raise HTTPException(404,'export_expired_or_missing')
    d=json.loads(raw)
    if any(d[k]!=str(v) for k,v in [('user_id',identity.user_id),('tenant',tenant),('brand',brand),('batch',batch)]):raise HTTPException(404,'export_expired_or_missing')
    return d

def build_export(tenant,brand,batch,source):
    import collected_reports as m
    from collected_workbook import workbook
    documents=[m.read_document(tenant,source,batch,i) for i in range(1,len(m.TABLES)+1)]
    return workbook(documents)

@celery.task(name='collected.export.generate')
def generate(job):
    job=str(UUID(job));r=redis_client();raw=r.get(key(job))
    if not raw:return
    d=json.loads(raw)
    if d['status'] in ('succeeded','failed'):return
    lock=PREFIX+'lock:'+job
    if not r.set(lock,'1',nx=True,ex=260):return
    try:
        ident=VerifiedIdentity(UUID(d['user_id']),d['issuer'],d['subject'],d['mfa_verified'])
        tenant,brand,batch=(UUID(d[k]) for k in ('tenant','brand','batch'))
        source=authorize_export(ident,tenant,brand)
        d['status']='running';r.set(key(job),json.dumps(d),ex=TTL)
        data=build_export(tenant,brand,batch,source)
        if len(data)>16*1024*1024:raise ValueError('EXPORT_FILE_LIMIT')
        authorize_export(ident,tenant,brand)
        r.set(PREFIX+'file:'+job,data,ex=TTL)
        d['status']='succeeded';r.set(key(job),json.dumps(d),ex=TTL)
        logging.getLogger(__name__).info('collected_export_succeeded job=%s bytes=%s',job,len(data))
    except Exception:
        # No source values, identity, DB URLs or exception payloads in public status/logs.
        r.delete(PREFIX+'file:'+job)
        d['status']='failed';d['error']='export_failed_or_access_changed';r.set(key(job),json.dumps(d),ex=TTL)
        logging.getLogger(__name__).warning('collected_export_failed job=%s',job)
    finally:r.delete(lock)

class JobView(BaseModel):
    job_id:UUID
    status:str
    error:str|None=None

def install(app,prefix,checked):
    @app.post(prefix+'/{tenant}/{brand}/{batch}/exports',status_code=202,response_model=JobView)
    def create(tenant:UUID,brand:UUID,batch:UUID,request:Request,identity=Depends(authenticated_identity)):
        checked(request)
        if request.headers.get('content-length','0')!='0':raise HTTPException(422,'body_not_supported')
        import collected_reports as m
        source=authorize_export(identity,tenant,brand)
        m.snapshot(tenant,source,batch)
        r=redis_client();job=str(uuid4());now=datetime.now(timezone.utc).timestamp()
        # Atomic global capacity and per-user rate limits. Never evict another tenant's artifact.
        ok=r.eval('''redis.call('ZREMRANGEBYSCORE',KEYS[1],'-inf',ARGV[1]);
        if redis.call('ZCARD',KEYS[1])>=4 or redis.call('EXISTS',KEYS[2])==1 then return 0 end;
        redis.call('ZADD',KEYS[1],ARGV[2],ARGV[3]);redis.call('EXPIRE',KEYS[1],1200);
        redis.call('SET',KEYS[2],'1','EX',30);return 1''',2,PREFIX+'capacity',PREFIX+'user:'+str(identity.user_id),now-TTL*2,now,job)
        if not ok:raise HTTPException(429,'export_capacity_or_rate_limit')
        d={'user_id':str(identity.user_id),'issuer':identity.issuer,'subject':identity.subject,'mfa_verified':identity.mfa_verified,
           'tenant':str(tenant),'brand':str(brand),'batch':str(batch),'status':'queued'}
        r.set(key(job),json.dumps(d),ex=TTL)
        try:generate.apply_async(args=[job],expires=TTL)
        except Exception:
            r.delete(key(job));r.zrem(PREFIX+'capacity',job);raise HTTPException(503,'export_queue_unavailable') from None
        return JobView(job_id=UUID(job),status='queued')

    @app.get(prefix+'/{tenant}/{brand}/{batch}/exports/{job}',response_model=JobView)
    def status(tenant:UUID,brand:UUID,batch:UUID,job:UUID,request:Request,identity=Depends(authenticated_identity)):
        checked(request);d=owned(identity,tenant,brand,batch,job);authorize_export(identity,tenant,brand)
        return JobView(job_id=job,status=d['status'],error=d.get('error'))

    @app.get(prefix+'/{tenant}/{brand}/{batch}/exports/{job}/download')
    def download(tenant:UUID,brand:UUID,batch:UUID,job:UUID,request:Request,identity=Depends(authenticated_identity)):
        checked(request);d=owned(identity,tenant,brand,batch,job);authorize_export(identity,tenant,brand)
        if d['status']!='succeeded':raise HTTPException(409,'export_not_ready')
        data=redis_client().get(PREFIX+'file:'+str(job))
        if data is None:raise HTTPException(410,'export_expired')
        from collected_workbook import export_filename
        import collected_reports as m
        with authorized(identity,tenant,'data.export') as (db,_,scope):
            m.reader.require_brand(scope,brand)
            name=db.execute(text('SELECT name FROM bi.brands WHERE id=:id'),{'id':brand}).scalar()
            if not name:raise HTTPException(404,'brand_not_found')
        filename=quote(export_filename(name),safe='')
        return Response(data,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={
          'Content-Disposition':f"attachment; filename=\"brand-export.xlsx\"; filename*=UTF-8''{filename}",'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
