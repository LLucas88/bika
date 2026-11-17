"""Encrypted DB + immutable Raw backup, restored only to a new no-network-host-port container."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from ops_monitor import PG, ROOT, atomic, command, query


def validate_target(name):
    if not re.fullmatch(r'bi_v4_restore_[0-9]{8}_[0-9]{6}',name):
        raise ValueError('Refusing non-disposable restore target')
    return name


def verify_envelope(path,key,expected):
    actual=hmac.new(key,Path(path).read_bytes(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(actual,expected):
        raise ValueError('Backup authentication failed')


def hashes(container=PG,database='bi_v4_disposable'):
    tables=query("SELECT tablename FROM pg_tables WHERE schemaname='ingest' ORDER BY tablename",container,database).splitlines()
    result={}
    for table in tables:
        if not re.fullmatch('[a-z_]+',table):
            raise ValueError('Unexpected schema identifier')
        # Sort fixed-size row digests instead of materializing the entire table as JSON.
        content=query(f"SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') FROM ingest.{table} t ORDER BY 1",container,database)
        result[table]=hashlib.sha256(content.encode()).hexdigest()
    return result


def run():
    os.umask(0o077)
    ROOT.mkdir(exist_ok=True,parents=True)
    dest=ROOT/'backups'
    dest.mkdir(exist_ok=True)
    keyfile=ROOT/'backup.key'
    if not keyfile.exists():
        with keyfile.open('x') as f:
            f.write(secrets.token_hex(32))
        keyfile.chmod(0o600)
    key=bytes.fromhex(keyfile.read_text().strip())
    started=time.time()
    stamp=time.strftime('%Y%m%d_%H%M%S',time.gmtime())
    target=validate_target('bi_v4_restore_'+stamp)
    container='bi-v4-restore-'+stamp
    network='bi-v4-restore-'+stamp
    archive=dest/(stamp+'.tar.enc')
    previous=json.loads((ROOT/'backup-status.json').read_text()) if (ROOT/'backup-status.json').exists() else {}
    atomic(ROOT/'backup-status.json',{'status':'running','started_at':started,'verified_at':previous.get('verified_at',0)})
    created=False
    network_created=False
    try:
        with tempfile.TemporaryDirectory(prefix='bi-v4-drill-',dir=ROOT) as directory:
            work=Path(directory)
            before=hashes()
            dump=command(['docker','exec',PG,'pg_dump','-U','postgres','-d','bi_v4_disposable','-Fc'])
            (work/'database.dump').write_bytes(dump)
            role_sql=query("SELECT format('CREATE ROLE %I %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;',rolname,CASE WHEN rolcanlogin THEN 'LOGIN' ELSE 'NOLOGIN' END) FROM pg_roles WHERE rolname LIKE 'bi_v4_%' ORDER BY rolname")
            (work/'roles.sql').write_text(role_sql)
            shutil.copytree('/var/lib/docker/volumes/bi-v4-cloud-isolated_raw_data/_data',work/'raw')
            if before!=hashes():
                raise RuntimeError('Source changed during backup; retry on next schedule')
            (work/'manifest.json').write_text(json.dumps({'table_hashes':before,'table_hash_algorithm':'sorted-row-sha256-v1','created_at':started,'test_only':True}))
            bundle=work/'bundle.tar'
            with tarfile.open(bundle,'w') as tar:
                for name in ('database.dump','roles.sql','raw','manifest.json'):
                    tar.add(work/name,arcname=name)
            command(['openssl','enc','-aes-256-cbc','-pbkdf2','-iter','200000','-salt','-in',str(bundle),'-out',str(archive),'-pass','file:'+str(keyfile)])
            tag=hmac.new(key,archive.read_bytes(),hashlib.sha256).hexdigest()
            (dest/(stamp+'.hmac')).write_text(tag)
            verify_envelope(archive,key,tag)
            restored=work/'restored.tar'
            command(['openssl','enc','-d','-aes-256-cbc','-pbkdf2','-iter','200000','-in',str(archive),'-out',str(restored),'-pass','file:'+str(keyfile)])
            extracted=work/'restored'
            extracted.mkdir()
            with tarfile.open(restored) as tar:
                for item in tar.getmembers():
                    if item.issym() or item.islnk() or Path(item.name).is_absolute() or '..' in Path(item.name).parts:
                        raise ValueError('Unsafe backup archive')
                tar.extractall(extracted)
            command(['docker','network','create','--internal',network])
            network_created=True
            command(['docker','run','-d','--name',container,'--network',network,'--memory','384m','--cpus','0.5',
                     '--tmpfs','/var/lib/postgresql/data:rw,size=256m','-e','POSTGRES_HOST_AUTH_METHOD=trust',
                     '-e','POSTGRES_DB='+target,'postgres:17-alpine'])
            created=True
            for _ in range(30):
                try:
                    query('SELECT 1',container,target)
                    break
                except subprocess.SubprocessError:
                    time.sleep(1)
            query((extracted/'roles.sql').read_text(),container,target)
            command(['docker','exec','-i',container,'pg_restore','--exit-on-error','-U','postgres','-d',target],input=(extracted/'database.dump').read_bytes())
            assert hashes(container,target)==before
            rows=json.loads(query("SELECT json_agg(json_build_object('name',private_name,'sha',digest)) FROM ingest.batches",container,target))
            for row in rows:
                assert Path(row['name']).name==row['name']
                assert hashlib.sha256((extracted/'raw'/row['name']).read_bytes()).hexdigest()==row['sha']
            assert query("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relnamespace='ingest'::regnamespace AND relkind='r'",container,target)=='t'
            tenant=query('SELECT tenant_id FROM ingest.crm_routes LIMIT 1',container,target)
            result=query("SET SESSION AUTHORIZATION bi_v4_metrics; SELECT count(*) FROM ingest.crm_current; BEGIN; SELECT set_config('app.tenant_id','"+tenant+"',true),set_config('app.brand_id','9000003',true); SELECT count(*) FROM ingest.crm_current; COMMIT; SELECT count(*) FROM ingest.crm_current;",container,target).splitlines()
            assert result==['0',tenant+'|9000003','90','0'],result
            denied=query("SET SESSION AUTHORIZATION bi_v4_metrics; BEGIN; SELECT set_config('app.tenant_id','00000000-0000-0000-0000-000000000000',true),set_config('app.brand_id','9000003',true); SELECT count(*) FROM ingest.crm_current; COMMIT;",container,target).splitlines()
            assert denied[-1]=='0'
            assert query('SELECT count(*) FROM ingest.crm_history',container,target)=='90'
            # Reconstructed database contains only the original isolated sample; no API or published port exists.
            atomic(ROOT/'backup-status.json',{'status':'verified','started_at':started,'verified_at':time.time(),
                   'duration_seconds':round(time.time()-started,2),'archive':archive.name,'table_count':len(before),'raw_files':len(rows),
                   'current_rows':90,'history_rows':90,'rls_verified':True,'encrypted':True,'offsite':False,'pitr':False,
                   'ciphertext_sha256':hashlib.sha256(archive.read_bytes()).hexdigest()})
            print((ROOT/'backup-status.json').read_text())
    except Exception as exc:
        atomic(ROOT/'backup-status.json',{'status':'failed','at':time.time(),'error_type':type(exc).__name__})
        raise
    finally:
        if created:
            command(['docker','rm','-f',container])
        if network_created:
            subprocess.run(['docker','network','rm',network],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)


if __name__=='__main__':
    run()
