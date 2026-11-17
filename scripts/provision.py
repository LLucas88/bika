"""Internal CLI only: explicit account/tenant bootstrap, never a public HTTP capability."""
import argparse
import json
import os
import sys
from uuid import UUID

from sqlalchemy import text

from core.authz.authorization import PERMISSIONS
from core.data_access.tenant import create_runtime_engine


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['tenant', 'platform-admin', 'local-fixtures'])
    parser.add_argument('--user-id', type=UUID)
    parser.add_argument('--slug')
    parser.add_argument('--name')
    args = parser.parse_args()
    provisioning = create_runtime_engine(os.environ['PROVISION_DATABASE_URL'])

    def platform(user):
        with provisioning.begin() as db:
            db.execute(text("INSERT INTO bi_platform.platform_admins(user_id,platform_role) VALUES (:u,'platform_owner') ON CONFLICT(user_id) DO NOTHING"), {'u': user})
            db.execute(text("INSERT INTO bi_platform.platform_audit_events(actor_user_id,action,resource_type,outcome) VALUES (:u,'platform.bootstrap','platform_admin','allowed')"), {'u': user})

    def tenant(user, slug, name, viewer=None):
        from uuid import uuid4
        # Existing tenant lookup uses explicit fixed slug; provisioner still needs selected ID for RLS.
        # A deployment stores issued tenant UUIDs outside this CLI; local fixture UUIDs are stable below.
        from uuid import uuid5, NAMESPACE_URL
        tid = uuid5(NAMESPACE_URL, 'bi-local-fixture:' + slug) if args.command == 'local-fixtures' else uuid4()
        with provisioning.begin() as db:
            db.execute(text("SELECT set_config('app.tenant_id',:t,true)"), {'t': str(tid)})
            db.execute(text('INSERT INTO bi.tenants(id,slug,display_name) VALUES (:t,:s,:n) ON CONFLICT(id) DO NOTHING'), {'t': tid, 's': slug, 'n': name})
            db.execute(text('SELECT id FROM bi.tenants WHERE id=:t FOR UPDATE'), {'t': tid})
            member = db.scalar(text("INSERT INTO bi.tenant_memberships(tenant_id,user_id,joined_at) VALUES (:t,:u,now()) ON CONFLICT(tenant_id,user_id) DO UPDATE SET user_id=EXCLUDED.user_id RETURNING id"), {'t': tid, 'u': user})
            owner = db.scalar(text("INSERT INTO bi.roles(tenant_id,role_key,label,is_system) VALUES (:t,'owner','Owner',true) ON CONFLICT(tenant_id,role_key) DO UPDATE SET label=EXCLUDED.label RETURNING id"), {'t': tid})
            for action in PERMISSIONS:
                db.execute(text('INSERT INTO bi.role_permissions VALUES (:t,:r,:a) ON CONFLICT DO NOTHING'), {'t': tid, 'r': owner, 'a': action})
            db.execute(text("INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type) VALUES (:t,:m,:r,'tenant') ON CONFLICT DO NOTHING"), {'t': tid, 'm': member, 'r': owner})
            if args.command == 'local-fixtures':
                for code in ['one', 'two']:
                    brand = db.scalar(text('INSERT INTO bi.brands(tenant_id,brand_code,name) VALUES (:t,:c,:n) ON CONFLICT(tenant_id,brand_code) DO UPDATE SET name=EXCLUDED.name RETURNING id'), {'t': tid, 'c': code, 'n': 'Synthetic brand ' + code})
                    db.execute(text('INSERT INTO bi.stores(tenant_id,brand_id,store_code,name) VALUES (:t,:b,:c,:n) ON CONFLICT(tenant_id,brand_id,store_code) DO NOTHING'), {'t': tid, 'b': brand, 'c': code, 'n': 'Synthetic store ' + code})
                    if viewer and code == 'one':
                        m = db.scalar(text("INSERT INTO bi.tenant_memberships(tenant_id,user_id,joined_at) VALUES (:t,:u,now()) ON CONFLICT(tenant_id,user_id) DO UPDATE SET user_id=EXCLUDED.user_id RETURNING id"), {'t': tid, 'u': viewer})
                        role = db.scalar(text("INSERT INTO bi.roles(tenant_id,role_key,label) VALUES (:t,'viewer','Viewer') ON CONFLICT(tenant_id,role_key) DO UPDATE SET label=EXCLUDED.label RETURNING id"), {'t': tid})
                        for action in ['organization.read', 'dashboard.read']:
                            db.execute(text('INSERT INTO bi.role_permissions VALUES (:t,:r,:a) ON CONFLICT DO NOTHING'), {'t': tid, 'r': role, 'a': action})
                        db.execute(text("INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type,brand_id) VALUES (:t,:m,:r,'brand',:b) ON CONFLICT DO NOTHING"), {'t': tid, 'm': m, 'r': role, 'b': brand})
            db.execute(text("INSERT INTO bi_platform.platform_audit_events(actor_user_id,tenant_id,action,resource_type,outcome) VALUES (:u,:t,'tenant.bootstrap','tenant','allowed')"), {'u': user, 't': tid})
        return str(tid)

    if args.command == 'local-fixtures':
        accounts = json.load(sys.stdin)
        identities = create_runtime_engine(os.environ['IDENTITY_DATABASE_URL'])
        ids = {}
        issuer = os.environ.get('OIDC_ISSUER', 'http://localhost:18081/realms/bi-local')
        with identities.begin() as db:
            for key, account in accounts.items():
                ids[key] = db.scalar(text('''INSERT INTO bi.user_accounts(email,display_name,oidc_issuer,oidc_subject)
                    VALUES (:email,:name,:issuer,:subject)
                    ON CONFLICT(oidc_issuer,oidc_subject) WHERE oidc_subject IS NOT NULL DO NOTHING RETURNING id'''), dict(account, name='Local ' + key, issuer=issuer))
                if not ids[key]:
                    ids[key] = db.scalar(text("SELECT id FROM bi.user_accounts WHERE oidc_issuer=:issuer AND oidc_subject=:subject"), dict(account, issuer=issuer))
        result = {'A': tenant(ids['owner'], 'p1-local-a', 'Synthetic tenant A', ids['viewer']), 'B': tenant(ids['owner'], 'p1-local-b', 'Synthetic tenant B')}
        platform(ids['platform'])
        print(json.dumps(result))
    elif args.command == 'platform-admin' and args.user_id:
        platform(args.user_id)
        print('Platform administrator provisioned and audited')
    elif args.command == 'tenant' and args.user_id and args.slug and args.name:
        print(tenant(args.user_id, args.slug, args.name))
    else:
        parser.error('Supply --user-id and, for tenant, --slug and --name')


if __name__ == '__main__':
    main()
