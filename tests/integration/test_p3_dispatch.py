import os

import psycopg
import pytest

from conftest import connect_as, tenant


def test_durable_run_locator_is_not_available_to_tenant_or_export(seeded):
    run = seeded['A']['bi.sync_runs']
    with connect_as('sync_worker') as db:
        assert db.execute('SELECT tenant_id FROM bi_platform.sync_dispatch WHERE run_id=%s', (run['id'],)).fetchone() == (run['tenant_id'],)
        # The locator gives no right to read another tenant's actual job.
        tenant(db, seeded['B']['bi.tenants']['id'])
        assert db.execute('SELECT id FROM bi.sync_runs WHERE id=%s', (run['id'],)).fetchone() is None
    for role in ('api','export_worker','identity'):
        with connect_as(role) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('SELECT * FROM bi_platform.sync_dispatch')
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ('v3014',)


def test_configuration_revocation_waits_for_atomic_publication(seeded):
    with connect_as('sync_worker') as worker, connect_as('connector_admin') as platform:
        worker.execute('SELECT pg_advisory_xact_lock_shared(7309001)')
        platform.execute("SET LOCAL lock_timeout='200ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            platform.execute("UPDATE bi_platform.source_connections SET status='disabled' WHERE id=%s",
                             (seeded['A']['bi.data_sources']['connection_id'],))
        platform.rollback()
