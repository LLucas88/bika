"""Versioned approved source metadata; quarantine uses existing platform event table."""
from alembic import op

revision = 'v3007'
down_revision = 'v3006'
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE bi.datasets ADD COLUMN source_contract jsonb NOT NULL DEFAULT '{}'::jsonb CHECK(jsonb_typeof(source_contract)='object'), ADD COLUMN last_error_code text")


def downgrade():
    raise RuntimeError('Forward-only security migration')
