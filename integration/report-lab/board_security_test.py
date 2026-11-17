"""Isolated real PostgreSQL board policy checks; all test writes roll back."""
import json
import os
from pathlib import Path
from uuid import uuid4
import psycopg

assert os.environ['BI_RELEASE_PROJECT'] == 'bi-p6-browser-a303242b3fda'
tenant = json.loads(Path('/report-state/manifest.json').read_text())['tenant']
with psycopg.connect(os.environ['ADMIN_DSN']) as db:
    db.execute('SET LOCAL ROLE bi_api_login')
    assert db.execute("SELECT relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner)<>current_user FROM pg_class WHERE oid='bi_report.boards'::regclass").fetchone() == (True, True, True)
    db.execute("SELECT set_config('app.tenant_id',%s,true)", (tenant,))
    ident = uuid4()
    db.execute("INSERT INTO bi_report.boards(id,tenant_id,title,config) VALUES(%s,%s,'RLS rollback test','{}')", (ident, tenant))
    assert db.execute('SELECT count(*) FROM bi_report.boards WHERE id=%s', (ident,)).fetchone()[0] == 1
    db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(uuid4()),))
    assert db.execute('SELECT count(*) FROM bi_report.boards WHERE id=%s', (ident,)).fetchone()[0] == 0
    assert db.execute('DELETE FROM bi_report.boards WHERE id=%s RETURNING id', (ident,)).fetchone() is None
    try:
        db.execute("INSERT INTO bi_report.boards(id,tenant_id,title,config) VALUES(%s,%s,'forbidden','{}')", (uuid4(), tenant))
    except psycopg.errors.InsufficientPrivilege:
        db.rollback()
    else:
        raise AssertionError('RLS_WRITE_BYPASS')
print('Real PG board FORCE RLS, tenant read/write/delete isolation and rollback PASS')
