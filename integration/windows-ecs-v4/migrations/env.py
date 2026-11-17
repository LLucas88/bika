import os

from alembic import context
from sqlalchemy import create_engine

with create_engine(os.environ['V4_MIGRATION_URL'], hide_parameters=True).connect() as connection:
    context.configure(connection=connection, version_table='alembic_version_windows_ingest')
    with context.begin_transaction():
        context.run_migrations()
