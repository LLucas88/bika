import hashlib
import json
from pathlib import Path

ROOT = Path('/srv/example-collector/source-accounts/secondary')
ORDER_SHA = '6b883ad6127072d451875a421dce07b7dc5cbec85ef7ab0fd0575a4903fd15eb'


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read_order(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ORDER_SHA:
        raise ValueError('ORDER_HASH_MISMATCH')
    return json.loads(raw)


def check_confirmation(digest, role, mfa_verified, auth_time, now):
    if digest != ORDER_SHA or role != 'platform_owner' or mfa_verified is not True:
        raise ValueError('ORDER_CONFIRMATION_DENIED')
    if type(auth_time) is not int or not 0 <= now - auth_time <= 300:
        raise ValueError('FRESH_MFA_REQUIRED')


def preflight():
    order = read_order(ROOT / 'validated-first-snapshots-20260101.json')
    for brand in order['workspaces']:
        artifact = brand['checked_snapshot']
        path = ROOT / 'state/collector/runs' / brand['source_brand_id'] / artifact['run_id'] / artifact['file']
        if fingerprint(path) != artifact['sha256']:
            raise ValueError('SNAPSHOT_HASH_MISMATCH')
        print(brand['brand_name'], artifact['tables'], artifact['rows'], 'SHA256_VERIFIED')


if __name__ == '__main__':
    preflight()
