"""Execute a local disposable backup drill and persist evidence, never production PITR."""
import argparse
import os

from core.observability.backup import run_drill

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-path', required=True)
    args = parser.parse_args()
    ok = run_drill(os.environ['ADMIN_DSN'], args.state_path)
    print('PASS: logical dump, restore, hashes and RLS verified' if ok else 'FAIL: backup drill; inspect state stage')
    raise SystemExit(0 if ok else 1)
