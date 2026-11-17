"""Independent Windows relay. No browser automation and no database credentials.

The queue is scoped to one HTTPS origin and one registered collector identity.
Only explicit successful-export receipts enter the queue; no desktop age scanner.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import getpass
import hashlib
import json
import os
import random
import re
import sqlite3
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

MAX_BYTES = 50 * 1024 * 1024
ISOLATED_SAMPLE = 'b7a348aca3ac4f0a191a422e6a85a63fb1056ecdab34e3fcfbe20b0e2e13babc'
REMOTE = {'received', 'processing', 'succeeded', 'failed', 'quarantined'}


class AlreadyRunning(Exception):
    pass


def validate_url(value):
    parts = urlsplit(value)
    if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or parts.path not in ('', '/')):
        raise ValueError('HTTPS origin required; no credentials, query or path')
    return value.rstrip('/')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.utcoffset() is None:
        raise ValueError('timezone required')
    return dt.astimezone(timezone.utc).isoformat()


@contextlib.contextmanager
def queue(state, endpoint, collector):
    endpoint = validate_url(endpoint)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', collector):
        raise ValueError('invalid public collector key')
    state.mkdir(parents=True, exist_ok=True)
    lock = (state / 'agent.lock').open('a+b')
    lock.seek(0, 2)
    if lock.tell() == 0:
        lock.write(b'0')
        lock.flush()
    lock.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        lock.close()
        raise AlreadyRunning('queue already in use') from exc
    try:
        db = sqlite3.connect(state / 'queue.sqlite')
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('''CREATE TABLE IF NOT EXISTS uploads (
                key TEXT PRIMARY KEY, digest TEXT NOT NULL, feed TEXT NOT NULL,
                spool_name TEXT NOT NULL, captured_at TEXT NOT NULL,
                test_only INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                batch_id TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt REAL NOT NULL DEFAULT 0, error_code TEXT)''')
            for key, value in [('endpoint', endpoint), ('collector', collector)]:
                db.execute('INSERT OR IGNORE INTO config VALUES (?,?)', (key, value))
                if db.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()[0] != value:
                    raise ValueError('queue cannot change endpoint or collector')
            db.commit()
            yield db
        finally:
            db.close()
    finally:
        lock.close()  # OS releases the process lock even after a crash.


def enqueue(db, state, receipt_path, feed, captured_at, *, test_only=False):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', feed):
        raise ValueError('invalid feed')
    captured_at = timestamp(captured_at)
    receipt = json.loads(receipt_path.read_text(encoding='utf-8-sig'))
    if receipt.get('passed') is not True:
        raise ValueError('export validation has not succeeded')
    source = Path(receipt['outputPath'])
    before = source.stat()
    if source.suffix.lower() != '.xlsx' or not 0 < before.st_size <= MAX_BYTES:
        raise ValueError('only complete XLSX up to 50 MiB supported')
    if before.st_size != receipt.get('fileBytes'):
        raise ValueError('validation receipt size mismatch')
    if not test_only and ('sha256' not in receipt or
                          timestamp(receipt['handoff_completed_at']) != captured_at):
        raise ValueError('production requires wrapper completion receipt')
    mode = 'test' if test_only else 'production'
    previous = db.execute("SELECT value FROM config WHERE key='mode'").fetchone()
    if previous and previous[0] != mode:
        raise ValueError('test and production queues must be separate')
    pending = state / (uuid.uuid4().hex + '.partial')
    try:
        with source.open('rb') as inp, pending.open('xb') as out:
            size = 0
            while chunk := inp.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError('file grew beyond limit')
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        after = source.stat()
        digest = sha(pending)
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            raise ValueError('source changed during handoff')
        if sha(source) != digest or (receipt.get('sha256') and receipt['sha256'] != digest):
            raise ValueError('source hash mismatch')
        if digest == ISOLATED_SAMPLE and not test_only:
            raise ValueError('known P0 sample is isolated-test-only')
        with zipfile.ZipFile(pending) as archive:
            entries = archive.infolist()
            if len(entries) > 20000 or sum(e.file_size for e in entries) > 250 * 1024 * 1024:
                raise ValueError('expanded workbook limit')
            if not {'[Content_Types].xml', 'xl/workbook.xml'} <= set(archive.namelist()):
                raise ValueError('not an XLSX workbook')
            if any('vbaproject' in e.filename.lower() for e in entries) or archive.testzip():
                raise ValueError('macro or corrupt workbook rejected')
        key = hashlib.sha256(f'{feed}:{digest}'.encode()).hexdigest()
        existing = db.execute('SELECT key FROM uploads WHERE key=?', (key,)).fetchone()
        if existing:
            return key
        name = key + '.xlsx'
        os.replace(pending, state / name)
        db.execute("INSERT OR IGNORE INTO config VALUES ('mode',?)", (mode,))
        db.execute('''INSERT INTO uploads(key,digest,feed,spool_name,captured_at,test_only)
                      VALUES(?,?,?,?,?,?)''', (key, digest, feed, name, captured_at, int(test_only)))
        db.commit()
        return key
    finally:
        pending.unlink(missing_ok=True)


def run_once(db, state, client, endpoint, *, now=None, jitter=random.random):
    now = time.time() if now is None else now
    endpoint = validate_url(endpoint)
    if db.execute("SELECT value FROM config WHERE key='endpoint'").fetchone()[0] != endpoint:
        raise ValueError('endpoint mismatch')
    results = []
    rows = db.execute('''SELECT * FROM uploads WHERE status IN ('pending','received','processing')
                        AND next_attempt<=? ORDER BY rowid LIMIT 50''', (now,)).fetchall()
    for row in rows:
        status, batch, error, delay = row['status'], row['batch_id'], None, 60
        attempts = row['attempts']
        try:
            path = state / row['spool_name']
            # Freeze bounded bytes for this HTTP request. Never hash one version and send another.
            with path.open('rb') as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != row['digest']:
                raise ValueError('spool checksum mismatch')
            if batch:
                response = client.get(f'{endpoint}/v1/ingest/batches/{batch}')
            else:
                api_json = row['feed'] in ('quark_monthly_v1', 'quark_all_v1') and bool(row['test_only'])
                extension = '.json' if api_json else '.xlsx'
                if path.suffix != extension:
                    raise ValueError('spool type differs from approved feed')
                response = client.post(f'{endpoint}/v1/ingest/batches',
                    data={'feed_code': row['feed'], 'client_batch_key': row['key'],
                          'captured_at_utc': row['captured_at'], 'test_only': str(bool(row['test_only'])).lower()},
                    files={'file': (row['key'] + extension, data, 'application/json' if api_json else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')},
                    headers={'X-File-SHA256': row['digest']})
            response.raise_for_status()
            if response.status_code not in (200, 202):
                raise ValueError('unexpected HTTP status')
            value = response.json()
            remote_id = str(uuid.UUID(value.get('batch_id', value.get('id', ''))))
            if batch and batch != remote_id:
                raise ValueError('batch identity mismatch')
            if value.get('status') not in REMOTE:
                raise ValueError('unknown status')
            status, batch, attempts = value['status'], remote_id, 0
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 404 and batch:
                batch, status = None, 'pending'  # retry same persisted key on next run
            elif code not in (408, 429) and code < 500:
                status = 'blocked'
            error = f'HTTP_{code}'
            attempts += 1
        except httpx.TransportError:
            error = 'NETWORK_RETRY'
            attempts += 1
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            status, error = 'blocked', 'LOCAL_OR_PROTOCOL_INVALID'
        if error and status != 'blocked':
            delay = min(3600, 30 * 2 ** min(attempts - 1, 7)) + 15 * jitter()
        db.execute('''UPDATE uploads SET status=?,batch_id=?,attempts=?,next_attempt=?,error_code=?
                      WHERE key=?''', (status, batch, attempts, now + delay, error, row['key']))
        db.commit()
        results.append({'key': row['key'][:12], 'batch_id': batch, 'status': status, 'error': error})
    return results


def dpapi(data, *, decrypt=False):
    if os.name != 'nt':
        raise RuntimeError('Windows DPAPI required')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(data)
    inp = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    out = Blob()
    library = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    function = library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not function(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError('DPAPI operation failed')
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


def save_token(path, token):
    if not 32 <= len(token) <= 512 or any(c.isspace() for c in token):
        raise ValueError('invalid token')
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.' + uuid.uuid4().hex + '.partial')
    try:
        with pending.open('xb') as out:
            out.write(dpapi(token.encode()))
            out.flush()
            os.fsync(out.fileno())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def read_token(path):
    return dpapi(path.read_bytes(), decrypt=True).decode()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['set-token', 'enqueue', 'run', 'status'])
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--collector', required=True, help='public registration key, never a token')
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--feed', default='crm_brand_day')
    parser.add_argument('--completed-at')
    parser.add_argument('--test-only', action='store_true')
    args = parser.parse_args()
    try:
        with queue(args.state, args.api_url, args.collector) as db:
            if args.action == 'set-token':
                save_token(args.state / 'token.dpapi', getpass.getpass('Collector token (hidden): '))
            elif args.action == 'enqueue':
                if not args.receipt or not args.completed_at:
                    parser.error('--receipt and --completed-at required')
                print(enqueue(db, args.state, args.receipt, args.feed, args.completed_at, test_only=args.test_only))
            elif args.action == 'status':
                print(json.dumps([dict(r) for r in db.execute('SELECT status,count(*) AS count FROM uploads GROUP BY status')]))
            else:
                token = read_token(args.state / 'token.dpapi')
                with httpx.Client(headers={'Authorization': 'Bearer ' + token}, verify=True,
                                  follow_redirects=False, trust_env=False,
                                  timeout=httpx.Timeout(120, connect=10)) as client:
                    results = run_once(db, args.state, client, args.api_url)
                print(json.dumps(results))
                if db.execute("SELECT 1 FROM uploads WHERE status IN ('blocked','failed','quarantined') LIMIT 1").fetchone():
                    return 2
                return int(any(r['error'] for r in results))
    except AlreadyRunning:
        print('another agent owns this queue')
        return 0
    except (ValueError, OSError, sqlite3.Error, RuntimeError, KeyError):
        print('agent failed; inspect configuration and local receipts (details suppressed)')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
