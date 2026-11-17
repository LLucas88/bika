"""Consume a fresh, brand-verified login event without inheriting collector failure state."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path('/opt/bi-collector-isolated/state/collector')


def eligible(marker, dispatched, now):
    if marker.get('brand') != '演示品牌丙' or marker.get('test_only') is not True:
        return False
    try:
        at = datetime.strptime(marker['at'], '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=timezone.utc)
    except (ValueError, KeyError, TypeError):
        return False
    return now - timedelta(hours=1) <= at <= now and marker['at'] != dispatched.get('at')


def read(file):
    try:
        data = json.loads(file.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def main():
    os.umask(0o077)
    marker = read(ROOT / 'reauth-ready.json')
    if not eligible(marker, read(ROOT / 'reauth-dispatched.json'), datetime.now(timezone.utc)):
        return 0
    active = subprocess.check_output(['systemctl', 'show', 'bi-source-collector.service',
                                      '--property=ActiveState', '--value']).decode().strip()
    if active in ('active', 'activating', 'deactivating', 'reloading'):
        print('REAUTH_COLLECTION_DEFERRED_ACTIVE')
        return 0
    subprocess.check_call(['systemctl', 'reset-failed', 'bi-source-collector.service'])
    subprocess.check_call(['systemctl', 'start', '--no-block', 'bi-source-collector.service'])
    temp = ROOT / 'reauth-dispatched.partial'
    temp.write_text(json.dumps({'at': marker['at'], 'brand': '演示品牌丙', 'test_only': True}))
    temp.replace(ROOT / 'reauth-dispatched.json')
    print('REAUTH_COLLECTION_REQUESTED')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
