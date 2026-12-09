"""Deployment supplies an approved migration connection through Alembic Config."""
from alembic import context

connection = context.config.attributes['connection']
context.configure(connection=connection, version_table='secondary_order_schema_version',
                  version_table_schema='bi_platform')
with context.begin_transaction():
    context.run_migrations()
