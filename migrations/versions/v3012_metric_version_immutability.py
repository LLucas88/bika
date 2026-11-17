"""Prevent runtime edits to metric definitions and immutable version identity."""
from alembic import op

revision = 'v3012'
down_revision = 'v3011'
branch_labels = depends_on = None


def upgrade():
    op.execute('REVOKE UPDATE ON bi.metric_versions FROM bi_api')
    op.execute('GRANT UPDATE(status,is_current,published_at) ON bi.metric_versions TO bi_api')
    op.execute('''CREATE FUNCTION bi.guard_metric_version_update() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,bi AS $$
      BEGIN
        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR NEW.metric_id IS DISTINCT FROM OLD.metric_id
          OR NEW.version IS DISTINCT FROM OLD.version OR NEW.definition IS DISTINCT FROM OLD.definition THEN
          RAISE EXCEPTION 'metric version identity and definition are immutable' USING ERRCODE='23514';
        END IF;
        IF OLD.status='published' AND (NEW.status IS DISTINCT FROM OLD.status
          OR NEW.published_at IS DISTINCT FROM OLD.published_at) THEN
          RAISE EXCEPTION 'published metric version is immutable' USING ERRCODE='23514';
        END IF;
        IF OLD.status='draft' AND NEW.status NOT IN ('draft','published') THEN
          RAISE EXCEPTION 'invalid metric version transition' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
      END
      $$''')
    op.execute('''CREATE TRIGGER metric_version_immutability
      BEFORE UPDATE ON bi.metric_versions FOR EACH ROW
      EXECUTE FUNCTION bi.guard_metric_version_update()''')


def downgrade():
    raise RuntimeError('Forward-only security migration')
