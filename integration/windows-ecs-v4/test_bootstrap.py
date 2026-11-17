"""Disposable-container bootstrap only. Never run against production."""
import os
import subprocess
import sys

import psycopg

with psycopg.connect(os.environ['V4_TEST_ADMIN_DSN']) as db:
    assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_disposable'
subprocess.run([sys.executable, 'migrate.py'], check=True)
subprocess.run([sys.executable, 'migrate.py'], check=True)  # replay migration head
with psycopg.connect(os.environ['V4_TEST_ADMIN_DSN']) as db:
    db.execute("ALTER ROLE bi_v4_ingress PASSWORD 'disposable-v4-runtime-only'")
server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'receiver:app', '--host', '0.0.0.0',
                           '--port', '8000', '--no-access-log'])
try:
    raise SystemExit(subprocess.call([sys.executable, '-m', 'pytest', 'tests', '-q', '--tb=short']))
finally:
    server.terminate()
    server.wait(timeout=15)
