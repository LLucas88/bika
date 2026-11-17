"""Opt-in local report query adapter. No upload or arbitrary SQL endpoint."""
from uuid import UUID, uuid4
import os
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from analysis import catalog, analyze
from presentation import present, PresentationView, csv_export
from fastapi.responses import Response
from fastapi import Depends, HTTPException, Query
from sqlalchemy import text
from core.http import create_app
from core.authz.identity import authenticated_identity
from core.authz.authorization import authorized
from core.authz.routes import audit
from core.authz.oidc import identity_engine
from report_security import verify_report_identity

app = create_app('api')


def report_identity(identity=Depends(authenticated_identity)):
    return verify_report_identity(identity, enforce_mfa=os.environ.get('REPORT_REQUIRE_MFA') == '1')


def document(db, tenant, index):
    rows = db.execute(text("SELECT document || jsonb_build_object('snapshot_id',batch_hash,'imported_at',imported_at) FROM bi_report.sheets WHERE tenant_id=:t AND sheet_index=:i"),
                      {'t': tenant, 'i': index}).scalars().all()
    if not rows:
        raise HTTPException(404, 'sheet_not_found')
    if len(rows) != 1:
        raise HTTPException(409, 'ambiguous_snapshot')
    return rows[0]


def full(scope):
    if not scope.tenant:
        raise HTTPException(403, 'full_report_scope_required')


class Widget(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sheet: int = Field(ge=1, le=512)
    dimension: int = Field(ge=0, le=511)
    metric: int = Field(ge=0, le=511)
    chart: Literal['line', 'bar', 'horizontal'] = 'bar'
    order: Literal['source', 'value_desc', 'value_asc'] = 'source'
    date_from: str | None = Field(default=None, max_length=10)
    date_to: str | None = Field(default=None, max_length=10)


class Board(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=120)
    widgets: list[Widget] = Field(min_length=1, max_length=24)


@app.get('/api/v1/reports/{tenant}/sheets/{index}/catalog')
def field_catalog(tenant: UUID, index: int, identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        full(scope)
        return catalog(document(db, tenant, index))


@app.get('/api/v1/reports/{tenant}/sheets/{index}/analysis')
def query_analysis(tenant: UUID, index: int, dimension: int = Query(ge=0, le=511),
                   metric: int = Query(ge=0, le=511), date_from: str | None = Query(None, max_length=10),
                   date_to: str | None = Query(None, max_length=10),
                   order: Literal['source', 'value_desc', 'value_asc'] = 'source',
                   limit: int = Query(1000, ge=1, le=1000), identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        full(scope)
        try:
            source = document(db, tenant, index)
            return {**analyze(source, dimension, metric,
                           date_from=date_from, date_to=date_to, order=order, limit=limit),
                    'snapshot_id': source['snapshot_id'], 'imported_at': source['imported_at']}
        except ValueError:
            raise HTTPException(422, 'invalid_analysis_query') from None


@app.get('/api/v1/reports/{tenant}/boards')
def boards(tenant: UUID, identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        full(scope)
        return {'boards': [dict(r) for r in db.execute(text('''SELECT id,title,config,created_at
           FROM bi_report.boards WHERE tenant_id=:t ORDER BY created_at DESC'''), {'t': tenant}).mappings()]}


@app.post('/api/v1/reports/{tenant}/boards', status_code=201)
def save_board(tenant: UUID, body: Board, identity=Depends(report_identity)):
    with access(identity, tenant) as (_, _, scope):
        full(scope)
    with authorized(identity, tenant, 'dashboard.create', write=True) as (db, ctx, scope):
        full(scope)
        if db.scalar(text('SELECT count(*) FROM bi_report.boards WHERE tenant_id=:t'), {'t': tenant}) >= 100:
            raise HTTPException(409, 'board_limit')
        for widget in body.widgets:
            try:
                analyze(document(db, tenant, widget.sheet), widget.dimension, widget.metric,
                        date_from=widget.date_from, date_to=widget.date_to, order=widget.order)
            except ValueError:
                raise HTTPException(422, 'invalid_analysis_query') from None
        board_id = uuid4()
        db.execute(text('''INSERT INTO bi_report.boards(id,tenant_id,title,config)
             VALUES(:id,:t,:title,CAST(:config AS jsonb))'''),
             {'id': board_id, 't': tenant, 'title': body.title,
              'config': json.dumps({'version': 'source-observation-v1', 'widgets': [w.model_dump() for w in body.widgets]})})
        audit(db, ctx, 'dashboard.create', board_id)
        return {'id': board_id}


@app.delete('/api/v1/reports/{tenant}/boards/{board_id}', status_code=204)
def delete_board(tenant: UUID, board_id: UUID, identity=Depends(report_identity)):
    with authorized(identity, tenant, 'dashboard.delete', write=True) as (db, ctx, scope):
        full(scope)
        found = db.execute(text('DELETE FROM bi_report.boards WHERE tenant_id=:t AND id=:id RETURNING id'),
                           {'t': tenant, 'id': board_id}).scalar()
        if not found:
            raise HTTPException(404, 'board_not_found')
        audit(db, ctx, 'dashboard.delete', board_id)


def access(identity, tenant):
    return authorized(identity, tenant, 'data.query')


class ReportWorkspace(BaseModel):
    id: UUID
    display_name: str


@app.get('/api/v1/reports/workspaces', response_model=list[ReportWorkspace])
def report_workspaces(identity=Depends(report_identity)):
    with identity_engine().connect() as db:
        candidates = db.execute(text('''SELECT t.id,t.display_name FROM bi.tenants t
          JOIN bi.tenant_memberships m ON m.tenant_id=t.id
          WHERE m.user_id=:u AND m.status='active' AND t.status='active' ORDER BY t.slug'''),
          {'u': identity.user_id}).mappings().all()
    result = []
    for candidate in candidates:
        try:
            with access(identity, candidate['id']) as (db, _, scope):
                full(scope)
                if db.scalar(text('SELECT EXISTS(SELECT 1 FROM bi_report.sheets WHERE tenant_id=:t)'), {'t': candidate['id']}):
                    result.append(dict(candidate))
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
    return result


@app.get('/api/v1/reports/{tenant}/presentation', response_model=PresentationView)
def presentation(tenant: UUID, brand: str | None = Query(None, max_length=120),
                 period: str | None = Query(None, pattern=r'^\d{4}(0[1-9]|1[0-2])$'),
                 identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        full(scope)
        sources = db.execute(text("SELECT document || jsonb_build_object('snapshot_id',batch_hash,'imported_at',imported_at) FROM bi_report.sheets WHERE tenant_id=:tenant ORDER BY sheet_index"),
                             {'tenant': tenant}).scalars().all()
        try:
            return present(sources, brand, period)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None


@app.get('/api/v1/reports/{tenant}/sheets/{index}/export', response_class=Response,
         responses={200: {'content': {'text/csv': {'schema': {'type': 'string'}}}}})
def export_sheet(tenant: UUID, index: int, identity=Depends(report_identity)):
    with authorized(identity, tenant, 'data.export') as (db, ctx, scope):
        full(scope)
        source = document(db, tenant, index)
        if source['status'] == 'source_failed':
            raise HTTPException(409, 'source_failed')
        db.execute(text("""INSERT INTO bi.audit_events(tenant_id,actor_user_id,action,resource_type,outcome,metadata)
          VALUES(:t,:u,'data.export','report_sheet','allowed',CAST(:meta AS jsonb))"""),
          {'t': tenant, 'u': ctx.user_id, 'meta': json.dumps({'sheet_index': index, 'snapshot_id': source['snapshot_id']})})
        return Response('\ufeff' + csv_export(source), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="sheet-{index}.csv"',
                                 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@app.get('/api/v1/reports/{tenant}/sheets')
def sheets(tenant: UUID, identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        if not scope.tenant:
            raise HTTPException(403, 'full_report_scope_required')
        rows = db.execute(text('''SELECT sheet_index,document->>'name' AS name,
          document->>'status' AS status, jsonb_array_length(document->'rows') AS rows,
          document->'contract' AS contract FROM bi_report.sheets
          WHERE tenant_id=:tenant ORDER BY sheet_index'''), {'tenant': tenant}).mappings().all()
        return {'test_only': True, 'sheets': [dict(r) for r in rows]}


@app.get('/api/v1/reports/{tenant}/sheets/{index}')
def sheet(tenant: UUID, index: int, offset: int = Query(0, ge=0),
          limit: int = Query(100, ge=1, le=500), identity=Depends(report_identity)):
    with access(identity, tenant) as (db, _, scope):
        if not scope.tenant:
            raise HTTPException(403, 'full_report_scope_required')
        row = db.execute(text('SELECT document FROM bi_report.sheets WHERE tenant_id=:tenant AND sheet_index=:index'),
                         {'tenant': tenant, 'index': index}).scalar()
        if row is None:
            raise HTTPException(404, 'sheet_not_found')
        return {**row, 'rows': row['rows'][offset:offset+limit], 'total_rows': len(row['rows']),
                'test_only': True, 'offset': offset, 'limit': limit}
