"""Real PG checks, always in the explicitly named local fixture."""
import json
import os
from pathlib import Path
from uuid import uuid4
import psycopg

assert os.environ['BI_RELEASE_PROJECT']=='bi-p6-browser-a303242b3fda'
tenant=json.loads(Path('/report-state/manifest.json').read_text())['tenant']
with psycopg.connect(os.environ['ADMIN_DSN']) as db:
    db.execute('SET LOCAL ROLE bi_api_login')
    role=db.execute("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
    assert role==(False,False)
    assert db.execute("SELECT relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner)<>current_user FROM pg_class WHERE oid='bi_report.sheets'::regclass").fetchone()==(True,True,True)
    db.execute("SELECT set_config('app.tenant_id',%s,true)",(tenant,))
    assert db.execute('SELECT count(*) FROM bi_report.sheets').fetchone()[0]==30
    db.execute("SELECT set_config('app.tenant_id',%s,true)",(str(uuid4()),))
    assert db.execute('SELECT count(*) FROM bi_report.sheets').fetchone()[0]==0
    print('PG runtime non-owner/no bypass + FORCE RLS + authorized 30 + other tenant 0 PASS')
with psycopg.connect(os.environ['ADMIN_DSN']) as db:
    db.execute('SET LOCAL ROLE bi_api_login')
    try:
        result=db.execute('SELECT count(*) FROM bi_report.sheets').fetchone()[0]
        assert result==0
    except psycopg.errors.InsufficientPrivilege:
        db.rollback()
    print('Missing tenant context denied/empty PASS')
for statement in ['DELETE FROM bi_report.sheets','SELECT * FROM report_source.sheet_001']:
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute('SET LOCAL ROLE bi_api_login')
        try:
            db.execute(statement)
        except psycopg.errors.InsufficientPrivilege:
            db.rollback()
        else:
            raise AssertionError('API_ROLE_EXCESS_PRIVILEGE')
print('API write and direct source read denied PASS')
with psycopg.connect(os.environ['ADMIN_DSN']) as db:
    db.execute('SET LOCAL ROLE report_source_reader')
    try:
        db.execute('DELETE FROM report_source.sheet_001')
    except psycopg.errors.InsufficientPrivilege:
        db.rollback()
    else:
        raise AssertionError('SOURCE_ROLE_WRITABLE')
print('Source connector write denied PASS')
