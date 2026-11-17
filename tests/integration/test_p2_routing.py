from uuid import uuid4

import psycopg
import pytest

from conftest import connect_as, tenant


def test_dedicated_connection_cannot_bind_another_tenant(seeded):
    a = seeded['A']['bi.tenants']['id']
    b = seeded['B']['bi.tenants']['id']
    with connect_as('connector_admin') as db:
        connection = db.execute("""INSERT INTO bi_platform.source_connections
            (connection_key,display_name,engine,scope_mode,dedicated_tenant_id,endpoint_ref,secret_ref)
            VALUES (%s,'Synthetic dedicated','postgresql','dedicated',%s,'test:pg','test:reader') RETURNING id""",
            (str(uuid4()), b)).fetchone()[0]
        tenant(db, a)
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("INSERT INTO bi.data_sources(tenant_id,connection_id,name) VALUES (%s,%s,'wrong tenant')", (a, connection))
        db.rollback()


def test_mixed_rows_route_by_database_only_unknowns_are_quarantined(seeded, monkeypatch):
    import os
    from sqlalchemy import text
    from core.config import settings
    from core.sources.service import transaction, connection, route_rows
    monkeypatch.setenv('CONNECTOR_DATABASE_URL', f"postgresql+psycopg://bi_connector_admin_login:connector-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test")
    settings.cache_clear()
    source_id = seeded['A']['bi.data_sources']['connection_id']
    try:
        with transaction() as db:
            source = connection(db, source_id, True)
            accepted, rejected = route_rows(db, source, [
                {'org':'A','store':'A','tenant_id':str(seeded['B']['bi.tenants']['id'])},
                {'org':'B','store':'B'}, {'org':'UNKNOWN','store':'A'}, {'org':'A','store':'B'}], 'org','store')
            assert [r['tenant_id'] for r in accepted] == [seeded['A']['bi.tenants']['id'],seeded['B']['bi.tenants']['id']]
            assert rejected==2
            reasons = set(db.execute(text('SELECT reason_code FROM bi_platform.unrouted_source_events WHERE connection_id=:id'), {'id':source_id}).scalars())
            assert reasons=={'ORGANIZATION_ROUTE_MISSING','STORE_MAPPING_MISSING'}
    finally:
        settings.cache_clear()


def test_dedicated_row_cannot_redirect_to_a(seeded, monkeypatch):
    import os
    from sqlalchemy import text
    from core.config import settings
    from core.sources.service import transaction, connection, route_rows
    monkeypatch.setenv('CONNECTOR_DATABASE_URL', f"postgresql+psycopg://bi_connector_admin_login:connector-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test")
    settings.cache_clear()
    b = seeded['B']
    try:
        with transaction(b['bi.tenants']['id']) as db:
            cid = db.execute(text("""INSERT INTO bi_platform.source_connections(connection_key,display_name,engine,scope_mode,dedicated_tenant_id,endpoint_ref,secret_ref)
              VALUES (:key,'Synthetic dedicated','postgresql','dedicated',:tenant,'pg','reader-pg') RETURNING id"""), {'key':str(uuid4()),'tenant':b['bi.tenants']['id']}).scalar_one()
            sid = db.execute(text("INSERT INTO bi.data_sources(tenant_id,connection_id,name) VALUES(:tenant,:id,'Dedicated') RETURNING id"), {'tenant':b['bi.tenants']['id'],'id':cid}).scalar_one()
            db.execute(text("INSERT INTO bi_platform.source_tenant_routes(connection_id,tenant_id,data_source_id,external_org_key) VALUES(:id,:tenant,:source,'B')"), {'id':cid,'tenant':b['bi.tenants']['id'],'source':sid})
            db.execute(text("""INSERT INTO bi.source_store_mappings(tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
              VALUES(:tenant,:source,'B','B',:brand,:store)"""), {'tenant':b['bi.tenants']['id'],'source':sid,'brand':b['bi.brands']['id'],'store':b['bi.stores']['id']})
            accepted, rejected = route_rows(db, connection(db,cid), [{'org':'A','store':'A'},{'org':'B','store':'B','tenant_id':str(seeded['A']['bi.tenants']['id'])}], 'org','store')
            assert rejected==1 and len(accepted)==1
            assert accepted[0]['tenant_id']==b['bi.tenants']['id']
            # Do not add rows to the session-wide P0 RLS fixture used by later tests.
            db.rollback()
    finally:
        settings.cache_clear()


def test_existing_connection_scope_cannot_be_reassigned(seeded):
    source = seeded['A']['bi.data_sources']['connection_id']
    with connect_as('connector_admin') as db:
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("UPDATE bi_platform.source_connections SET scope_mode='dedicated',dedicated_tenant_id=%s WHERE id=%s",
                       (seeded['B']['bi.tenants']['id'], source))
        db.rollback()


def test_route_identity_cannot_be_reassigned(seeded):
    a, b = seeded['A'], seeded['B']
    with connect_as('connector_admin') as db:
        route_id = db.execute('''INSERT INTO bi_platform.source_tenant_routes(connection_id,tenant_id,data_source_id,external_org_key)
          VALUES (%s,%s,%s,%s) RETURNING id''', (a['bi.data_sources']['connection_id'], a['bi.tenants']['id'], a['bi.data_sources']['id'], str(uuid4()))).fetchone()[0]
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute('UPDATE bi_platform.source_tenant_routes SET tenant_id=%s,data_source_id=%s WHERE id=%s',
                       (b['bi.tenants']['id'], b['bi.data_sources']['id'], route_id))
        db.rollback()
