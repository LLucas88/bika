"""Read-only reconciliation. Never deletes raw files or repairs batches silently."""
import json
import os
from pathlib import Path

import psycopg


def inventory(db, root):
    expected = {r[0] for r in db.execute('SELECT private_name FROM ingest.batches')}
    actual = {p.name for p in root.glob('*.xlsx') if p.is_file()}
    return {'missing_count': len(expected - actual), 'orphan_count': len(actual - expected),
            'partial_count': sum(1 for _ in root.glob('*.partial'))}


if __name__ == '__main__':
    # Must use the dedicated read-only reconciler credential, not receiver or admin.
    dsn = Path(os.environ['V4_RECONCILER_DSN_FILE']).read_text().strip()
    with psycopg.connect(dsn) as db:
        if db.execute('SELECT current_user').fetchone()[0] != 'bi_v4_reconciler':
            raise SystemExit('dedicated reconciler credential required')
        report = inventory(db, Path(os.environ['V4_STAGING_DIR']))
    print(json.dumps(report))
    raise SystemExit(1 if any(report.values()) else 0)
