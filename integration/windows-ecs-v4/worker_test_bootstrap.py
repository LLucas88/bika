"""Disposable P3 database only; no connection to retained cloud batches."""
import os
import subprocess
import sys

import psycopg

admin=os.environ['V4_WORKER_TEST_ADMIN']
with psycopg.connect(admin) as db:
    assert db.execute('SELECT current_database()').fetchone()[0]=='bi_v4_worker_tests'
subprocess.run([sys.executable,'migrate.py'],check=True)
subprocess.run([sys.executable,'migrate.py'],check=True)
with psycopg.connect(admin) as db:
    db.execute("ALTER ROLE bi_v4_worker PASSWORD 'disposable-p3-worker'")
raise SystemExit(subprocess.call([sys.executable,'-m','pytest','tests/test_crm_parser.py','tests/test_worker.py','-q','--tb=short']))
