"""Wrap the existing interactive collector without changing its source code.

Invoke only in the same logged-in Windows account as the collector. This does
not bypass login, brand selection, quality checks or source access controls.
"""
import argparse
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent import enqueue, queue, sha


def receive_completed_export(db, state, validation_path, started_ns, *, feed, test_only=False):
    if validation_path.stat().st_mtime_ns < started_ns:
        raise ValueError('stale export validation report')
    validation = json.loads(validation_path.read_text(encoding='utf-8-sig'))
    output = Path(validation['outputPath'])
    if validation.get('passed') is not True or output.stat().st_mtime_ns < started_ns:
        raise ValueError('export did not complete in this run')
    if validation.get('errorTabs') or validation.get('formulaErrorFound') is not False:
        raise ValueError('collector validation contains failures')
    completed = datetime.now(timezone.utc).isoformat()
    validation.update(sha256=sha(output), handoff_completed_at=completed)
    receipts = state / 'receipts'
    receipts.mkdir(exist_ok=True)
    final = receipts / (uuid.uuid4().hex + '.json')
    pending = final.with_suffix('.partial')
    with pending.open('x', encoding='utf-8') as stream:
        json.dump(validation, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(pending, final)
    return enqueue(db, state, final, feed, completed, test_only=test_only)


def main():
    parser = argparse.ArgumentParser(description='Run original collector, then enqueue its validated XLSX')
    parser.add_argument('--collector-root', type=Path, required=True)
    parser.add_argument('--validation-report', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--collector', required=True)
    parser.add_argument('--test-only', action='store_true')
    args = parser.parse_args()
    root = args.collector_root.resolve(strict=True)
    # Fixed entry points, no shell interpolation or browser-control APIs.
    node, entry = root / 'runtime/node.exe', root / 'src/main.mjs'
    with queue(args.state, args.api_url, args.collector) as db:
        started_ns = time.time_ns()
        result = subprocess.run([str(node), str(entry)], cwd=root, shell=False)
        if result.returncode:
            raise SystemExit('collector failed; no handoff')
        try:
            key = receive_completed_export(db, args.state, args.validation_report, started_ns,
                                           feed='crm_brand_day', test_only=args.test_only)
        except (ValueError, KeyError, OSError):
            raise SystemExit('handoff refused; inspect collector validation locally') from None
        print('enqueued ' + key[:12])


if __name__ == '__main__':
    main()
