"""Disposable synthetic source fixtures, certificates and random secrets, volume only."""
import ipaddress
import json
import os
from pathlib import Path
import secrets
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

root = Path('/source-fixture')
root.mkdir(exist_ok=True)
if (root/'registry.json').exists():
    print('Existing disposable fixture retained')
    raise SystemExit(0)
now = datetime.now(timezone.utc)
ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Synthetic P2 CA')])
ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
      .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
      .not_valid_after(now+timedelta(days=30)).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
      .sign(ca_key, hashes.SHA256()))
(root/'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
registry = {'endpoints': {}}
for name, address, port, uid in [('pg', os.environ.get('SOURCE_PG_ADDRESS', '192.0.2.11'), 5432, 70), ('mysql', os.environ.get('SOURCE_MYSQL_ADDRESS', '192.0.2.12'), 3306, 999)]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), False)
            .sign(ca_key, hashes.SHA256()))
    (root/f'{name}.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile = root/f'{name}.key'
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    keyfile.chmod(0o600)
    os.chown(keyfile, uid, uid)
    password = secrets.token_hex(24)
    secretfile = root/f'{name}-secret.json'
    secretfile.write_text(json.dumps({'username': 'source_reader', 'password': password}))
    secretfile.chmod(0o600)
    os.chown(secretfile, 10001, 10001)
    pg = name == 'pg'
    directory = root/f'{name}-init'
    directory.mkdir(exist_ok=True)
    ddl = ('CREATE SCHEMA synthetic;\n' if pg else 'CREATE DATABASE IF NOT EXISTS synthetic;\n')
    ddl += '''CREATE TABLE synthetic.orders(id integer PRIMARY KEY, org_key varchar(32) NOT NULL,
      store_key varchar(32) NOT NULL, updated_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
      amount decimal(12,2), private_note varchar(100));
    CREATE TABLE synthetic.private_data(id integer);
    INSERT INTO synthetic.orders(id,org_key,store_key,amount,private_note) VALUES
      (1,'A','S1',12.34,'never expose'),(2,'B','S2',56.78,'never expose'),(3,'A','UNKNOWN',1.00,'never expose'),(4,'UNKNOWN','X',2.00,'never expose');
    '''
    if pg:
        ddl += f"CREATE USER source_reader PASSWORD '{password}'; REVOKE CREATE ON SCHEMA public FROM PUBLIC; REVOKE TEMP ON DATABASE synthetic FROM PUBLIC; GRANT USAGE ON SCHEMA synthetic TO source_reader; GRANT SELECT(id,org_key,store_key,updated_at,amount) ON synthetic.orders TO source_reader;"
    else:
        ddl += f"CREATE USER 'source_reader'@'%' IDENTIFIED BY '{password}' REQUIRE SSL; GRANT SELECT(id,org_key,store_key,updated_at,amount) ON synthetic.orders TO 'source_reader'@'%';"
    (directory/'001.sql').write_text(ddl)
    if pg:
        (directory/'000-tls.sh').write_text('''#!/bin/sh
set -eu
{ printf 'hostnossl all all 0.0.0.0/0 reject\\nhostnossl all all ::/0 reject\\n'; cat "$PGDATA/pg_hba.conf"; } > "$PGDATA/pg_hba.next"
mv "$PGDATA/pg_hba.next" "$PGDATA/pg_hba.conf"
''')
    registry['endpoints'][name] = dict(engine='postgresql' if pg else 'mysql', host=address, port=port,
        database='synthetic', allowed_ips=[address], ca_file='/source-fixture/ca.pem',
        secret_files={'reader-'+name: str(secretfile)}, relations={'synthetic.orders': {
            'id': 'integer', 'org_key': 'string', 'store_key': 'string', 'updated_at': 'timestamp', 'amount': 'decimal'}})
(root/'registry.json').write_text(json.dumps(registry))
print('Synthetic TLS source fixtures initialized; no credentials logged')
