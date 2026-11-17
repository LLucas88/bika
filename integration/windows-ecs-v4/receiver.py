"""P2 raw receiver: never claims business publication. Run behind HTTPS proxy."""
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

import psycopg
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

MAX_BYTES = 50 * 1024 * 1024
HEX = re.compile(r'[0-9a-f]{64}\Z')
ISOLATED_SAMPLE = 'b7a348aca3ac4f0a191a422e6a85a63fb1056ecdab34e3fcfbe20b0e2e13babc'
logger = logging.getLogger('uvicorn.error')


def setting(name):
    file = os.getenv(name + '_FILE')
    value = Path(file).read_text().strip() if file else os.environ[name]
    return value


def connect():
    db = psycopg.connect(setting('V4_INGRESS_DSN'), row_factory=dict_row, connect_timeout=5)
    role = db.execute('''SELECT rolsuper,rolbypassrls,
        EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) AS owns
        FROM pg_roles r WHERE rolname=current_user''').fetchone()
    if role['rolsuper'] or role['rolbypassrls'] or role['owns']:
        db.close()
        raise psycopg.OperationalError('runtime role is not restricted')
    return db


def identity(db, token_hash):
    result = db.execute('SELECT * FROM ingest.authenticate(%s)', (token_hash,)).fetchone()
    if not result:
        raise HTTPException(401, 'invalid collector')
    return result


def authenticate(header):
    if not header.startswith('Bearer ') or not 32 <= len(header[7:]) <= 512:
        raise HTTPException(401, 'invalid collector')
    token_hash = hashlib.sha256(header[7:].encode()).hexdigest()
    with connect() as db:
        principal = identity(db, token_hash)
    return token_hash, principal


def context(db, principal):
    db.execute("SELECT set_config('app.collector_id',%s,true)", (str(principal['id']),))
    db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(principal['tenant_id']),))


def collector_brand_scope(principal):
    """Deployment-owned binding, tied to authenticated collector and tenant."""
    from brand_scope import approved_scope
    try:
        registry = json.loads(Path(os.environ.get('V4_COLLECTOR_BRANDS_FILE', '/app/collector-brand-bindings.json')).read_text())
        rows = [r for r in registry['bindings'] if r['collector_id'] == str(principal['id'])
                and r['tenant_id'] == str(principal['tenant_id']) and r['feed'] == principal['feed']]
        if registry['version'] != 1 or len(rows) != 1 or principal['test_only'] is not True:
            raise ValueError()
        scope = approved_scope(rows[0]['source_brand_id'], rows[0]['brand_name'])
        return scope['source_id'], scope['name']
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'approved collector brand binding required') from None


def store(upload, root, expected, api_table=False, brand_scope=('9000003', '演示品牌丙')):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = uuid.uuid4().hex + ('.json' if api_table else '.xlsx')
    partial, final = root / (name + '.partial'), root / name
    digest, size = hashlib.sha256(), 0
    try:
        with partial.open('xb') as stream:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, 'file too large')
                digest.update(chunk)
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        if not size or digest.hexdigest() != expected:
            raise HTTPException(422, 'checksum mismatch')
        try:
            if api_table:
                from api_table import parse_api_table
                from api_all import parse_api_all
                from crm_parser import Reject
                try:
                    parser = parse_api_all if api_table == 'quark_all_v1' else parse_api_table
                    parser(partial.read_bytes(), *brand_scope)
                except Reject:
                    raise HTTPException(422, 'invalid API table') from None
            else:
              with zipfile.ZipFile(partial) as z:
                entries = z.infolist()
                if (len(entries) > 20000 or sum(e.file_size for e in entries) > 250 * 1024 * 1024
                        or not {'[Content_Types].xml', 'xl/workbook.xml'} <= set(z.namelist())
                        or any('vbaproject' in e.filename.lower() for e in entries) or z.testzip()):
                    raise HTTPException(415, 'unsupported workbook')
        except (zipfile.BadZipFile, RuntimeError):
            raise HTTPException(415, 'invalid workbook') from None
        os.replace(partial, final)
        if os.name == 'posix':
            directory = os.open(root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return name, size
    finally:
        partial.unlink(missing_ok=True)


def record(token_hash, feed, test_only, key, digest, captured, name, size):
    with connect() as db:
        principal = identity(db, token_hash)  # recheck revocation after upload
        if principal['feed'] != feed or principal['test_only'] != test_only:
            raise HTTPException(403, 'collector scope mismatch')
        context(db, principal)
        row = db.execute('''INSERT INTO ingest.batches
            (collector_id,tenant_id,feed,test_only,client_key,digest,captured_at,private_name,size_bytes)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(collector_id,feed,client_key) DO NOTHING RETURNING id,status,digest''',
            (principal['id'], principal['tenant_id'], feed, test_only, key, digest, captured, name, size)).fetchone()
        duplicate = row is None
        if duplicate:
            row = db.execute('''SELECT id,status,digest FROM ingest.batches
                               WHERE collector_id=%s AND feed=%s AND client_key=%s''',
                             (principal['id'], feed, key)).fetchone()
            if not row or row['digest'] != digest:
                raise HTTPException(409, 'batch identity conflict')
    return row, duplicate  # context manager has committed before returning ACK


def create_app():
    app = FastAPI(title='Windows raw ingress', docs_url=None, redoc_url=None)
    slots = threading.BoundedSemaphore(4)
    rate, rate_lock = {}, threading.Lock()

    class BodyLimit:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            used = 0
            async def bounded_receive():
                nonlocal used
                message = await receive()
                used += len(message.get('body', b''))
                if used > MAX_BYTES + 65536:
                    raise HTTPException(413, 'request too large')
                return message
            await self.app(scope, bounded_receive, send)

    app.add_middleware(BodyLimit)

    @app.middleware('http')
    async def limits_and_auth(request: Request, call_next):
        if request.url.path == '/health/live':
            return await call_next(request)
        try:
            token_hash, principal = await run_in_threadpool(authenticate, request.headers.get('authorization', ''))
        except HTTPException as exc:
            return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
        except (psycopg.Error, OSError, KeyError):
            return JSONResponse({'detail': 'authentication unavailable'}, status_code=503)
        request.state.token_hash, request.state.principal = token_hash, principal
        minute = int(time.monotonic() // 60)
        with rate_lock:
            key = str(principal['id'])
            # Bound cache by clearing previous-minute entries, never use arbitrary token strings.
            for old in [k for k, v in rate.items() if v[0] != minute]:
                del rate[old]
            count = rate.get(key, (minute, 0))[1]
            if count >= 60 or len(rate) >= 10000 and key not in rate:
                return JSONResponse({'detail': 'rate limit'}, status_code=429)
            rate[key] = (minute, count + 1)
        if request.method == 'POST':
            try:
                length = int(request.headers.get('content-length', '-1'))
            except ValueError:
                length = -1
            if length < 0:
                return JSONResponse({'detail': 'content-length required'}, status_code=411)
            if length > MAX_BYTES + 65536:
                return JSONResponse({'detail': 'request too large'}, status_code=413)
        if not slots.acquire(blocking=False):
            return JSONResponse({'detail': 'busy'}, status_code=429)
        try:
            return await call_next(request)
        finally:
            slots.release()

    @app.get('/health/live')
    def live():
        return {'status': 'ok'}

    @app.post('/v1/ingest/batches')
    def upload(request: Request, file: UploadFile = File(...), feed_code: str = Form(...),
               client_batch_key: str = Form(...), captured_at_utc: str = Form(...),
               test_only: bool = Form(...), x_file_sha256: str = Header(...)):
        principal = request.state.principal
        if feed_code != principal['feed'] or test_only != principal['test_only']:
            raise HTTPException(403, 'collector scope mismatch')
        if not HEX.fullmatch(x_file_sha256) or not HEX.fullmatch(client_batch_key):
            raise HTTPException(422, 'invalid checksum')
        if hashlib.sha256(f'{feed_code}:{x_file_sha256}'.encode()).hexdigest() != client_batch_key:
            raise HTTPException(409, 'invalid batch key')
        if not test_only and x_file_sha256 == ISOLATED_SAMPLE:
            raise HTTPException(403, 'isolated sample')
        api_table = feed_code if feed_code in ('quark_monthly_v1', 'quark_all_v1') else False
        if api_table and not test_only:
            raise HTTPException(403, 'API table is isolated only')
        if Path(file.filename or '').suffix.lower() != ('.json' if api_table else '.xlsx'):
            raise HTTPException(415, 'file type does not match registered feed')
        try:
            captured = datetime.fromisoformat(captured_at_utc.replace('Z', '+00:00'))
            if captured.utcoffset() is None or captured > datetime.now(timezone.utc) + timedelta(minutes=5):
                raise ValueError()
        except ValueError:
            raise HTTPException(422, 'invalid collection timestamp') from None
        root = Path(setting('V4_STAGING_DIR'))
        try:
            scope = collector_brand_scope(principal) if api_table == 'quark_all_v1' else ('9000003', '演示品牌丙')
            name, size = store(file, root, x_file_sha256, api_table=api_table, brand_scope=scope)
        except OSError:
            raise HTTPException(507, 'storage unavailable') from None
        try:
            row, duplicate = record(request.state.token_hash, feed_code, test_only,
                                    client_batch_key, x_file_sha256, captured, name, size)
        except psycopg.Error:
            raise HTTPException(503, 'metadata unavailable; retry same key') from None
        if duplicate:
            try:
                (root / name).unlink(missing_ok=True)
            except OSError:
                pass  # periodic reconciliation reports retained orphan; ACK remains valid
        logger.info(json.dumps({'event': 'raw_received', 'batch_id': str(row['id']),
                                'duplicate': duplicate, 'status': row['status']}))
        return JSONResponse({'batch_id': str(row['id']), 'status': row['status'], 'duplicate': duplicate},
                            status_code=200 if duplicate else 202)

    @app.get('/v1/ingest/batches/{batch_id}')
    def status(request: Request, batch_id: uuid.UUID):
        try:
            with connect() as db:
                principal = identity(db, request.state.token_hash)
                context(db, principal)
                row = db.execute('SELECT id,status,error_code FROM ingest.batches WHERE id=%s', (batch_id,)).fetchone()
        except psycopg.Error:
            raise HTTPException(503, 'metadata unavailable') from None
        if not row:
            raise HTTPException(404, 'batch not found')
        return {'id': str(row['id']), 'status': row['status'], 'error_code': row['error_code']}

    return app


app = create_app()
