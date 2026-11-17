"""OIDC identity binding and live permission revision; preserves existing accounts."""
from alembic import op

revision = 'v3004'
down_revision = 'v3003'
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE bi.user_accounts ADD COLUMN oidc_issuer text, ADD COLUMN oidc_subject text')
    op.execute('ALTER TABLE bi.user_accounts ADD CONSTRAINT oidc_binding_pair CHECK ((oidc_issuer IS NULL) = (oidc_subject IS NULL))')
    op.execute('CREATE UNIQUE INDEX uq_oidc_identity ON bi.user_accounts(oidc_issuer,oidc_subject) WHERE oidc_subject IS NOT NULL')
    op.execute('REVOKE ALL ON bi.user_accounts FROM bi_identity')
    op.execute('GRANT SELECT(id,email,display_name,is_active,auth_version,oidc_issuer,oidc_subject), INSERT(email,display_name,oidc_issuer,oidc_subject) ON bi.user_accounts TO bi_identity')
    op.execute('GRANT SELECT ON bi_platform.platform_audit_events TO bi_platform_admin')
    op.execute('''CREATE FUNCTION bi.bump_permission_version() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,bi AS $$
      BEGIN
        UPDATE bi.tenant_memberships SET permission_version=permission_version+1
        WHERE tenant_id=CASE WHEN TG_OP='DELETE' THEN OLD.tenant_id ELSE NEW.tenant_id END;
        RETURN NULL;
      END $$''')
    op.execute('REVOKE ALL ON FUNCTION bi.bump_permission_version() FROM PUBLIC')
    for table in ['role_assignments', 'role_permissions', 'roles', 'brands', 'stores']:
        op.execute(f'CREATE TRIGGER authz_revision AFTER INSERT OR UPDATE OR DELETE ON bi.{table} FOR EACH ROW EXECUTE FUNCTION bi.bump_permission_version()')


def downgrade():
    raise RuntimeError('Forward-only security migration; restore reviewed backup instead')
