"""Disposable P4 test DB only."""
import os
import subprocess
import sys
import psycopg

with psycopg.connect(os.environ['V4_WORKER_TEST_ADMIN']) as db:
    assert db.execute('SELECT current_database()').fetchone()[0]=='bi_v4_worker_tests'
for _ in range(2):
    subprocess.run([sys.executable,'migrate.py'],check=True)
with psycopg.connect(os.environ['V4_WORKER_TEST_ADMIN']) as db:
    db.execute("ALTER ROLE bi_v4_worker PASSWORD 'disposable-p3-worker'")
    db.execute("ALTER ROLE bi_v4_metrics PASSWORD 'disposable-p4-metrics'")
raise SystemExit(subprocess.call([sys.executable,'-m','pytest','tests/test_crm_parser.py','tests/test_worker.py','tests/test_metrics.py','-q','--tb=short']))
