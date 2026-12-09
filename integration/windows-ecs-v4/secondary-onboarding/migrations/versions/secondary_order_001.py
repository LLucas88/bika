"""Single, immutable two-brand onboarding order."""
from pathlib import Path

from alembic import op

revision = 'secondary_order_001'
down_revision = None
branch_labels = depends_on = None


def upgrade():
    sql = Path(__file__).parents[1] / 'workspace_order.sql'
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute(sql.read_text('utf-8'))


def downgrade():
    raise RuntimeError('Preserve approval and completion history; use a forward migration.')
