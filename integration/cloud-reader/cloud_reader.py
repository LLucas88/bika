"""Read-only bridge to isolated, immutable collection snapshots; no arbitrary SQL."""
import hashlib, json, os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID
from datetime import datetime
from typing import Any, Literal
from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import text
from core.authz.identity import authenticated_identity
from core.authz.authorization import authorized
from core.authz.oidc import install_auth
from core.config import settings
from metrics_api import engine
from oidc_metrics import Binding, source_brand

def sheet_key(name):return hashlib.sha256(name.encode()).hexdigest()
def validate_query(keys, allowed):
 keys=list(keys)
 if len(keys)!=len(set(keys)) or set(keys)-allowed:raise HTTPException(422,'invalid_query')
def require_brand(scope, brand):
 if brand not in scope.brands:raise HTTPException(403,'full_brand_scope_required')

class Brand(BaseModel):
 tenant_id: UUID
 brand_id: UUID
 name: str
class Sheet(BaseModel):
 key: str
 name: str
 rows: int | None
 status: Literal['complete','unavailable']
 reason: str | None = None
 source_empty: bool
class Snapshot(BaseModel):
 test_only: Literal[True] = True
 batch_id: UUID | None = None
 captured_at: datetime | None = None
 sheets: list[Sheet]
class DataRow(BaseModel):
 row_number: int
 cells: list[dict[str,Any]]
class Page(BaseModel):
 test_only: Literal[True] = True
 batch_id: UUID
 captured_at: datetime
 sheet: Sheet
 names: list[str]
 display_names: list[str]
 source_columns: list[dict[str,Any]]
 offset: int
 limit: int
 rows: list[DataRow]
 has_more: bool

@contextmanager
def read_scope(tenant,source):
 with engine().begin() as db:
  db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
  db.execute(text("SET LOCAL statement_timeout='5s'"))
  role=db.execute(text("SELECT current_user,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) FROM pg_roles r WHERE rolname=current_user")).one()
  if role[0]!='bi_v4_metrics' or any(role[1:]):raise HTTPException(503,'restricted_metrics_role_required')
  db.execute(text("SELECT set_config('app.tenant_id',:t,true),set_config('app.brand_id',:b,true)"),{'t':str(tenant),'b':source})
  yield db

def describe(s):
 h=s['headers'];missing=h.get('collection_status')=='unavailable'
 return Sheet(key=sheet_key(s['sheet_name']),name=s['sheet_name'],rows=None if missing else s['row_count'],
              status='unavailable' if missing else 'complete',reason=h.get('reason_code'),source_empty=h.get('source_empty') is True)

def latest(tenant,source):
 with read_scope(tenant,source) as db:
  b=db.execute(text("""SELECT r.last_batch AS batch_id,b.captured_at FROM ingest.api_table_routes r
    JOIN ingest.batches b ON b.id=r.last_batch WHERE r.feed='quark_all_v1' AND b.status='succeeded'""")).mappings().first()
  if not b:return Snapshot(sheets=[])
  sheets=db.execute(text('SELECT sheet_name,headers,row_count FROM ingest.api_table_sheets WHERE batch_id=:b ORDER BY sheet_name'),{'b':b['batch_id']}).mappings()
  return Snapshot(**b,sheets=[describe(s) for s in sheets])

def page(tenant,source,batch,key,offset,limit):
 with read_scope(tenant,source) as db:
  b=db.execute(text("""SELECT b.id,b.captured_at FROM ingest.batches b JOIN ingest.api_table_runs a ON a.batch_id=b.id
   JOIN ingest.api_table_routes r ON r.collector_id=a.collector_id
   WHERE b.id=:b AND b.status='succeeded' AND r.feed='quark_all_v1' AND b.feed=r.feed"""),{'b':batch}).mappings().first()
  if not b:raise HTTPException(404,'snapshot_not_found')
  sheets=db.execute(text('SELECT sheet_name,headers,row_count FROM ingest.api_table_sheets WHERE batch_id=:b'),{'b':batch}).mappings()
  s=next((dict(s) for s in sheets if sheet_key(s['sheet_name'])==key),None)
  if not s:raise HTTPException(404,'sheet_not_found')
  desc=describe(s);h=s['headers']
  rows=[] if desc.status=='unavailable' else [dict(r) for r in db.execute(text("""SELECT row_number,cells FROM ingest.api_table_rows
    WHERE batch_id=:b AND sheet_name=:s ORDER BY row_number LIMIT :n OFFSET :o"""),{'b':batch,'s':s['sheet_name'],'n':limit,'o':offset}).mappings()]
  return Page(batch_id=batch,captured_at=b['captured_at'],sheet=desc,names=h.get('names',[]),display_names=h.get('display_names',[]),
              source_columns=h.get('source_columns',[]),offset=offset,limit=limit,rows=rows,has_more=desc.rows is not None and offset+len(rows)<desc.rows)

app=FastAPI(title='Isolated cloud data reader',version='1.0.0',docs_url=None,redoc_url=None,openapi_url='/v1/openapi.json')
app.state.service='api'
install_auth(app)
@app.middleware('http')
async def safe_http(request,call_next):
 if request.method not in ('GET','HEAD') and request.headers.get('origin')!=settings().app_origin:
  return JSONResponse({'detail':'origin_rejected'},status_code=403)
 if request.headers.get('authorization'):
  return JSONResponse({'detail':'bearer_not_supported'},status_code=422)
 try:response=await call_next(request)
 except Exception:
  return JSONResponse({'detail':'reader_unavailable'},status_code=503,headers={'Cache-Control':'no-store'})
 response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
 return response
@app.get('/health/live')
def live():return {'status':'alive'}
@app.get('/access')
def access():return RedirectResponse('/reports/cloud',302)
@app.get('/v1/brands',response_model=list[Brand])
def brands(request:Request,identity=Depends(authenticated_identity)):
 validate_query(request.query_params.keys(),set())
 data=json.loads(Path(os.environ['V4_OIDC_BINDINGS_FILE']).read_text())
 result=[]
 for raw in data['bindings']:
  b=Binding.model_validate(raw)
  try:
   source_brand(b.tenant_id,b.brand_id)
   with authorized(identity,b.tenant_id,'data.query') as (db,_,scope):
    require_brand(scope,b.brand_id)
    name=db.execute(text('SELECT name FROM bi.brands WHERE id=:id'),{'id':b.brand_id}).scalar()
    if name:result.append(Brand(tenant_id=b.tenant_id,brand_id=b.brand_id,name=name))
  except HTTPException as e:
   if e.status_code==403:continue
   raise
 return result
def bound(identity,tenant,brand):
 with authorized(identity,tenant,'data.query') as (_,context,scope):
  require_brand(scope,brand)
  return source_brand(context.selected_tenant_id,brand)
@app.get('/v1/tenants/{tenant}/brands/{brand}/sheets',response_model=Snapshot)
def sheets(tenant:UUID,brand:UUID,request:Request,identity=Depends(authenticated_identity)):
 validate_query([k for k,v in request.query_params.multi_items()],set())
 return latest(tenant,bound(identity,tenant,brand))
@app.get('/v1/tenants/{tenant}/brands/{brand}/sheets/{key}',response_model=Page)
def rows(tenant:UUID,brand:UUID,key:str,request:Request,batch:UUID,offset:int=Query(0,ge=0,le=1000000),
         limit:int=Query(50,ge=1,le=100),identity=Depends(authenticated_identity)):
 validate_query([k for k,v in request.query_params.multi_items()],{'batch','offset','limit'})
 if len(key)!=64 or any(c not in '0123456789abcdef' for c in key):raise HTTPException(422,'invalid_sheet')
 return page(tenant,bound(identity,tenant,brand),batch,key,offset,limit)
