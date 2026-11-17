"""Pin approved source configuration; never persist source credentials."""
from alembic import op

revision = 'v3006'
down_revision = 'v3005'
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE bi_platform.source_connections ADD COLUMN approved_config_hash text, ADD COLUMN approved_by uuid REFERENCES bi.user_accounts(id), ADD COLUMN last_error_code text')


def downgrade():
    raise RuntimeError('Forward-only security migration')
