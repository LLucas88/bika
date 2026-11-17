"""Frozen 28-table core, applied transactionally as bi_migrator."""
from pathlib import Path
from alembic import op

revision = "v3001"
down_revision = None
branch_labels = depends_on = None


def upgrade():
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute((Path(__file__).parents[1] / "sql/001_core.sql").read_text("utf-8"))


def downgrade():
    raise RuntimeError("Forward-only bootstrap. Restore a verified backup; never drop tenant data automatically.")
