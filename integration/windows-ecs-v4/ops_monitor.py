"""Host operations plane, isolated BI only. Never mounted in application containers."""
import hashlib
import json
import os
import shutil
import socket
import ssl
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT=Path('/opt/bi-v4-ops')
PG='bi-v4-cloud-isolated-postgres-1'


def command(args, **kwargs):
    return subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,**kwargs).stdout


def query(sql, container=PG, database='bi_v4_disposable'):
    return command(['docker','exec','-i',container,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d',database],input=sql.encode()).decode().strip()


def atomic(path, value):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w') as f:
        json.dump(value,f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)


def transition(root,checks,now=None):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    now=now or time.time()
    path=root/'state.json'
    state=json.loads(path.read_text()) if path.exists() else {'active':[]}
    old=set(state['active'])
    # A missing metric is unknown, not recovery. Only explicitly evaluated checks may resolve.
    new=(old-set(checks)) | {key for key,value in checks.items() if value}
    events=[{'at':now,'code':key,'state':'firing','environment':'isolated_only'} for key in sorted(new-old)]
    events += [{'at':now,'code':key,'state':'resolved','environment':'isolated_only'} for key in sorted(old-new)]
    # State and events share an authoritative atomic journal. events.jsonl is a regenerated view.
    journal=state.get('journal',[])+events
    atomic(path,{'checked_at':now,'active':sorted(new),'checks':checks,'journal':journal})
    tmp=root/'events.tmp'
    with tmp.open('w') as f:
        for event in journal:
            f.write(json.dumps(event)+'\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,root/'events.jsonl')
    return events


def evaluate(stats,free_percent,raw_ok,backup_ok):
    if stats is None:
        return {'database_down':True}
    def stale(key,limit):
        return stats.get(key) is None or stats[key]>limit
    return {'database_down':False,'source_stale':stale('source_age',36*3600),
            'upload_stale':stale('upload_age',36*3600),'processing_stale':stale('processed_age',36*3600),
            'queue_backlog':stats['pending']>10 or (stats['oldest_pending'] or 0)>900,
            'batch_failed':stats['failed']>0,'lease_expired':stats['lease_expired']>0,
            'worker_missing':stale('heartbeat_age',120),'disk_low':free_percent<15,
            'raw_mismatch':not raw_ok,'backup_stale':not backup_ok}


def release_gate(evidence):
    required=['formal_identity','platform_mfa','approved_fresh_sample','metric_units_signed',
              'offsite_backup','pitr_or_approved_rpo','secret_manager','unattended_collection',
              'automatic_email','production_restore','production_security_review']
    # This program has no production promotion path, even if a caller forges a boolean checklist.
    return {'production_allowed':False,'environment':'isolated_only',
            'blocking':[k for k in required if evidence.get(k) is not True],
            'reason':'isolated acceptance cannot authorize production publication'}


def collect(root=ROOT):
    root.mkdir(parents=True,exist_ok=True)
    checks={}
    stats=None
    try:
        stats=json.loads(query("""SET SESSION AUTHORIZATION bi_v4_reconciler;
          SELECT json_build_object('source_age',extract(epoch FROM now()-max(captured_at)),
          'upload_age',extract(epoch FROM now()-max(received_at)),
          'processed_age',extract(epoch FROM now()-max(processed_at)),
          'pending',count(*) FILTER(WHERE status IN ('received','processing')),
          'oldest_pending',extract(epoch FROM now()-min(received_at) FILTER(WHERE status IN ('received','processing'))),
          'failed',count(*) FILTER(WHERE status IN ('failed','quarantined')),
          'lease_expired',count(*) FILTER(WHERE status='processing' AND lease_until<now())) FROM ingest.batches WHERE test_only;"""))
        try:
            stamp=float(command(['docker','exec','bi-v4-cloud-isolated-worker-1','cat','/tmp/bi-worker-heartbeat']).decode())
            stats['heartbeat_age']=time.time()-stamp
        except (subprocess.SubprocessError,ValueError):
            stats['heartbeat_age']=None
        rows=json.loads(query("SET SESSION AUTHORIZATION bi_v4_reconciler; SELECT coalesce(json_agg(json_build_object('name',private_name,'sha',digest)),'[]') FROM ingest.batches WHERE test_only;"))
        raw=Path('/var/lib/docker/volumes/bi-v4-cloud-isolated_raw_data/_data')
        expected={r['name'] for r in rows}
        raw_ok=all(Path(r['name']).name==r['name'] and (raw/r['name']).is_file() and hashlib.sha256((raw/r['name']).read_bytes()).hexdigest()==r['sha'] for r in rows)
        raw_ok=raw_ok and {p.name for p in raw.iterdir() if p.is_file() and p.suffix in ('.xlsx', '.json')}==expected and not list(raw.glob('*.partial'))
        backup=root/'backup-status.json'
        status=json.loads(backup.read_text()) if backup.exists() else {}
        backup_ok=status.get('status') in ('verified','running') and 0<=time.time()-status.get('verified_at',0)<26*3600
        disk=shutil.disk_usage('/opt')
        checks.update(evaluate(stats,100*disk.free/disk.total,raw_ok,backup_ok))
    except (subprocess.SubprocessError,ValueError,OSError):
        checks['database_down']=True
    for name,url in [('https_receiver','https://192.0.2.14/health/live')]:
        try:
            with urllib.request.urlopen(url,timeout=10) as response:
                checks[name+'_down']=response.status!=200
        except Exception:
            checks[name+'_down']=True
    try:
        body=b'{"brand_id":"9000003","date_from":"2026-10-12","date_to":"2026-10-13","metrics":["\\u51c0G"]}'
        urllib.request.urlopen(urllib.request.Request('https://192.0.2.14/v1/bi/tenants/00000000-0000-0000-0000-000000000000/crm-brand-day/query',data=body,headers={'Content-Type':'application/json'}),timeout=10)
        checks['metrics_unauthenticated_access']=True
        checks['metrics_down']=False
    except urllib.error.HTTPError as exc:
        checks['metrics_unauthenticated_access']=False
        checks['metrics_down']=exc.code!=401
    except Exception:
        checks['metrics_down']=True
    try:
        with socket.create_connection(('192.0.2.14',443),timeout=5) as sock:
            with ssl.create_default_context().wrap_socket(sock,server_hostname='192.0.2.14') as tls:
                checks['certificate_expiring']=ssl.cert_time_to_seconds(tls.getpeercert()['notAfter'])-time.time()<86400
    except Exception:
        checks['certificate_expiring']=True
    events=transition(root,checks)
    atomic(root/'latest.json',{'observed_at':time.time(),'checks':checks,'stats':stats,'production_allowed':False})
    print(json.dumps({'checks':checks,'transitions':events}))
    return checks


if __name__=='__main__':
    os.umask(0o077)
    collect()
