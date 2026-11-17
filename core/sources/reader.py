"""Bounded, TLS-only SQL readers. Only an operator-owned registry can name endpoints."""
from contextlib import contextmanager
import ipaddress
import json
import hashlib
from pathlib import Path
import re
import threading
import time
from datetime import timezone

import psycopg
import pymysql


class SourceError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


_slots = threading.BoundedSemaphore(2)
_rate_lock = threading.Lock()
_last_read = {}
_identifier = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,62}$')
_types = {'integer': 'integer', 'int': 'integer', 'bigint': 'integer', 'smallint': 'integer',
          'character varying': 'string', 'varchar': 'string', 'text': 'string', 'char': 'string',
          'numeric': 'decimal', 'decimal': 'decimal', 'date': 'date', 'boolean': 'boolean',
          'timestamp without time zone': 'timestamp', 'timestamp with time zone': 'timestamp',
          'timestamp': 'timestamp', 'datetime': 'timestamp'}


class SourceReader:
    @contextmanager
    def scan(self, relation, columns, organization_column, organizations, primary_key,
             updated_at, *, batch_size=1000, since=None, business_date=None, from_date=None):
        """A single repeatable-read snapshot; restart the scan after connection loss.

        Only a fully exhausted iterator is a complete reconciliation. Callers must
        never infer deletion from partial pages. Values are always bound parameters.
        """
        allowed = self.config['relations'].get(relation, {})
        required = (*columns, organization_column, primary_key, updated_at)
        if business_date:
            required += (business_date,)
        if not columns or not set(required) <= allowed.keys():
            raise SourceError('RELATION_OR_COLUMN_NOT_APPROVED')
        if not organizations or len(organizations) > 100 or not 1 <= batch_size <= 20000:
            raise SourceError('READ_BOUND_REQUIRED')
        with self.connection() as db:
            db.rollback()
            with db.cursor() as cur:
                if self.engine == 'postgresql':
                    cur.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
                    cur.execute("SET LOCAL TIME ZONE 'UTC'")
                    cur.execute('SELECT transaction_timestamp()')
                else:
                    cur.execute("SET time_zone='+00:00'")
                    cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                    cur.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
                    cur.execute('SELECT UTC_TIMESTAMP(6)')
                upper = cur.fetchone()[0].replace(tzinfo=timezone.utc)
            if getattr(self, 'approved_schema', None) and self._fingerprint(db) != self.approved_schema:
                raise SourceError('SCHEMA_DRIFT')
            scan = SourceScan(self, db, relation, columns, organization_column, organizations,
                              primary_key, updated_at, batch_size, upper, since, business_date, from_date)
            yield scan

    def __init__(self, registry_path: str, endpoint_ref: str, secret_ref: str):
        try:
            self.config = json.loads(Path(registry_path).read_text())['endpoints'][endpoint_ref]
            c = self.config
            address = str(ipaddress.ip_address(c['host']))
            if address not in c['allowed_ips'] or c['engine'] not in ('postgresql', 'mysql'):
                raise ValueError()
            if not 1 <= c['port'] <= 65535 or not Path(c['ca_file']).is_file():
                raise ValueError()
            self.secret = json.loads(Path(c['secret_files'][secret_ref]).read_text())
            self.engine = c['engine']
            self.endpoint_ref = endpoint_ref
            for relation, columns in c['relations'].items():
                if len(relation.split('.')) != 2 or not columns:
                    raise ValueError()
                for identifier in [*relation.split('.'), *columns]:
                    if not _identifier.fullmatch(identifier):
                        raise ValueError()
        except (OSError, ValueError, KeyError, TypeError):
            raise SourceError('SOURCE_NOT_APPROVED') from None

    def quote(self, name):
        if not _identifier.fullmatch(name):
            raise SourceError('IDENTIFIER_NOT_APPROVED')
        q = '"' if self.engine == 'postgresql' else '`'
        return q + name + q

    @contextmanager
    def connection(self):
        if not _slots.acquire(timeout=1):
            raise SourceError('SOURCE_BUSY')
        db = None
        try:
            # Per-process ceiling supplements the fixed two-connection global cap.
            with _rate_lock:
                wait = .1 - (time.monotonic() - _last_read.get(self.endpoint_ref, 0))
                if wait > 0:
                    time.sleep(wait)
                _last_read[self.endpoint_ref] = time.monotonic()
            c, s = self.config, self.secret
            if self.engine == 'postgresql':
                db = psycopg.connect(host=c['host'], port=c['port'], dbname=c['database'],
                    user=s['username'], password=s['password'], sslmode='verify-full', sslrootcert=c['ca_file'],
                    connect_timeout=3, options='-c statement_timeout=3000 -c default_transaction_read_only=on')
            else:
                db = pymysql.connect(host=c['host'], port=c['port'], database=c['database'],
                    user=s['username'], password=s['password'], ssl_ca=c['ca_file'], ssl_verify_cert=True,
                    ssl_verify_identity=True, connect_timeout=3, read_timeout=3, write_timeout=3, local_infile=False)
                with db.cursor() as cur:
                    cur.execute('SET SESSION MAX_EXECUTION_TIME=3000')
                    cur.execute('START TRANSACTION READ ONLY')
            self._check_account(db)
            yield db
        except SourceError:
            raise
        except Exception:
            raise SourceError('SOURCE_CONNECTION_OR_QUERY_FAILED') from None
        finally:
            if db is not None:
                db.close()
            _slots.release()

    def _check_account(self, db):
        with db.cursor() as cur:
            if self.engine == 'postgresql':
                cur.execute('''SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication,
                  has_database_privilege(current_database(),'CREATE,TEMP'),
                  EXISTS(SELECT 1 FROM pg_auth_members WHERE member=current_user::regrole)
                  FROM pg_roles WHERE rolname=current_user''')
                if any(cur.fetchone()):
                    raise SourceError('SOURCE_ACCOUNT_NOT_READONLY')
                for relation in self.config['relations']:
                    cur.execute("SELECT has_table_privilege(%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),has_schema_privilege(%s,'CREATE')", (relation, relation.split('.')[0]))
                    if any(cur.fetchone()):
                        raise SourceError('SOURCE_ACCOUNT_NOT_READONLY')
            else:
                cur.execute('SHOW GRANTS')
                grants = [row[0] for row in cur.fetchall()]
                for grant in grants:
                    if grant.startswith('GRANT USAGE ON *.* TO ') and 'WITH GRANT OPTION' not in grant:
                        continue
                    match = re.fullmatch(r'GRANT SELECT \(([^)]+)\) ON `([^`]+)`\.`([^`]+)` TO .+', grant)
                    if not match or 'WITH GRANT OPTION' in grant:
                        raise SourceError('SOURCE_ACCOUNT_NOT_READONLY')
                    relation = match[2]+'.'+match[3]
                    columns = {c.strip().strip('`') for c in match[1].split(',')}
                    if not columns <= self.config['relations'].get(relation, {}).keys():
                        raise SourceError('SOURCE_ACCOUNT_NOT_READONLY')

    def _discover(self, db):
        result = {}
        for relation, approved in self.config['relations'].items():
            schema, table = relation.split('.')
            with db.cursor() as cur:
                cur.execute('SELECT column_name,data_type FROM information_schema.columns WHERE table_schema=%s AND table_name=%s', (schema, table))
                actual = dict(cur.fetchall())
            if any(col not in actual or _types.get(actual[col]) != kind for col, kind in approved.items()):
                raise SourceError('SCHEMA_DRIFT')
            result[relation] = dict(approved)
        return result

    def discover(self):
        with self.connection() as db:
            return self._discover(db)

    def schema_fingerprint(self):
        """Pin exact approved column metadata, including numeric precision and key loss."""
        with self.connection() as db:
            return self._fingerprint(db)

    def _fingerprint(self, db):
        metadata={}
        self._discover(db)
        for relation, approved in self.config['relations'].items():
            with db.cursor() as cur:
                cur.execute('''SELECT column_name,data_type,is_nullable,character_maximum_length,
                  numeric_precision,numeric_scale,datetime_precision FROM information_schema.columns
                  WHERE table_schema=%s AND table_name=%s ORDER BY column_name''', tuple(relation.split('.')))
                columns=[tuple(r) for r in cur.fetchall() if r[0] in approved]
                if self.engine=='postgresql':
                    cur.execute('''SELECT a.attname FROM pg_index i JOIN pg_attribute a
                      ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey)
                      WHERE i.indrelid=to_regclass(%s) AND i.indisprimary ORDER BY a.attnum''',(relation,))
                else:
                    cur.execute("SELECT column_name FROM information_schema.statistics WHERE table_schema=%s AND table_name=%s AND index_name='PRIMARY' ORDER BY seq_in_index", tuple(relation.split('.')))
                metadata[relation]={'columns':columns,'primary_key':[r[0] for r in cur.fetchall()]}
        return hashlib.sha256(json.dumps(metadata,sort_keys=True,default=str).encode()).hexdigest()

    def verify_primary_key(self, relation, primary_key):
        if primary_key not in self.config['relations'].get(relation, {}):
            raise SourceError('PRIMARY_KEY_NOT_APPROVED')
        with self.connection() as db, db.cursor() as cur:
            if self.engine == 'postgresql':
                cur.execute('''SELECT a.attname FROM pg_index i JOIN pg_attribute a
                  ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey)
                  WHERE i.indrelid=to_regclass(%s) AND i.indisprimary ORDER BY a.attnum''', (relation,))
            else:
                cur.execute("SELECT column_name FROM information_schema.statistics WHERE table_schema=%s AND table_name=%s AND index_name='PRIMARY' ORDER BY seq_in_index", tuple(relation.split('.')))
            if [r[0] for r in cur.fetchall()] != [primary_key]:
                raise SourceError('SINGLE_STABLE_PRIMARY_KEY_REQUIRED')

    def preview(self, relation, columns, organization_column, organizations, limit, primary_key='id'):
        allowed = self.config['relations'].get(relation, {})
        if not columns or not set((*columns, organization_column, primary_key)) <= allowed.keys():
            raise SourceError('RELATION_OR_COLUMN_NOT_APPROVED')
        if not organizations or len(organizations) > 100 or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise SourceError('READ_BOUND_REQUIRED')
        # Organization predicates cannot be removed or supplied as arbitrary SQL.
        query = (f"SELECT {','.join(self.quote(x) for x in columns)} FROM {'.'.join(self.quote(x) for x in relation.split('.'))} "
                 f"WHERE {self.quote(organization_column)} IN ({','.join('%s' for _ in organizations)}) "
                 f"ORDER BY {self.quote(primary_key)} LIMIT %s")
        with self.connection() as db:
            self._discover(db)
            with db.cursor() as cur:
                cur.execute(query, (*organizations, limit))
                rows = [dict(zip(columns, row)) for row in cur.fetchall()]
            # The SELECT holds a relation/metadata lock until this transaction closes.
            # Recheck before returning rows, not just on an earlier metadata connection.
            if getattr(self,'approved_schema',None) and self._fingerprint(db)!=self.approved_schema:
                raise SourceError('SCHEMA_DRIFT')
            return rows


class SourceScan:
    def __init__(self, reader, db, relation, columns, org_column, orgs, pk, updated_at,
                 size, upper, since, business_date, from_date):
        self.reader, self.db, self.upper = reader, db, upper
        self.complete = False
        self.columns, self.size = columns, size
        q = reader.quote
        self.ts, self.pk = q(updated_at), q(pk)
        self.base = (f"SELECT {','.join(q(c) for c in columns)} FROM {'.'.join(q(c) for c in relation.split('.'))} "
                     f"WHERE {q(org_column)} IN ({','.join('%s' for _ in orgs)})")
        self.params = list(orgs)
        if since:
            self.base += f' AND {self.ts} >= %s'
            self.params.append(since.replace(tzinfo=None))
        if from_date:
            self.base += f' AND {q(business_date)} >= %s'
            self.params.append(from_date)
        self.ts_name, self.pk_name = updated_at, pk

    def pages(self):
        cursor = None
        while True:
            query, params = self.base, list(self.params)
            if cursor:
                query += f' AND ({self.ts}, {self.pk}) > (%s, %s)'
                params.extend(cursor)
            query += f' ORDER BY {self.ts}, {self.pk} LIMIT %s'
            params.append(self.size)
            with self.db.cursor() as cur:
                cur.execute(query, params)
                rows = [dict(zip(self.columns, row)) for row in cur.fetchall()]
            # SELECT now holds metadata locks for the lifetime of this snapshot.
            if getattr(self.reader, 'approved_schema', None) and self.reader._fingerprint(self.db) != self.reader.approved_schema:
                raise SourceError('SCHEMA_DRIFT')
            if not rows:
                self.complete = True
                return
            for row in rows:
                ts = row[self.ts_name]
                if ts is None or row[self.pk_name] is None or ts.replace(tzinfo=timezone.utc) > self.upper:
                    raise SourceError('UNRELIABLE_SOURCE_CURSOR')
            cursor = (rows[-1][self.ts_name], rows[-1][self.pk_name])
            yield rows
