"""Disposable test database only; deliberately not a deployment entry point."""
import os
import subprocess
import sys

import psycopg

with psycopg.connect(os.environ['V4_WORKER_TEST_ADMIN']) as db:
    assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_worker_tests'
subprocess.run([sys.executable, 'migrate.py'], check=True)
subprocess.run([sys.executable, 'migrate.py'], check=True)
with psycopg.connect(os.environ['V4_WORKER_TEST_ADMIN']) as db:
    db.execute("ALTER ROLE bi_v4_worker PASSWORD 'disposable-p3-worker'")
    db.execute("ALTER ROLE bi_v4_metrics PASSWORD 'disposable-workbook-metrics'")
raise SystemExit(subprocess.call([sys.executable,'-m','pytest','tests/test_api_all.py','tests/test_api_receiver.py','tests/test_api_table.py','tests/test_api_table_store.py','tests/test_workbook_snapshot.py',
    'tests/test_workbook_store.py','tests/test_crm_parser.py','tests/test_worker.py','-q','--tb=short']))

