import json,sys
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'integration/cloud-reader'))

def test_release_queue_is_configurable_without_changing_artifact_namespace(monkeypatch):
 import importlib
 import collected_export_jobs as m
 original=m.PREFIX
 with monkeypatch.context() as scoped:
  scoped.setenv('COLLECTED_EXPORT_QUEUE','collected_exports_candidate_test')
  importlib.reload(m)
  try:
   assert m.celery.conf.task_default_queue=='collected_exports_candidate_test'
   assert m.PREFIX==original
  finally:
   scoped.delenv('COLLECTED_EXPORT_QUEUE')
   importlib.reload(m)

def test_download_job_requires_owner_tenant_brand_and_batch(monkeypatch):
 import collected_export_jobs as m
 ids=[uuid4() for _ in range(5)];user,t,b,batch,job=ids
 record={'user_id':str(user),'tenant':str(t),'brand':str(b),'batch':str(batch),'status':'succeeded'}
 monkeypatch.setattr(m,'redis_client',lambda:SimpleNamespace(get=lambda k:json.dumps(record).encode()))
 assert m.owned(SimpleNamespace(user_id=user),t,b,batch,job)['status']=='succeeded'
 for args in [(uuid4(),t,b,batch),(user,uuid4(),b,batch),(user,t,uuid4(),batch),(user,t,b,uuid4())]:
  with pytest.raises(HTTPException) as e:m.owned(SimpleNamespace(user_id=args[0]),*args[1:],job)
  assert e.value.status_code==404

def test_worker_reauthorizes_before_build_and_before_publishing(monkeypatch):
 import collected_export_jobs as m
 from core.authz.identity import VerifiedIdentity
 ident=VerifiedIdentity(uuid4(),'https://test.invalid','subject',False)
 calls=[];record={'user_id':str(ident.user_id),'issuer':ident.issuer,'subject':ident.subject,'mfa_verified':False,'tenant':str(uuid4()),'brand':str(uuid4()),'batch':str(uuid4()),'status':'queued'}
 class Redis:
  def get(self,k):return json.dumps(record).encode()
  def set(self,*a,**k):calls.append(('set',a));return True
  def delete(self,*a):pass
 monkeypatch.setattr(m,'redis_client',lambda:Redis())
 def auth(*args):
  calls.append(('auth',))
  if sum(c[0]=='auth' for c in calls)==2:raise HTTPException(403,'revoked')
  return 'source'
 monkeypatch.setattr(m,'authorize_export',auth)
 monkeypatch.setattr(m,'build_export',lambda *args:b'PKtest')
 m.generate.run(str(uuid4()))
 assert sum(c[0]=='auth' for c in calls)==2
 assert not any(c[0]=='set' and ':file:' in c[1][0] for c in calls)
 assert any('failed' in str(c) for c in calls)
