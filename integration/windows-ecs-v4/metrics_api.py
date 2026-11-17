"""P4 isolated daily source values. No production login, exports or arbitrary aggregation."""
import hashlib
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import APIKeyCookie
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from crm_parser import HEADERS

MetricKey = Literal[tuple(HEADERS[3:])]
COOKIE = '__Host-bi_v4_test'
app = FastAPI(title='CRM brand daily isolated API', version='1.0.0', docs_url=None, redoc_url=None, openapi_url=None)
session_cookie = APIKeyCookie(name=COOKIE,auto_error=False,description='Operator-issued short-lived isolated test session; not a collector token or production login')


class Query(BaseModel):
    model_config = ConfigDict(extra='forbid')
    brand_id: str = Field(pattern=r'^[0-9]{1,20}$')
    date_from: date
    date_to: date
    metrics: list[MetricKey] = Field(min_length=1,max_length=22)
    version: Literal[1] = 1

    @model_validator(mode='after')
    def period(self):
        if not 0 < (self.date_to-self.date_from).days <= 93:
            raise ValueError('Use [from,to), at most 93 days')
        if len(self.metrics)!=len(set(self.metrics)):
            raise ValueError('Duplicate metrics')
        return self


class DailyRow(BaseModel):
    day: date
    values: dict[MetricKey,str]
    batch_id: UUID
    captured_at: datetime


class Result(BaseModel):
    test_only: Literal[True] = True
    publication: Literal['isolated_only'] = 'isolated_only'
    grain: Literal['brand_day'] = 'brand_day'
    metric_version: Literal[1] = 1
    mapping_version: Literal['crm-brand-day-v1'] = 'crm-brand-day-v1'
    timezone: Literal['Asia/Shanghai'] = 'Asia/Shanghai'
    brand_id: str
    date_from: date
    date_to_exclusive: date
    source_of_truth: Literal['CRM-品牌近60天日维度'] = 'CRM-品牌近60天日维度'
    source_warning: Literal['date_filter_refresh_unconfirmed_90_day_test_sample'] = 'date_filter_refresh_unconfirmed_90_day_test_sample'
    numeric_encoding: Literal['decimal_string'] = 'decimal_string'
    units: dict[MetricKey,str]
    data_as_of: datetime | None
    freshness: Literal['stale','recent','unknown']
    data_status: Literal['has_data','no_data']
    missing_days: int
    rows: list[DailyRow]


@lru_cache
def engine():
    path=os.getenv('V4_METRICS_DSN_FILE')
    dsn=Path(path).read_text().strip() if path else os.environ['V4_METRICS_DSN']
    return create_engine(dsn.replace('postgresql://','postgresql+psycopg://',1),pool_size=2,max_overflow=0,
                         pool_timeout=3,pool_pre_ping=True,hide_parameters=True,connect_args={'connect_timeout':5})


@app.middleware('http')
async def private_response(request, call_next):
    if request.method not in ('GET','POST'):
        response=JSONResponse({'detail':'method_not_allowed'},status_code=405)
    elif request.headers.get('origin') or request.headers.get('sec-fetch-site')=='cross-site':
        response=JSONResponse({'detail':'cross_origin_disabled_for_isolated_api'},status_code=403)
    elif request.method=='POST':
        # Bound even chunked bodies before Pydantic parsing; proxy also enforces this limit.
        data=bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data)>8192:
                return JSONResponse({'detail':'request_too_large'},413,headers={'Cache-Control':'no-store'})
        request._body=bytes(data)
        response=await call_next(request)
    else:
        response=await call_next(request)
    response.headers['Cache-Control']='no-store, private'
    response.headers['Pragma']='no-cache'
    response.headers['X-Content-Type-Options']='nosniff'
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({'detail':'invalid_controlled_query'},422)


@app.exception_handler(SQLAlchemyError)
async def unavailable(request, exc):
    return JSONResponse({'detail':'metrics_unavailable'},503)


def token(request):
    raw=request.cookies.get(COOKIE,'')
    if not 40<=len(raw)<=128 or request.headers.get('authorization'):
        raise HTTPException(401,'isolated_session_required')
    return hashlib.sha256(raw.encode()).hexdigest()


def unit(key):
    if '占比' in key:
        return 'source_ratio'
    if key=='订单量' or '订单量' in key:
        return 'source_order_count'
    if '人数' in key:
        return 'source_person_count'
    return 'unconfirmed_source_unit'


@app.post('/v1/bi/tenants/{tenant_id}/crm-brand-day/query',response_model=Result)
def query(tenant_id: UUID, body: Query, request: Request, _session: str | None = Depends(session_cookie)):
    digest=token(request)
    if request.query_params:
        raise HTTPException(422,'unexpected_query_parameters')
    with engine().begin() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        db.execute(text("SET LOCAL statement_timeout='3s'"))
        role=db.execute(text("SELECT current_user,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) FROM pg_roles r WHERE rolname=current_user")).one()
        if role[0]!='bi_v4_metrics' or any(role[1:]):
            raise HTTPException(503,'restricted_metrics_role_required')
        if not db.execute(text('SELECT ingest.resolve_bi_test_session(:hash)'),{'hash':digest}).scalar():
            raise HTTPException(401,'invalid_session')
        if not db.execute(text('SELECT ingest.authorize_bi_test(:hash,:tenant,:brand)'),{'hash':digest,'tenant':tenant_id,'brand':body.brand_id}).scalar():
            raise HTTPException(403,'scope_denied')
        return read_rows(db, tenant_id, body)


def read_rows(db, tenant_id, body):
    db.execute(text("SELECT set_config('app.tenant_id',:tenant,true),set_config('app.brand_id',:brand,true)"),{'tenant':str(tenant_id),'brand':body.brand_id})
    records=db.execute(text('''SELECT day,metrics::text,batch_id,captured_at FROM ingest.crm_current
        WHERE tenant_id=:tenant AND brand_id=:brand AND day>=:start AND day<:end AND test_only
        ORDER BY day LIMIT 93'''),{'tenant':tenant_id,'brand':body.brand_id,'start':body.date_from,'end':body.date_to}).all()
    rows=[]
    for day,metrics,batch,captured in records:
        values=json.loads(metrics,parse_float=Decimal)
        if any(k not in values or not isinstance(values[k],(int,Decimal)) for k in body.metrics):
            raise HTTPException(503,'stored_schema_mismatch')
        rows.append({'day':day,'values':{k:str(values[k]) for k in body.metrics},'batch_id':batch,'captured_at':captured})
    as_of=max((r['captured_at'] for r in rows),default=None)
    return Result(brand_id=body.brand_id,date_from=body.date_from,date_to_exclusive=body.date_to,
                  units={k:unit(k) for k in body.metrics},rows=rows,data_as_of=as_of,
                  freshness='unknown' if as_of is None else ('stale' if (datetime.now(timezone.utc)-as_of).total_seconds()>36*3600 else 'recent'),
                  data_status='has_data' if rows else 'no_data',missing_days=(body.date_to-body.date_from).days-len(rows))


def read_isolated(tenant_id, body):
    """Trusted server caller only: identity and full-brand authorization must precede this."""
    with engine().begin() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        db.execute(text("SET LOCAL statement_timeout='3s'"))
        role=db.execute(text("SELECT current_user,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) FROM pg_roles r WHERE rolname=current_user")).one()
        if role[0]!='bi_v4_metrics' or any(role[1:]):
            raise HTTPException(503,'restricted_metrics_role_required')
        return read_rows(db, tenant_id, body)
