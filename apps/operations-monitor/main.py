"""Internal monitoring process; no business routes or source credentials."""
import os

from core.observability.operations import OperationsConfig, create_operations_app

app = create_operations_app(OperationsConfig(
    os.environ.get('DATABASE_URL', ''), os.environ.get('REDIS_URL', ''),
    os.environ.get('BACKUP_STATE_PATH', '/run/bi-backup/backup.json'),
    os.environ.get('METRICS_TOKEN', ''),
))
