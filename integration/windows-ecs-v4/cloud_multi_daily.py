"""Serial isolated brand jobs; independent daily receipts, bounded retries, no partial handoff."""
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from cloud_daily_guard import accepted_today, exported_today
from collection_exit import final_status
from brand_scope import approved_scope
from source_session_store import fingerprint, publish_auth, login_blocked, atomic_json

ROOT = Path('/opt/bi-collector-isolated')


def brand_root(root, brand_id):
    if not isinstance(brand_id, str) or not brand_id.isdigit() or len(brand_id) > 20:
        raise ValueError('invalid_brand_path')
    return root / 'state' if brand_id == '9000003' else root / 'state/brands' / brand_id


def run_brands(entries, read_status, collect, now, report):
    results=[]
    for entry in entries:
        approved_scope(entry['source_brand_id'], entry['brand_name'])
        if accepted_today(read_status(entry), now, entry['brand_name']):
            result='already_partial_today' if read_status(entry).get('collection_status')=='partial' else 'already_exported_today'
        else:
            try:
                code=collect(entry)
                result='exported' if code==0 and exported_today(read_status(entry), datetime.now(timezone.utc), entry['brand_name']) else 'failed'
            except (OSError, ValueError, subprocess.SubprocessError):
                result='failed'
        status=read_status(entry)
        if result=='exported' and status.get('collection_status')=='partial':result='partial_exported'
        results.append({'source_brand_id':entry['source_brand_id'],'brand_name':entry['brand_name'],'result':result,
                        'run_id':status.get('run_id'),'started_at':status.get('started_at'),
                        'completed_at':status.get('completed_at'),'snapshot_digest':status.get('snapshot_digest'),
                        'error_code':status.get('error_code'),'source_error_code':status.get('source_error_code'),'available_tables':status.get('available_table_count'),'unavailable_tables':status.get('unavailable_table_count'),'unavailable_reasons':status.get('unavailable_reasons',[])})
        report(results)
        if status.get('source_error_code')=='LOGIN_REQUIRED' or status.get('error_code')=='LOGIN_REQUIRED':
            # Waiting for operator authorization is not a transient retry failure.
            return 0
    return 2 if any(r['result']=='failed' for r in results) else 0


def main():
    os.umask(0o077)
    with (ROOT/'multi-brand.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print('MULTI_BRAND_ALREADY_RUNNING');return 0
        common=ROOT/'state/collector/auth-state.bin'
        gate=ROOT/'state/collector/source-auth-blocked.json'
        try:marker=json.loads(gate.read_text())
        except (OSError,ValueError):marker={}
        if login_blocked(marker,fingerprint(common)):
            print('SOURCE_AUTH_WAITING_FOR_OPERATOR');return 0
        cfg=json.loads((ROOT/'multi-brand-runtime.json').read_text())
        if cfg.get('test_only') is not True:raise ValueError('isolated_only')
        entries=cfg['brands']
        if len({e['source_brand_id'] for e in entries})!=len(entries):raise ValueError('duplicate_brand')
        def read_status(e):
            try:
                base=brand_root(ROOT,e['source_brand_id'])/'collector'
                status=json.loads((base/'collection-status.json').read_text())
                if status.get('status')=='exported':status['snapshot_digest']=hashlib.sha256((base/'api-datasets.json').read_bytes()).hexdigest()
                return status
            except (OSError,ValueError):return {}
        def collect(e):
            root=brand_root(ROOT,e['source_brand_id']);auth=root/'collector/auth-state.bin'
            common=ROOT/'state/collector/auth-state.bin'
            generation=fingerprint(common)
            if auth!=common:
                publish_auth(common,auth,None)
            before=fingerprint(auth)
            cmd=['docker','run','--rm','--name','bi-source-daily','--user','10001:10001','--read-only',
                 '--tmpfs','/tmp:size=512m,mode=1777','--shm-size','256m','--memory','2048m' if e['source_brand_id']=='900002' else '1536m',
                 '--memory-swap','3072m' if e['source_brand_id']=='900002' else '2560m','--memory-swappiness','60','--cpus','1','--pids-limit','256',
                 '--cap-drop','ALL','--security-opt','no-new-privileges',
                 '-v',str(ROOT/'partial-failures-20261110/code')+':/code:ro','-v',str(root)+':/state',
                 '-v',str(ROOT/'secrets/session_key')+':/run/secrets/session_key:ro',
                 'bi-source-collector:20261102-login','node','/code/cloud_collect.mjs','/collector','/state/collector',e['brand_name']]
            try:
                code=subprocess.call(cmd,timeout=3600)
            except subprocess.TimeoutExpired:
                subprocess.call(['docker','stop','-t','20','bi-source-daily'])
                code=124
            status=read_status(e)
            finished=final_status(status,code,datetime.now(timezone.utc).isoformat())
            if finished!=status:
                atomic_json(root/'collector/collection-status.json',finished);status=finished
            if status.get('source_error_code')=='LOGIN_REQUIRED' or status.get('error_code')=='LOGIN_REQUIRED':
                current=fingerprint(common)
                if current==generation:
                    atomic_json(gate,{'reason':'LOGIN_REQUIRED','generation':current,'at':datetime.now(timezone.utc).isoformat(),'test_only':True})
            elif auth!=common and fingerprint(auth)!=before:
                # A failed business report may still produce verified renewed auth.
                publish_auth(auth,common,generation)
            return code
        def report(results):
            p=ROOT/'state/multi-brand-status.json';tmp=Path(str(p)+'.partial')
            tmp.write_text(json.dumps({'checked_at':datetime.now(timezone.utc).isoformat(),'service_invocation_id':os.environ.get('INVOCATION_ID'),
                                       'test_only':True,'brands':results}))
            os.replace(str(tmp),str(p))
            invocation=os.environ.get('INVOCATION_ID','')
            if len(invocation)==32 and all(c in '0123456789abcdef' for c in invocation):
                history=ROOT/'state/multi-brand-history';history.mkdir(exist_ok=True)
                record=history/(invocation+'.json');temporary=Path(str(record)+'.partial')
                temporary.write_bytes(p.read_bytes());os.replace(str(temporary),str(record))
        return run_brands(entries,read_status,collect,datetime.now(timezone.utc),report)


if __name__=='__main__':raise SystemExit(main())
