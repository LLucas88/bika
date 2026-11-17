"""Versioned read-only projection of approved collected snapshots into BI reports.

No ingestion, writes, formulas, fallback to Excel, arbitrary SQL or host input.
The collection contract assigns stable indexes independently of Excel indexes.
"""
import json
import os
import re
from pathlib import Path
from uuid import UUID
from datetime import datetime
from typing import Any

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import text
import cloud_reader as reader
from core.authz.identity import authenticated_identity
from analysis import catalog, analyze
from presentation import present, PresentationView, csv_export
from collected_workbook import display,rule_for

app = reader.app
PREFIX = '/api/v1/reports/collected'
CONTRACT = Path(os.getenv('COLLECTED_CONTRACT_FILE', str(Path(__file__).resolve().parents[1] / 'windows-ecs-v4/quark-all-contract.json')))
TABLES = json.loads(CONTRACT.read_text(encoding='utf-8'))['tables']
MAX_ROWS = 20000
ALIASES = {
    '经营-生意-月度生意': '经营-月度生意',
    'CRM-品牌月维度': 'CRM运营-品牌月维度',
    'T1-人群资产占比': 'TRUST1.0诊断-人群资产占比',
    'CRM-品牌X城市': 'CRM运营-品牌X城市CRM',
    '营销-开卡礼核销明细-月': '会员营销活动-开卡礼核销明细-月',
    '营销-会员特价菜核销明细-月': '会员营销活动-会员特价菜核销明细-月',
}

class Entry(BaseModel):
    sheet_index: int
    name: str
    source_name: str
    tab_name: str | None = None
    table_title: str | None = None
    status: str
    rows: int | None
    reason: str | None = None
    source_empty: bool = False

class Snapshot(BaseModel):
    batch_id: UUID | None
    captured_at: datetime | None
    sheets: list[Entry]
    test_only: bool = True
    source: str = 'cloud_collection'

class Cell(BaseModel):
    value: str | None
    type: str
    display: str | None = None

class Row(BaseModel):
    row_number: int
    cells: list[Cell]

class Document(BaseModel):
    name: str
    status: str
    headers: list[str]
    header_rows: int
    merges: list[str]
    rows: list[Row]
    total_rows: int
    snapshot_id: str
    imported_at: str
    reason: str | None = None
    source_empty: bool

def checked(request, allowed=()):
    reader.validate_query([k for k, _ in request.query_params.multi_items()], set(allowed))

def approved(index):
    if not 1 <= index <= len(TABLES):
        raise HTTPException(404, 'sheet_not_approved')
    return TABLES[index - 1]

def ui_name(table):
    # Only presentation grouping changes. Original source name remains explicit.
    section = table['section']
    if section == 'TRUST2.0': section = 'TRUST2.0诊断'
    return section + '-' + table['sheet_name'].split('-', 1)[-1]

def adapt_document(source, rows, batch, captured):
    h = source['headers']
    labels = h.get('names', [])
    if not labels or not all(isinstance(s, str) for s in labels) or len(labels) > 512:
        raise ValueError('INVALID_HEADERS')
    missing = h.get('collection_status') == 'unavailable'
    if not missing and len(rows) != source['row_count']:
        raise ValueError('INCOMPLETE_SNAPSHOT')
    cells = [{'value': label, 'type': 's'} for label in labels]
    converted = [{'row_number': 1, 'cells': cells}]
    for row in ([] if missing else rows):
        if len(row['cells']) != len(labels) or row['row_number'] < 2:
            raise ValueError('INVALID_ROW')
        out = []
        for j,cell in enumerate(row['cells']):
            value = cell.get('v')
            if value is not None and not isinstance(value, str):
                raise ValueError('SOURCE_PRECISION_CONTRACT')
            numeric = value is not None and re.fullmatch(r'[-+]?\d+(\.\d+)?([eE][-+]?\d+)?', value)
            out.append({'value': value, 'type': 'n' if numeric else 's','display':display(value,rule_for(source['sheet_name'],labels[j],j))})
        converted.append({'row_number': row['row_number'], 'cells': out})
    if len({r['row_number'] for r in converted}) != len(converted):
        raise ValueError('DUPLICATE_ROW')
    return dict(name=source['sheet_name'], headers=labels, header_rows=1, merges=[], rows=converted,
                total_rows=len(converted), status='source_failed' if missing else 'available',
                snapshot_id=str(batch), imported_at=str(captured), reason=h.get('reason_code'),
                source_empty=h.get('source_empty') is True)

def batch_in_scope(db, batch):
    found = db.execute(text("""SELECT DISTINCT b.id,b.captured_at FROM ingest.batches b
      JOIN ingest.api_table_runs a ON a.batch_id=b.id
      JOIN ingest.api_table_routes r ON r.collector_id=a.collector_id
      WHERE b.id=:batch AND b.status='succeeded' AND r.feed='quark_all_v1' AND b.feed=r.feed"""), {'batch': batch}).mappings().all()
    if len(found) != 1: raise HTTPException(404, 'snapshot_not_found')
    return found[0]

def snapshot(tenant, source, batch=None):
    with reader.read_scope(tenant, source) as db:
        if batch is None:
            batch = db.execute(text("""SELECT r.last_batch FROM ingest.api_table_routes r
              JOIN ingest.batches b ON b.id=r.last_batch
              WHERE r.feed='quark_all_v1' AND b.status='succeeded'""")).scalar()
            if batch is None: return Snapshot(batch_id=None, captured_at=None, sheets=[])
        stamp = batch_in_scope(db, batch)
        data = {s['sheet_name']: dict(s) for s in db.execute(text(
            'SELECT sheet_name,headers,row_count FROM ingest.api_table_sheets WHERE batch_id=:batch'), {'batch': batch}).mappings()}
        if set(data) - {t['sheet_name'] for t in TABLES}: raise HTTPException(409, 'unknown_source_contract')
        entries = []
        for index, table in enumerate(TABLES, 1):
            item = data.get(table['sheet_name'])
            missing = item is None or item['headers'].get('collection_status') == 'unavailable'
            entries.append(Entry(sheet_index=index, name=ui_name(table), source_name=table['sheet_name'], tab_name=table['tab'], table_title=table['title'],
                status='source_failed' if missing else 'available', rows=None if missing else item['row_count'],
                reason=(item['headers'].get('reason_code') if item else 'NOT_COLLECTED'),
                source_empty=bool(item and item['headers'].get('source_empty') is True)))
        return Snapshot(batch_id=batch, captured_at=stamp['captured_at'], sheets=entries)

def read_document(tenant, source, batch, index):
    table = approved(index)
    with reader.read_scope(tenant, source) as db:
        stamp = batch_in_scope(db, batch)
        meta = db.execute(text('SELECT sheet_name,headers,row_count FROM ingest.api_table_sheets WHERE batch_id=:batch AND sheet_name=:name'),
                          {'batch': batch, 'name': table['sheet_name']}).mappings().first()
        if not meta: raise HTTPException(404, 'sheet_not_collected')
        if meta['row_count'] > MAX_ROWS: raise HTTPException(413, 'source_row_limit')
        rows = [] if meta['headers'].get('collection_status') == 'unavailable' else [dict(r) for r in db.execute(text(
            'SELECT row_number,cells FROM ingest.api_table_rows WHERE batch_id=:batch AND sheet_name=:name ORDER BY row_number LIMIT :limit'),
            {'batch': batch, 'name': table['sheet_name'], 'limit': MAX_ROWS + 1}).mappings()]
        try: return adapt_document(meta, rows, batch, stamp['captured_at'].isoformat())
        except ValueError as e: raise HTTPException(409, str(e)) from None

def present_collected(documents, brand, period):
    mapped = [{**d, 'name': ALIASES[d['name']]} for d in documents if d['name'] in ALIASES]
    # No older source fallback if the monthly source is unavailable or empty.
    has_brand = any(d['name'] == '经营-月度生意' and d['status'] == 'available' and len(d['rows']) > 1 for d in mapped)
    result = present(mapped, brand if has_brand else None, period, complete_month=True)
    from monthly_comparisons import attach_comparisons
    attach_comparisons(result, mapped)
    result['brand'] = brand or result['brand']
    result['brands'] = [result['brand']] if result['brand'] else []
    original = {v: k for k, v in ALIASES.items()}
    for series in ('overview', 'members'):
        for label,observation in result[series].items():
            observation['source'] = original[observation['source']]
            observation['display']=display(observation['value'],rule_for(observation['source'],label))
    for trend in result['trends']:
        trend['displays']={label:display(v,rule_for('经营-生意-月度生意',label)) for label,v in trend['values'].items()}
    result['sources'] = {original.get(k, k): v for k, v in result['sources'].items()}
    return result

@app.get(PREFIX + '/brands', response_model=list[reader.Brand])
def brands(request: Request, identity=Depends(authenticated_identity)):
    checked(request)
    return reader.brands(request, identity)

@app.get(PREFIX + '/{tenant}/{brand}/snapshot', response_model=Snapshot)
def get_snapshot(tenant: UUID, brand: UUID, request: Request, batch: UUID | None = None, identity=Depends(authenticated_identity)):
    checked(request, {'batch'})
    return snapshot(tenant, reader.bound(identity, tenant, brand), batch)

@app.get(PREFIX + '/{tenant}/{brand}/{batch}/sheets/{index}', response_model=Document)
def get_rows(tenant: UUID, brand: UUID, batch: UUID, index: int, request: Request,
             offset: int = Query(0, ge=0, le=MAX_ROWS + 1), limit: int = Query(500, ge=1, le=500), identity=Depends(authenticated_identity)):
    checked(request, {'offset', 'limit'})
    doc = read_document(tenant, reader.bound(identity, tenant, brand), batch, index)
    return {**doc, 'rows': doc['rows'][offset:offset + limit]}

@app.get(PREFIX + '/{tenant}/{brand}/{batch}/sheets/{index}/catalog')
def get_catalog(tenant: UUID, brand: UUID, batch: UUID, index: int, request: Request, identity=Depends(authenticated_identity)):
    checked(request)
    return catalog(read_document(tenant, reader.bound(identity, tenant, brand), batch, index))

@app.get(PREFIX + '/{tenant}/{brand}/{batch}/sheets/{index}/analysis')
def get_analysis(tenant: UUID, brand: UUID, batch: UUID, index: int, request: Request,
                 dimension: int = Query(ge=0, le=511), metric: int = Query(ge=0, le=511),
                 order: str = 'source', date_from: str | None = None, date_to: str | None = None,
                 limit: int = Query(1000, ge=1, le=1000), identity=Depends(authenticated_identity)):
    checked(request, {'dimension', 'metric', 'order', 'date_from', 'date_to', 'limit'})
    doc = read_document(tenant, reader.bound(identity, tenant, brand), batch, index)
    try:
        result=analyze(doc, dimension, metric, date_from=date_from, date_to=date_to, order=order, limit=limit)
        for p in result['points']:
            p['display']=display(p['value'],rule_for(doc['name'],doc['headers'][metric],metric))
            p['label']=display(p['label'],rule_for(doc['name'],doc['headers'][dimension],dimension))
        return {**result,'snapshot_id':str(batch)}
    except (ValueError, TypeError): raise HTTPException(422, 'invalid_analysis_query') from None

@app.get(PREFIX + '/{tenant}/{brand}/{batch}/sheets/{index}/export')
def export(tenant: UUID, brand: UUID, batch: UUID, index: int, request: Request, identity=Depends(authenticated_identity)):
    checked(request)
    doc = read_document(tenant, reader.bound(identity, tenant, brand), batch, index)
    if doc['status'] == 'source_failed': raise HTTPException(409, 'source_failed')
    return Response('\ufeff' + csv_export(doc), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename="source-data.csv"', 'Cache-Control': 'no-store'})

@app.get(PREFIX + '/{tenant}/{brand}/{batch}/presentation', response_model=PresentationView)
def get_presentation(tenant: UUID, brand: UUID, batch: UUID, request: Request, period: str | None = Query(None, max_length=6, pattern=r'^\d{4}(0[1-9]|1[0-2])$'), identity=Depends(authenticated_identity)):
    checked(request, {'period'})
    source = reader.bound(identity, tenant, brand)
    documents = [read_document(tenant, source, batch, i) for i, t in enumerate(TABLES, 1) if t['sheet_name'] in ALIASES]
    try: return present_collected(documents, None, period)
    except ValueError: raise HTTPException(409, 'source_presentation_ambiguous') from None

from collected_export_jobs import install as install_exports
install_exports(app,PREFIX,checked)
