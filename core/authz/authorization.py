"""Action-specific scopes. Memberships are read live before tenant RLS context exists."""
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text

from core.authz.oidc import deny, identity_engine
from core.data_access.tenant import TenantContext, tenant_transaction
from core.health import engine

PERMISSIONS = frozenset('tenant.read tenant.update organization.read organization.manage member.read member.manage role.read role.manage data_status.read metric.read metric.manage metric.publish data.query data.drilldown dashboard.read dashboard.create dashboard.edit dashboard.publish dashboard.delete data.export audit.read'.split())


@dataclass
class Scope:
    tenant: bool
    brands: set
    stores: set


def membership(identity, tenant_id):
    with identity_engine().connect() as db:
        row = db.execute(text('''SELECT m.id,m.permission_version FROM bi.tenant_memberships m JOIN bi.tenants t ON t.id=m.tenant_id
          WHERE m.user_id=:user AND m.tenant_id=:tenant AND m.status='active' AND t.status='active' '''),
          {'user': identity.user_id, 'tenant': tenant_id}).first()
    if not row:
        deny('TENANT_ACCESS_DENIED', 403)
    return row


def scope_for(db, member_id, action):
    rows = db.execute(text('''SELECT a.scope_type,a.brand_id,a.store_id FROM bi.role_assignments a
      JOIN bi.role_permissions p ON p.tenant_id=a.tenant_id AND p.role_id=a.role_id
      WHERE a.membership_id=:member AND p.permission_key=:action AND (a.expires_at IS NULL OR a.expires_at>now())'''),
      {'member': member_id, 'action': action}).mappings().all()
    if not rows:
        deny('ACTION_DENIED', 403)
    all_scope = any(row['scope_type'] == 'tenant' for row in rows)
    brands = {r['brand_id'] for r in rows if r['brand_id']}
    stores = {r['store_id'] for r in rows if r['store_id']}
    active_brands = set(db.execute(text("SELECT id FROM bi.brands WHERE status='active'")).scalars())
    brands &= active_brands
    active_stores = set()
    for row in db.execute(text("SELECT s.id,s.brand_id FROM bi.stores s JOIN bi.brands b ON b.id=s.brand_id AND b.tenant_id=s.tenant_id WHERE s.status='active' AND b.status='active'")).mappings():
        active_stores.add(row['id'])
        if all_scope or row['brand_id'] in brands:
            stores.add(row['id'])
    stores &= active_stores
    if all_scope:
        brands = active_brands
    return Scope(all_scope, brands, stores)


@contextmanager
def authorized(identity, tenant_id: UUID, action, *, write=False):
    member = membership(identity, tenant_id)
    context = TenantContext(identity.user_id, tenant_id, member.id, member.permission_version,
                            frozenset(), frozenset(), frozenset(), '')
    with tenant_transaction(engine(), context) as db:
        # Serializes management mutations and protects last-owner/delegation decisions.
        if write:
            db.execute(text('SELECT id FROM bi.tenants WHERE id=:id FOR UPDATE'), {'id': tenant_id})
        row = db.execute(text("SELECT status FROM bi.tenant_memberships WHERE id=:id"), {'id': member.id}).first()
        state = db.execute(text('SELECT status FROM bi.tenants WHERE id=:id'), {'id': tenant_id}).scalar()
        if not row or row.status != 'active' or state != 'active':
            deny('TENANT_ACCESS_DENIED', 403)
        scope = scope_for(db, member.id, action)
        yield db, context, scope


def require_global(scope):
    if not scope.tenant:
        deny('TENANT_SCOPE_REQUIRED', 403)


def scoped_store(scope, store_id):
    if store_id not in scope.stores:
        deny('STORE_SCOPE_DENIED', 403)


def delegation(db, actor, role_id, scope_type, brand_id, store_id):
    role = db.execute(text('SELECT role_key FROM bi.roles WHERE id=:id'), {'id': role_id}).scalar()
    if not role:
        deny('RESOURCE_NOT_FOUND', 404)
    if role == 'owner' and scope_type != 'tenant':
        deny('OWNER_REQUIRES_TENANT_SCOPE', 403)
    if scope_type == 'brand' and (not brand_id or store_id):
        deny('INVALID_SCOPE', 422)
    if scope_type == 'store' and (not store_id or brand_id):
        deny('INVALID_SCOPE', 422)
    if scope_type == 'tenant' and (brand_id or store_id):
        deny('INVALID_SCOPE', 422)
    if brand_id and not db.execute(text('SELECT id FROM bi.brands WHERE id=:id'), {'id': brand_id}).scalar():
        deny('RESOURCE_NOT_FOUND', 404)
    if store_id and not db.execute(text('SELECT id FROM bi.stores WHERE id=:id'), {'id': store_id}).scalar():
        deny('RESOURCE_NOT_FOUND', 404)
    permissions = db.execute(text('SELECT permission_key FROM bi.role_permissions WHERE role_id=:id'), {'id': role_id}).scalars().all()
    for action in permissions:
        scope = scope_for(db, actor, action)
        if scope_type == 'tenant':
            require_global(scope)
        elif scope_type == 'brand' and brand_id not in scope.brands:
            deny('DELEGATION_DENIED', 403)
        elif scope_type == 'store':
            scoped_store(scope, store_id)


def keep_owner(db):
    count = db.scalar(text("""SELECT count(*) FROM bi.role_assignments a JOIN bi.roles r ON r.id=a.role_id AND r.tenant_id=a.tenant_id
      JOIN bi.tenant_memberships m ON m.id=a.membership_id AND m.tenant_id=a.tenant_id
      WHERE r.role_key='owner' AND a.scope_type='tenant' AND m.status='active' AND (a.expires_at IS NULL OR a.expires_at>now())"""))
    if not count:
        deny('LAST_OWNER_REQUIRED', 409)
