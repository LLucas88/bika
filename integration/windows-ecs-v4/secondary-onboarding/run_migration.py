"""Apply the isolated control-plane extension with the release system's migration identity."""
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine


def upgrade(connection):
    cfg = Config()
    cfg.set_main_option('script_location', str(Path(__file__).parent / 'migrations'))
    cfg.attributes['connection'] = connection
    command.upgrade(cfg, 'head')


if __name__ == '__main__':
    with create_engine(os.environ['SECONDARY_ORDER_MIGRATION_URL']).begin() as conn:
        upgrade(conn)
