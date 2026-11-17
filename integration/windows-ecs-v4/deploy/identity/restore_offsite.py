"""Authenticate and restore OSS base + WAL into new network-none containers only."""
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import time
import uuid
from pathlib import Path
from resilience_ops import ROOT,KEY,CLUSTERS,PREFIX,request,verify,command,atomic,remote_keys
sys.path.insert(0,'/opt/bi-identity-ops')
from identity_ops import table_hashes


def sql(container,statement,db='postgres'):
    return command(['docker','exec','-i',container,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d',db],statement.encode()).decode().strip()


def fetch(key,destination):
    body,headers=request('GET',key)
    headers={k.lower():v for k,v in headers.items()}
    verify(body,headers['x-oss-meta-hmac'])
    assert hashlib.sha256(body).hexdigest()==headers['x-oss-meta-sha256']
    clear=command(['openssl','enc','-d','-aes-256-cbc','-pbkdf2','-iter','200000','-pass','file:'+str(KEY)],body)
    destination.write_bytes(clear)


def run(catalog_key=None,captures=None,prefix=PREFIX,sync_now=False,output='offsite-restore.json'):
    catalogs=remote_keys(prefix+'catalog/')
    regular=[k for k in catalogs if re.search(r'/[0-9]{8}_[0-9]{6}\.json\.enc$',k)]
    if not catalogs:raise RuntimeError('no remote recovery catalog')
    catalog_key=catalog_key or sorted(regular or catalogs)[-1]
    if catalog_key not in catalogs:raise ValueError('catalog outside recovery scope')
    catalog_file=ROOT/'downloaded-catalog.json'
    fetch(catalog_key,catalog_file)
    base=json.loads(catalog_file.read_text())
    catalog_file.unlink()
    existing_captures=captures is not None
    captures=captures or {}
    # Transactional WAL messages create commit boundaries without changing business tables.
    for label,(live,_) in CLUSTERS.items():
        if existing_captures:continue
        dbs=['bi_v4_disposable'] if label=='facts' else ['keycloak','bi_identity']
        before={db:hashlib.sha256(table_hashes(live,db).encode()).hexdigest() for db in dbs}
        sql(live,"BEGIN; SELECT pg_logical_emit_message(true,'bi_isolated_pitr','before-target'); COMMIT;")
        target=sql(live,'SELECT clock_timestamp()')
        time.sleep(1)
        sql(live,"BEGIN; SELECT pg_logical_emit_message(true,'bi_isolated_pitr','after-target'); COMMIT;")
        wal=sql(live,'SELECT pg_walfile_name(pg_current_wal_lsn())')
        sql(live,'SELECT pg_switch_wal()')
        captures[label]={'target':target,'wal':wal,'hashes':before,'databases':dbs}
    atomic(ROOT/'restore-targets.json',captures)
    for _ in range(120):
        if sync_now:
            from resilience_ops import sync
            sync()
        ledger=json.loads((ROOT/'uploads.json').read_text())
        if all(prefix+'wal/'+label+'/'+data['wal']+'.gz.enc' in ledger for label,data in captures.items()):break
        time.sleep(2)
    else:raise RuntimeError('offsite WAL not available before timeout')
    results=[]
    for label,data in captures.items():
        name='bi-offsite-restore-'+label+'-'+uuid.uuid4().hex[:8]
        work=ROOT/name
        work.mkdir(mode=0o711)
        work.chmod(0o711)
        started=time.time()
        result={'cluster':label,'result':'FAIL','target_time':data['target'],'catalog_from_oss':catalog_key}
        created=False
        try:
            archive=work/'base.tar.gz'
            fetch(base['clusters'][label]['key'],archive)
            with tarfile.open(str(archive)) as tar:
                for member in tar.getmembers():
                    if member.issym() or member.islnk() or Path(member.name).is_absolute() or '..' in Path(member.name).parts:
                        raise ValueError('unsafe base archive')
                tar.extractall(str(work))
            wal_dir=work/'archive'
            wal_dir.mkdir(mode=0o755)
            wal_dir.chmod(0o755)
            for key in remote_keys(prefix+'wal/'+label+'/'):
                if key.startswith(prefix+'wal/'+label+'/'):
                    filename=key.rsplit('/',1)[1]
                    compressed=work/filename
                    fetch(key,compressed)
                    clear=wal_dir/filename[:-7]  # remove .gz.enc
                    clear.write_bytes(gzip.decompress(compressed.read_bytes()))
                    clear.chmod(0o644)
                    compressed.unlink()
            (work/'data'/'recovery.signal').touch()
            command(['docker','run','--rm','--network','none','-v',str(work)+':/work','postgres:17-alpine','sh','-c','chown -R postgres:postgres /work/data; chmod 700 /work/data'])
            created=True
            command(['docker','run','-d','--name',name,'--network','none','--memory','384m','--cpus','0.5',
                     '-v',str(work)+':/work','-e','PGDATA=/work/data','postgres:17-alpine','postgres',
                     '-c','archive_mode=off','-c','restore_command=cp /work/archive/%f %p',
                     '-c','recovery_target_time='+data['target'],'-c','recovery_target_action=promote'])
            for _ in range(90):
                try:
                    if sql(name,'SELECT NOT pg_is_in_recovery()')=='t':break
                except Exception:pass
                time.sleep(1)
            else:raise RuntimeError('offsite restored PG did not reach target')
            actual={db:hashlib.sha256(table_hashes(name,db).encode()).hexdigest() for db in data['databases']}
            assert actual==data['hashes'],'restored table hashes differ'
            assert command(['docker','inspect','-f','{{.HostConfig.NetworkMode}}',name]).strip()==b'none'
            if label=='facts':
                assert sql(name,'SELECT count(*) FROM ingest.crm_current','bi_v4_disposable')=='90'
                assert sql(name,'SELECT count(*) FROM ingest.crm_history','bi_v4_disposable')=='90'
                assert sql(name,'SET SESSION AUTHORIZATION bi_v4_metrics; SELECT count(*) FROM ingest.crm_current','bi_v4_disposable')=='0'
            else:
                assert sql(name,'SET SESSION AUTHORIZATION bi_api; SELECT count(*) FROM bi.brands','bi_identity')=='0'
            log=command(['docker','logs',name]) # Postgres logs normally stderr; use separate capture below.
            result.update(result='PASS',all_table_hashes_equal=True,rls_boundary=True,network_none=True,
                          table_count=sum(len(table_hashes(name,db).splitlines()) for db in data['databases']),seconds=round(time.time()-started,2))
        except Exception as exc:
            result.update(error_type=type(exc).__name__,error=str(exc)[:150])
        finally:
            if created:command(['docker','rm','-f',name])
            if work.parent==ROOT and work.name==name:shutil.rmtree(str(work))
            result['cleanup_verified']=not work.exists()
            results.append(result)
            atomic(ROOT/output,results)
    print(json.dumps(results))
    if any(r['result']!='PASS' for r in results):raise RuntimeError('restore acceptance failed')
    return results


if __name__=='__main__':
    os.umask(0o077)
    run()
