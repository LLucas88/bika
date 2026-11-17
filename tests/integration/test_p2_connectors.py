import json
import os

import pytest


@pytest.mark.parametrize('name', ['pg', 'mysql'])
def test_approved_reader_filters_organization_and_discovery(name):
    from core.sources.reader import SourceReader
    registry = os.environ['SOURCE_REGISTRY_PATH']
    reader = SourceReader(registry, name, 'reader-' + name)
    assert set(reader.discover()) == {'synthetic.orders'}
    rows = reader.preview('synthetic.orders', ('id', 'org_key', 'store_key'), 'org_key', ('A',), 10)
    assert [(r['id'], r['org_key']) for r in rows] == [(1, 'A'), (3, 'A')]
    rows_b = reader.preview('synthetic.orders', ('id','org_key'), 'org_key', ('B',), 10)
    assert [(r['id'],r['org_key']) for r in rows_b] == [(2,'B')]
    assert 'private_note' not in reader.discover()['synthetic.orders']


@pytest.mark.parametrize('name', ['pg', 'mysql'])
def test_source_account_cannot_write_or_read_unapproved_relation(name):
    """Use the actual source DB protocol, without a read-only transaction crutch."""
    import psycopg
    import pymysql
    config = json.load(open(os.environ['SOURCE_REGISTRY_PATH']))['endpoints'][name]
    secret = json.load(open(config['secret_files']['reader-' + name]))
    if name == 'pg':
        db = psycopg.connect(host=config['host'], port=config['port'], dbname=config['database'],
                            user=secret['username'], password=secret['password'], sslmode='verify-full', sslrootcert=config['ca_file'], autocommit=True)
    else:
        db = pymysql.connect(host=config['host'], port=config['port'], database=config['database'],
                             user=secret['username'], password=secret['password'], ssl_ca=config['ca_file'],
                             ssl_verify_cert=True, ssl_verify_identity=True, autocommit=True)
    try:
        for query in ["INSERT INTO synthetic.orders(id,org_key,store_key) VALUES(999,'A','1')",
                      "UPDATE synthetic.orders SET org_key='B' WHERE id=1",
                      'CREATE TABLE synthetic.forbidden(id integer)', 'CREATE TEMPORARY TABLE forbidden_temp(id integer)',
                      'SELECT * FROM synthetic.private_data', 'SELECT private_note FROM synthetic.orders']:
            with pytest.raises(Exception) as error:
                with db.cursor() as cursor:
                    cursor.execute(query)
            assert ('permission denied' in str(error.value).lower() or 'denied' in str(error.value).lower())
    finally:
        db.close()


@pytest.mark.parametrize('name', ['pg', 'mysql'])
def test_unapproved_inputs_and_schema_drift_fail_closed(name, tmp_path):
    from core.sources.reader import SourceReader, SourceError
    registry = os.environ['SOURCE_REGISTRY_PATH']
    reader = SourceReader(registry, name, 'reader-'+name)
    for relation, columns, orgs in [('synthetic.private_data', ('id',), ('A',)),
                                   ('synthetic.orders', ('private_note',), ('A',)),
                                   ('synthetic.orders', ('id; DROP TABLE orders',), ('A',)),
                                   ('synthetic.orders', ('id',), ())]:
        with pytest.raises(SourceError):
            reader.preview(relation, columns, 'org_key', orgs, 10)
    assert reader.preview('synthetic.orders', ('id',), 'org_key', ("A' OR 1=1 --",), 10)==[]
    config = json.load(open(registry))
    config['endpoints'][name]['relations']['synthetic.orders']['amount']='integer'
    path = tmp_path/'drift.json'
    path.write_text(json.dumps(config))
    with pytest.raises(SourceError, match='SCHEMA_DRIFT'):
        SourceReader(str(path), name, 'reader-'+name).discover()
    config['endpoints'][name]['host']='192.0.2.25'
    path.write_text(json.dumps(config))
    with pytest.raises(SourceError, match='SOURCE_NOT_APPROVED'):
        SourceReader(str(path), name, 'reader-'+name)


@pytest.mark.parametrize('name', ['pg', 'mysql'])
def test_untrusted_certificate_is_rejected(name, tmp_path):
    from core.sources.reader import SourceReader, SourceError
    config = json.load(open(os.environ['SOURCE_REGISTRY_PATH']))
    # Trust a server leaf rather than its actual issuing CA: real TLS must reject it.
    config['endpoints'][name]['ca_file']='/source-fixture/'+name+'.pem'
    path = tmp_path/'untrusted.json'
    path.write_text(json.dumps(config))
    with pytest.raises(SourceError, match='SOURCE_CONNECTION_OR_QUERY_FAILED'):
        SourceReader(str(path), name, 'reader-'+name).discover()


def test_reader_refuses_privileged_source_account(tmp_path):
    from core.sources.reader import SourceReader, SourceError
    config = json.load(open(os.environ['SOURCE_REGISTRY_PATH']))
    secret = tmp_path/'admin.json'
    secret.write_text(json.dumps({'username':'postgres','password':'disposable-source-admin'}))
    config['endpoints']['pg']['secret_files']['reader-pg']=str(secret)
    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps(config))
    with pytest.raises(SourceError, match='SOURCE_ACCOUNT_NOT_READONLY'):
        SourceReader(str(registry), 'pg', 'reader-pg').discover()


@pytest.mark.parametrize('name',['pg','mysql'])
def test_source_rejects_plaintext_and_wrong_tls_hostname(name):
    import psycopg
    import pymysql
    c=json.load(open(os.environ['SOURCE_REGISTRY_PATH']))['endpoints'][name]
    s=json.load(open(c['secret_files']['reader-'+name]))
    if name=='pg':
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(host=c['host'],dbname=c['database'],user=s['username'],password=s['password'],sslmode='disable',connect_timeout=2)
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(host='not-in-certificate.invalid',hostaddr=c['host'],dbname=c['database'],user=s['username'],password=s['password'],sslmode='verify-full',sslrootcert=c['ca_file'],connect_timeout=2)
    else:
        with pytest.raises(pymysql.MySQLError):
            pymysql.connect(host=c['host'],database=c['database'],user=s['username'],password=s['password'],ssl_disabled=True,connect_timeout=2)
        with pytest.raises(pymysql.MySQLError):
            pymysql.connect(host='source-mysql',database=c['database'],user=s['username'],password=s['password'],ssl_ca=c['ca_file'],ssl_verify_cert=True,ssl_verify_identity=True,connect_timeout=2)
