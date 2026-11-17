"""Durable, test-only API handoff using the existing sender's retry protocol."""
import hashlib
import json
import os
import uuid
from pathlib import Path
from agent import MAX_BYTES, timestamp
from api_table import parse_api_table
from api_all import parse_api_all


def enqueue_api(db, state, source, feed='quark_monthly_v1', brand_id='9000003', brand_name='演示品牌丙'):
    source = Path(source)
    if source.suffix != '.json':
        raise ValueError('JSON required')
    with source.open('rb') as stream:
        blob = stream.read(MAX_BYTES + 1)
    if not 0 < len(blob) <= MAX_BYTES:
        raise ValueError('API file size limit')
    if feed not in ('quark_monthly_v1', 'quark_all_v1'):
        raise ValueError('unapproved API feed')
    parser = parse_api_all if feed == 'quark_all_v1' else parse_api_table
    parser(blob, brand_id, brand_name)
    captured = timestamp(json.loads(blob)['captured_at'])
    previous = db.execute("SELECT value FROM config WHERE key='mode'").fetchone()
    if previous and previous[0] != 'test':
        raise ValueError('API queue must remain isolated')
    digest = hashlib.sha256(blob).hexdigest()
    key = hashlib.sha256(f'{feed}:{digest}'.encode()).hexdigest()
    if db.execute('SELECT 1 FROM uploads WHERE key=?', (key,)).fetchone():
        return key
    name = key + '.json'
    pending = state / (uuid.uuid4().hex + '.partial')
    try:
        with pending.open('xb') as stream:
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, state / name)
        db.execute("INSERT OR IGNORE INTO config VALUES('mode','test')")
        db.execute('''INSERT INTO uploads(key,digest,feed,spool_name,captured_at,test_only)
          VALUES(?,?,?,?,?,1)''', (key, digest, feed, name, captured))
        db.commit()
        return key
    finally:
        pending.unlink(missing_ok=True)
