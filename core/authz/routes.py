from datetime import datetime, timedelta, timezone
import json
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from core.authz.authorization import PERMISSIONS, authorized, delegation, keep_owner, require_global, scope_for
from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny, digest, identity_engine
from core.data_access.tenant import TenantContext, tenant_transaction
from core.health import engine
from core.config import settings


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class TenantSummary(BaseModel):
    id: UUID
    slug: str
    display_name: str
    permission_version: int


class BrandSummary(BaseModel):
    id: UUID
    name: str
    brand_code: str


class StoreSummary(BaseModel):
    id: UUID
    brand_id: UUID
    name: str
    store_code: str


class MemberSummary(BaseModel):
    id: UUID
    user_id: UUID
    status: str
    permission_version: int


class RoleSummary(BaseModel):
    id: UUID
    role_key: str
    label: str
    is_system: bool


class Organization(Input):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=60, pattern=r'^[a-zA-Z0-9_-]+$')
    brand_id: UUID | None = None


class TenantEdit(Input):
    display_name: str = Field(min_length=1, max_length=120)


class OrganizationEdit(Input):
    name: str = Field(min_length=1, max_length=120)
    status: Literal['active', 'disabled']


class RoleEdit(Input):
    label: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(min_length=1, max_length=30)


class Role(Input):
    role_key: str = Field(pattern=r'^[a-z][a-z0-9_-]{1,40}$')
    label: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(min_length=1, max_length=30)


class Grant(Input):
    role_id: UUID
    scope_type: Literal['tenant', 'brand', 'store']
    brand_id: UUID | None = None
    store_id: UUID | None = None


class Assignment(Grant):
    membership_id: UUID


class MemberEdit(Input):
    status: Literal['active', 'suspended', 'revoked']


class Invitation(Input):
    email: str = Field(min_length=5, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    grants: list[Grant] = Field(min_length=1, max_length=20)


class Accept(Input):
    token: str = Field(min_length=30, max_length=128)


class ScopeCheck(Input):
    action: str
    brand_ids: list[UUID] = Field(default_factory=list, max_length=100)
    store_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    resource_type: Literal['dashboard', 'export', 'member'] | None = None
    resource_id: UUID | None = None


def audit(db, ctx, action, resource_id=None):
    db.execute(text('''INSERT INTO bi.audit_events(tenant_id,actor_user_id,action,resource_type,resource_id,outcome)
       VALUES (:t,:u,:a,'authorization',:r,'allowed')'''), {'t': ctx.selected_tenant_id, 'u': ctx.user_id, 'a': action, 'r': resource_id})


def assign(db, tenant_id, member, grant):
    db.execute(text('''INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type,brand_id,store_id)
        VALUES (:tenant,:member,:role_id,:scope_type,:brand_id,:store_id) ON CONFLICT DO NOTHING'''),
        dict(grant.model_dump(), tenant=tenant_id, member=member))


def tenant_router():
    router = APIRouter(prefix='/api/v1')
    identity_dep = Depends(authenticated_identity)

    @router.post('/tenants/{tenant_id}/authorization/check')
    def check_scope(tenant_id: UUID, value: ScopeCheck, identity: VerifiedIdentity = identity_dep) -> dict:
        if value.action not in PERMISSIONS:
            deny('ACTION_DENIED', 403)
        with authorized(identity, tenant_id, value.action) as (db, ctx, scope):
            if bool(value.resource_id) != bool(value.resource_type):
                deny('INVALID_RESOURCE', 422)
            if value.resource_type:
                queries = {
                    'dashboard': ('dashboard.', 'SELECT owner_membership_id AS owner FROM bi.dashboards WHERE id=:id'),
                    'export': ('data.export', 'SELECT requested_by_membership_id AS owner FROM bi.export_jobs WHERE id=:id'),
                    'member': ('member.', 'SELECT id AS owner FROM bi.tenant_memberships WHERE id=:id'),
                }
                prefix, query = queries[value.resource_type]
                if not value.action.startswith(prefix):
                    deny('ACTION_DENIED', 403)
                resource = db.execute(text(query), {'id': value.resource_id}).first()
                if not resource:
                    deny('RESOURCE_NOT_FOUND', 404)
                if value.resource_type == 'export' and resource.owner != ctx.membership_id:
                    deny('RESOURCE_NOT_FOUND', 404)
                if value.resource_type in ('dashboard', 'member'):
                    require_global(scope)  # No brand/store ownership model for configuration objects until P5.
            if not set(value.brand_ids) <= scope.brands or not set(value.store_ids) <= scope.stores:
                deny('STORE_SCOPE_DENIED', 403)
            stores = scope.stores if not value.store_ids else set(value.store_ids)
            if value.brand_ids:
                stores &= set(db.execute(text('SELECT id FROM bi.stores WHERE brand_id=ANY(:ids)'), {'ids': value.brand_ids}).scalars())
            return {'action': value.action, 'tenant_id': tenant_id, 'store_ids': sorted(map(str, stores)),
                    'brand_ids': sorted(map(str, scope.brands if not value.brand_ids else value.brand_ids)),
                    'permission_version': ctx.permission_version}

    @router.get('/me/tenants', response_model=list[TenantSummary])
    def tenants(identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with identity_engine().connect() as db:
            return [dict(r) for r in db.execute(text('''SELECT t.id,t.slug,t.display_name,m.permission_version FROM bi.tenants t
                JOIN bi.tenant_memberships m ON m.tenant_id=t.id WHERE m.user_id=:u AND m.status='active' AND t.status='active' ORDER BY t.slug'''), {'u': identity.user_id}).mappings()]

    @router.post('/tenants/{tenant_id}/workspace')
    def workspace(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'organization.read') as (db, ctx, scope):
            version = db.scalar(text('SELECT permission_version FROM bi.tenant_memberships WHERE id=:id'), {'id': ctx.membership_id})
            return {'tenant_id': tenant_id, 'permission_version': version, 'brand_ids': sorted(map(str, scope.brands)), 'store_ids': sorted(map(str, scope.stores))}

    @router.get('/tenants/{tenant_id}')
    def tenant_detail(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'tenant.read') as (db, _, scope):
            require_global(scope)
            return dict(db.execute(text('SELECT id,slug,display_name,status,timezone FROM bi.tenants WHERE id=:id'), {'id': tenant_id}).mappings().one())

    @router.patch('/tenants/{tenant_id}')
    def edit_tenant(tenant_id: UUID, value: TenantEdit, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'tenant.update', write=True) as (db, ctx, scope):
            require_global(scope)
            db.execute(text('UPDATE bi.tenants SET display_name=:name WHERE id=:id'), {'id': tenant_id, 'name': value.display_name})
            audit(db, ctx, 'tenant.update', tenant_id)
            return {'updated': True}

    @router.get('/tenants/{tenant_id}/brands', response_model=list[BrandSummary])
    def brands(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with authorized(identity, tenant_id, 'organization.read') as (db, _, scope):
            # Store-only users may see their parent brand label, not its other stores.
            return [dict(r) for r in db.execute(text("SELECT id,name,brand_code FROM bi.brands WHERE status='active'")).mappings()
                    if r['id'] in scope.brands or db.scalar(text('SELECT count(*) FROM bi.stores WHERE brand_id=:b AND id=ANY(:ids)'), {'b': r['id'], 'ids': list(scope.stores)})]

    @router.get('/tenants/{tenant_id}/stores', response_model=list[StoreSummary])
    def stores(tenant_id: UUID, brand_id: UUID | None = None, store_id: UUID | None = None, identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with authorized(identity, tenant_id, 'organization.read') as (db, _, scope):
            if (brand_id and brand_id not in scope.brands) or (store_id and store_id not in scope.stores):
                deny('STORE_SCOPE_DENIED', 403)
            return [dict(r) for r in db.execute(text("SELECT id,brand_id,name,store_code FROM bi.stores WHERE status='active' AND id=ANY(:ids)"), {'ids': list(scope.stores)}).mappings()
                    if (not brand_id or r['brand_id'] == brand_id) and (not store_id or r['id'] == store_id)]

    @router.post('/tenants/{tenant_id}/brands', status_code=201)
    def create_brand(tenant_id: UUID, value: Organization, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'organization.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            if value.brand_id:
                deny('INVALID_INPUT', 422)
            row = db.execute(text('INSERT INTO bi.brands(tenant_id,name,brand_code) VALUES (:t,:n,:c) RETURNING id,name'), {'t': tenant_id, 'n': value.name, 'c': value.code}).mappings().one()
            audit(db, ctx, 'brand.create', row['id'])
            return dict(row)

    @router.post('/tenants/{tenant_id}/stores', status_code=201)
    def create_store(tenant_id: UUID, value: Organization, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'organization.manage', write=True) as (db, ctx, scope):
            if not value.brand_id or value.brand_id not in scope.brands:
                deny('STORE_SCOPE_DENIED', 403)
            row = db.execute(text('INSERT INTO bi.stores(tenant_id,brand_id,name,store_code) VALUES (:t,:b,:n,:c) RETURNING id,name'), {'t': tenant_id, 'b': value.brand_id, 'n': value.name, 'c': value.code}).mappings().one()
            audit(db, ctx, 'store.create', row['id'])
            return dict(row)

    @router.get('/tenants/{tenant_id}/members', response_model=list[MemberSummary])
    def members(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with authorized(identity, tenant_id, 'member.read') as (db, _, scope):
            require_global(scope)
            return [dict(r) for r in db.execute(text('SELECT id,user_id,status,permission_version FROM bi.tenant_memberships ORDER BY id LIMIT 200')).mappings()]

    @router.patch('/tenants/{tenant_id}/brands/{brand_id}')
    def edit_brand(tenant_id: UUID, brand_id: UUID, value: OrganizationEdit, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'organization.manage', write=True) as (db, ctx, scope):
            if not scope.tenant and brand_id not in scope.brands:
                deny('STORE_SCOPE_DENIED', 403)
            if not db.execute(text('UPDATE bi.brands SET name=:name,status=:status WHERE id=:id RETURNING id'), dict(value.model_dump(), id=brand_id)).first():
                deny('RESOURCE_NOT_FOUND', 404)
            audit(db, ctx, 'brand.update', brand_id)
            return {'updated': True}

    @router.patch('/tenants/{tenant_id}/stores/{store_id}')
    def edit_store(tenant_id: UUID, store_id: UUID, value: OrganizationEdit, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'organization.manage', write=True) as (db, ctx, scope):
            if not scope.tenant and store_id not in scope.stores:
                deny('STORE_SCOPE_DENIED', 403)
            if not db.execute(text('UPDATE bi.stores SET name=:name,status=:status WHERE id=:id RETURNING id'), dict(value.model_dump(), id=store_id)).first():
                deny('RESOURCE_NOT_FOUND', 404)
            audit(db, ctx, 'store.update', store_id)
            return {'updated': True}

    @router.patch('/tenants/{tenant_id}/members/{member_id}')
    def edit_member(tenant_id: UUID, member_id: UUID, value: MemberEdit, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'member.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            for grant in db.execute(text('SELECT role_id,scope_type,brand_id,store_id FROM bi.role_assignments WHERE membership_id=:m'), {'m': member_id}).mappings():
                delegation(db, ctx.membership_id, grant['role_id'], grant['scope_type'], grant['brand_id'], grant['store_id'])
            if not db.execute(text('UPDATE bi.tenant_memberships SET status=:status,permission_version=permission_version+1 WHERE id=:id RETURNING id'), {'status': value.status, 'id': member_id}).first():
                deny('RESOURCE_NOT_FOUND', 404)
            keep_owner(db)
            audit(db, ctx, 'member.update', member_id)
            return {'updated': True}

    @router.get('/tenants/{tenant_id}/roles', response_model=list[RoleSummary])
    def roles(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with authorized(identity, tenant_id, 'role.read') as (db, _, scope):
            require_global(scope)
            return [dict(r) for r in db.execute(text('SELECT id,role_key,label,is_system FROM bi.roles ORDER BY role_key')).mappings()]

    @router.post('/tenants/{tenant_id}/roles', status_code=201)
    def create_role(tenant_id: UUID, value: Role, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'role.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            if value.role_key == 'owner' or not set(value.permissions) <= PERMISSIONS:
                deny('DELEGATION_DENIED', 403)
            for action in value.permissions:
                require_global(scope_for(db, ctx.membership_id, action))
            row = db.execute(text('INSERT INTO bi.roles(tenant_id,role_key,label) VALUES (:t,:k,:l) RETURNING id'), {'t': tenant_id, 'k': value.role_key, 'l': value.label}).mappings().one()
            for action in set(value.permissions):
                db.execute(text('INSERT INTO bi.role_permissions VALUES (:t,:r,:a)'), {'t': tenant_id, 'r': row['id'], 'a': action})
            audit(db, ctx, 'role.create', row['id'])
            return dict(row)

    @router.get('/tenants/{tenant_id}/permissions')
    def permissions(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> list[str]:
        with authorized(identity, tenant_id, 'role.read') as (_, _, scope):
            require_global(scope)
            return sorted(PERMISSIONS)

    @router.patch('/tenants/{tenant_id}/roles/{role_id}')
    def edit_role(tenant_id: UUID, role_id: UUID, value: RoleEdit, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'role.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            row = db.execute(text('SELECT is_system FROM bi.roles WHERE id=:id'), {'id': role_id}).first()
            if not row:
                deny('RESOURCE_NOT_FOUND', 404)
            if row.is_system or not set(value.permissions) <= PERMISSIONS:
                deny('DELEGATION_DENIED', 403)
            # Existing authority as well as proposed authority must be delegable.
            old = set(db.execute(text('SELECT permission_key FROM bi.role_permissions WHERE role_id=:id'), {'id': role_id}).scalars())
            for action in old | set(value.permissions):
                require_global(scope_for(db, ctx.membership_id, action))
            db.execute(text('UPDATE bi.roles SET label=:l WHERE id=:id'), {'l': value.label, 'id': role_id})
            db.execute(text('DELETE FROM bi.role_permissions WHERE role_id=:id'), {'id': role_id})
            for action in set(value.permissions):
                db.execute(text('INSERT INTO bi.role_permissions VALUES (:t,:r,:a)'), {'t': tenant_id, 'r': role_id, 'a': action})
            audit(db, ctx, 'role.update', role_id)
            return {'updated': True}

    @router.delete('/tenants/{tenant_id}/roles/{role_id}')
    def delete_role(tenant_id: UUID, role_id: UUID, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'role.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            row = db.execute(text('SELECT is_system FROM bi.roles WHERE id=:id'), {'id': role_id}).first()
            if not row:
                deny('RESOURCE_NOT_FOUND', 404)
            if row.is_system or db.scalar(text('SELECT count(*) FROM bi.role_assignments WHERE role_id=:id'), {'id': role_id}):
                deny('ROLE_IN_USE', 409)
            db.execute(text('DELETE FROM bi.roles WHERE id=:id'), {'id': role_id})
            audit(db, ctx, 'role.delete', role_id)
            return {'deleted': True}

    @router.post('/tenants/{tenant_id}/role-assignments', status_code=201)
    def create_assignment(tenant_id: UUID, value: Assignment, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'role.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            if not db.scalar(text('SELECT id FROM bi.tenant_memberships WHERE id=:id'), {'id': value.membership_id}):
                deny('RESOURCE_NOT_FOUND', 404)
            delegation(db, ctx.membership_id, value.role_id, value.scope_type, value.brand_id, value.store_id)
            assign(db, tenant_id, value.membership_id, Grant(**value.model_dump(exclude={'membership_id'})))
            audit(db, ctx, 'assignment.create', value.membership_id)
            return {'created': True}

    @router.delete('/tenants/{tenant_id}/role-assignments/{assignment_id}')
    def remove_assignment(tenant_id: UUID, assignment_id: UUID, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'role.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            row = db.execute(text('SELECT * FROM bi.role_assignments WHERE id=:id'), {'id': assignment_id}).mappings().first()
            if not row:
                deny('RESOURCE_NOT_FOUND', 404)
            delegation(db, ctx.membership_id, row['role_id'], row['scope_type'], row['brand_id'], row['store_id'])
            db.execute(text('DELETE FROM bi.role_assignments WHERE id=:id'), {'id': assignment_id})
            keep_owner(db)
            audit(db, ctx, 'assignment.delete', assignment_id)
            return {'deleted': True}

    @router.post('/tenants/{tenant_id}/invitations', status_code=201)
    def invite(tenant_id: UUID, value: Invitation, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'member.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            for grant in value.grants:
                delegation(db, ctx.membership_id, grant.role_id, grant.scope_type, grant.brand_id, grant.store_id)
            token = secrets.token_urlsafe(40)
            db.execute(text("UPDATE bi.tenant_invitations SET status='expired' WHERE expires_at<=now() AND status='pending'"))
            row = db.execute(text('''INSERT INTO bi.tenant_invitations(tenant_id,email,token_hash,invited_by_membership_id,proposed_grants,expires_at)
                VALUES (:t,:e,:h,:m,CAST(:g AS jsonb),:expires) RETURNING id'''), {'t': tenant_id, 'e': value.email.lower(), 'h': digest(token),
                  'm': ctx.membership_id, 'g': json.dumps([g.model_dump(mode='json') for g in value.grants]), 'expires': datetime.now(timezone.utc) + timedelta(days=2)}).mappings().one()
            audit(db, ctx, 'invitation.create', row['id'])
            return {'id': row['id'], 'token': token, 'invitation_url': settings().app_origin + '/access#invite=' + token, 'delivery': 'manual_link'}

    @router.get('/tenants/{tenant_id}/invitations')
    def invitations(tenant_id: UUID, identity: VerifiedIdentity = identity_dep) -> list[dict]:
        with authorized(identity, tenant_id, 'member.manage') as (db, _, scope):
            require_global(scope)
            return [dict(r) for r in db.execute(text('SELECT id,email,status,expires_at FROM bi.tenant_invitations ORDER BY created_at DESC LIMIT 100')).mappings()]

    @router.delete('/tenants/{tenant_id}/invitations/{invitation_id}')
    def revoke_invitation(tenant_id: UUID, invitation_id: UUID, identity: VerifiedIdentity = identity_dep) -> dict:
        with authorized(identity, tenant_id, 'member.manage', write=True) as (db, ctx, scope):
            require_global(scope)
            if not db.execute(text("UPDATE bi.tenant_invitations SET status='revoked' WHERE id=:id AND status='pending' RETURNING id"), {'id': invitation_id}).first():
                deny('INVITATION_INVALID', 404)
            audit(db, ctx, 'invitation.revoke', invitation_id)
            return {'revoked': True}

    @router.post('/invitations/accept')
    def accept(value: Accept, request: Request, identity: VerifiedIdentity = identity_dep) -> dict:
        with identity_engine().connect() as lookup:
            row = lookup.execute(text("SELECT id,tenant_id,email FROM bi.tenant_invitations WHERE token_hash=:h AND status='pending' AND expires_at>now()"), {'h': digest(value.token)}).mappings().first()
            email = lookup.scalar(text('SELECT email FROM bi.user_accounts WHERE id=:id'), {'id': identity.user_id})
        if not row or row['email'].lower() != email.lower():
            deny('INVITATION_INVALID', 404)
        # Controlled acceptance is the sole exception to existing-membership resolution.
        ctx = TenantContext(identity.user_id, row['tenant_id'], UUID(int=0), 0, frozenset(), frozenset(), frozenset(), '')
        with tenant_transaction(engine(), ctx) as db:
            state = db.scalar(text('SELECT status FROM bi.tenants WHERE id=:id FOR UPDATE'), {'id': row['tenant_id']})
            invitation = db.execute(text("SELECT * FROM bi.tenant_invitations WHERE id=:id AND status='pending' AND expires_at>now() FOR UPDATE"), {'id': row['id']}).mappings().first()
            if state != 'active' or not invitation:
                deny('INVITATION_INVALID', 404)
            inviter = invitation['invited_by_membership_id']
            if db.scalar(text('SELECT status FROM bi.tenant_memberships WHERE id=:id'), {'id': inviter}) != 'active':
                deny('INVITATION_AUTHORITY_REVOKED', 403)
            require_global(scope_for(db, inviter, 'member.manage'))
            grants = [Grant(**g) for g in invitation['proposed_grants']]
            for g in grants:
                delegation(db, inviter, g.role_id, g.scope_type, g.brand_id, g.store_id)
            prior = db.execute(text('SELECT id,status FROM bi.tenant_memberships WHERE user_id=:u'), {'u': identity.user_id}).first()
            if prior and prior.status != 'active':
                deny('MEMBERSHIP_REVOKED', 403)
            member = prior.id if prior else db.scalar(text("INSERT INTO bi.tenant_memberships(tenant_id,user_id,status,joined_at) VALUES (:t,:u,'active',now()) RETURNING id"), {'t': row['tenant_id'], 'u': identity.user_id})
            for grant in grants:
                assign(db, row['tenant_id'], member, grant)
            db.execute(text("UPDATE bi.tenant_invitations SET status='accepted' WHERE id=:id"), {'id': row['id']})
            audit(db, ctx, 'invitation.accept', row['id'])
            return {'tenant_id': row['tenant_id'], 'membership_id': member}

    return router
