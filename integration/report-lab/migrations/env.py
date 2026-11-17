import os
from alembic import context
from sqlalchemy import create_engine

with create_engine(os.environ['ADMIN_DSN'].replace('postgresql:', 'postgresql+psycopg:')).connect() as connection:
    context.configure(connection=connection, version_table='report_lab_version', transaction_per_migration=False)
    with context.begin_transaction():
        context.run_migrations()
