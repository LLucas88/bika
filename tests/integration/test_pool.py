import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from core.data_access.tenant import TenantContext, create_runtime_engine, tenant_transaction


def test_sqlalchemy_pool_clears_context_after_commit_and_rollback(seeded):
    engine = create_runtime_engine(
        f"postgresql+psycopg://bi_api_login:api-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test",
        pool_size=1, max_overflow=0,
    )
    pids = set()
    try:
        for label in ["A", "B", "A"]:
            tenant_id = seeded[label]["bi.tenants"]["id"]
            context = TenantContext(uuid4(), tenant_id, uuid4(), 1, frozenset(), frozenset(), frozenset(), "test")
            with tenant_transaction(engine, context) as db:
                pids.add(db.scalar(text("SELECT pg_backend_pid()")))
                assert db.execute(text("SELECT tenant_id FROM bi.brands")).scalars().all() == [tenant_id]
            with pytest.raises(RuntimeError):
                with tenant_transaction(engine, context) as db:
                    assert db.scalar(text("SELECT count(*) FROM bi.brands")) == 1
                    raise RuntimeError("force rollback")
            with engine.connect() as db:
                pids.add(db.scalar(text("SELECT pg_backend_pid()")))
                assert db.scalar(text("SELECT count(*) FROM bi.brands")) == 0
        assert len(pids) == 1
        with pytest.raises(ValueError):
            with tenant_transaction(engine, {"tenant_id": str(tenant_id)}):
                pytest.fail("HTTP-like dict must not become trusted context")
    finally:
        engine.dispose()
