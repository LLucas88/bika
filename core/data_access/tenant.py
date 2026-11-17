from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class TenantContext:
    user_id: UUID
    selected_tenant_id: UUID
    membership_id: UUID
    permission_version: int
    authorized_brand_ids: frozenset[UUID]
    authorized_store_ids: frozenset[UUID]
    actions: frozenset[str]
    request_id: str


def create_runtime_engine(url: str, **kwargs):
    return create_engine(url, pool_pre_ping=True, hide_parameters=True, **kwargs)


@contextmanager
def tenant_transaction(engine, context: TenantContext):
    """Caller must resolve membership/scope first. P0 exposes no tenant data routes.

    P1 will supply the trusted context resolver; no constructor from HTTP headers exists.
    A context is an internal value, not a cryptographic capability.
    """
    if not isinstance(context, TenantContext) or not isinstance(context.selected_tenant_id, UUID):
        raise ValueError("A server-resolved TenantContext is required")
    with Session(engine) as session, session.begin():
        session.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"),
                        {"tenant": str(context.selected_tenant_id)})
        session.execute(text("SET LOCAL statement_timeout = '5s'"))
        yield session
