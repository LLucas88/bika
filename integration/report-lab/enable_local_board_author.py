"""Explicitly authorize the existing local sample owner to manage report boards."""
import json
import os
from pathlib import Path
import psycopg

assert os.environ['BI_RELEASE_PROJECT'] == 'bi-p6-browser-a303242b3fda'
tenant = json.loads(Path('/report-state/manifest.json').read_text())['tenant']
subject = json.loads(Path('/scenario-accounts/accounts.json').read_text())['owner']['subject']
with psycopg.connect(os.environ['ADMIN_DSN']) as db:
    member, user = db.execute('''SELECT m.id,m.user_id FROM bi.tenant_memberships m
        JOIN bi.user_accounts u ON u.id=m.user_id WHERE m.tenant_id=%s AND u.oidc_subject=%s
        AND m.status='active' ''', (tenant, subject)).fetchone()
    role = db.execute("SELECT id FROM bi.roles WHERE tenant_id=%s AND role_key='report_board_author'", (tenant,)).fetchone()
    if role is None:
        role = db.execute("INSERT INTO bi.roles(tenant_id,role_key,label) VALUES(%s,'report_board_author','本地专题看板创建与删除') RETURNING id", (tenant,)).fetchone()
    for action in ('dashboard.create', 'dashboard.delete'):
        db.execute('INSERT INTO bi.role_permissions(tenant_id,role_id,permission_key) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING', (tenant, role[0], action))
    db.execute("INSERT INTO bi.role_assignments(tenant_id,membership_id,role_id,scope_type) VALUES(%s,%s,%s,'tenant') ON CONFLICT DO NOTHING", (tenant, member, role[0]))
    db.execute('UPDATE bi.tenant_memberships SET permission_version=permission_version+1 WHERE id=%s', (member,))
    db.execute("INSERT INTO bi.audit_events(tenant_id,actor_user_id,action,resource_type,resource_id,outcome) VALUES(%s,%s,'role.assign','local_report_author',%s,'allowed')", (tenant, user, member))
print('Local sample owner granted board create/delete; other users and tenants unchanged')
