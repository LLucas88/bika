"""Frozen RLS policies and least-privilege grants."""
from pathlib import Path
from alembic import op

revision = "v3002"
down_revision = "v3001"
branch_labels = depends_on = None


def upgrade():
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute((Path(__file__).parents[1] / "sql/002_rls_grants.sql").read_text("utf-8"))


def downgrade():
    raise RuntimeError("Refusing to remove tenant security policies. Use a reviewed forward migration.")
