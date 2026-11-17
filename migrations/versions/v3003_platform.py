"""Frozen three-table platform control plane."""
from pathlib import Path
from alembic import op

revision = "v3003"
down_revision = "v3002"
branch_labels = depends_on = None


def upgrade():
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute((Path(__file__).parents[1] / "sql/004_platform_control.sql").read_text("utf-8"))


def downgrade():
    raise RuntimeError("Forward-only control-plane migration; backup/restore is a separate audited operation.")
