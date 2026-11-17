"""Expose approved dataset contracts to tenant metric validation only."""
from alembic import op

revision = 'v3011'
down_revision = 'v3010'
branch_labels = depends_on = None


def upgrade():
    op.execute('GRANT SELECT(source_contract) ON bi.datasets TO bi_api')


def downgrade():
    raise RuntimeError('Forward-only security migration')
