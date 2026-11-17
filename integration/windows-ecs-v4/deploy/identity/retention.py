"""Seven-day PITR retention. Fail closed; never infer WAL age from object mtime.

Caller holds ops.lock across inventory, restore proof and deletions.
No bucket lifecycle rules: timelines and unknown objects are preserved or block.
"""
import gzip
import hashlib
import io
import json
import email.utils
import os
import re
import tarfile
import time
from pathlib import Path
import resilience_ops as ops

DAYS=7


def segno(name,size):
    if not re.fullmatch(r'[0-9A-F]{24}',name):raise ValueError('invalid WAL segment')
    per=0x100000000//size
    low=int(name[16:],16)
    if low>=per:raise ValueError('invalid WAL segment offset')
    return int(name[8:16],16)*per+low


def plan(catalogs,objects,cutoff,prefix):
    """Pure planner; cutoff injected only for explicit technical test timelines."""
    ops.key_path(prefix)
    rows=sorted(catalogs,key=lambda r:(r['completed_at'],r['key']))
    if not rows:raise ValueError('no authenticated catalogs')
    for row in rows:
        if not row['key'].startswith(prefix+'catalog/') or row['key'] not in objects:
            raise ValueError('catalog scope or existence')
        if set(row['clusters'])!={'facts','identity'}:raise ValueError('incomplete cluster pair')
        for label,c in row['clusters'].items():
            if not c['key'].startswith(prefix+'base/'+label+'/') or c['key'] not in objects:
                raise ValueError('base scope or existence')
            if c['segment_size']!=16777216:raise ValueError('unsupported WAL segment size')
            if int(c['start_segment'][:8],16)!=c['timeline']:raise ValueError('timeline mismatch')
    # Keep a window anchor AND another distinct newer physical backup pair.
    eligible=[r for r in rows if r['completed_at']<=cutoff and any(
        newer['completed_at']>r['completed_at'] and all(newer['clusters'][k]['key']!=r['clusters'][k]['key']
        for k in ['facts','identity']) for newer in rows)]
    if not eligible:return {'status':'warming_up','delete':[],'cutoff':cutoff,'reason':'no window anchor plus newer independent pair'}
    anchor=eligible[-1]
    keep=[r for r in rows if r['completed_at']>=anchor['completed_at']]
    protected=set(r['key'] for r in keep)
    protected.update(c['key'] for r in keep for c in r['clusters'].values())
    delete=set()
    for row in rows:
        if row in keep:continue
        delete.add(row['key'])
        delete.update(c['key'] for c in row['clusters'].values() if c['key'] not in protected)
    for label in ['facts','identity']:
        c=anchor['clusters'][label]
        if any((r['clusters'][label]['system_id'],r['clusters'][label]['timeline'])!=(c['system_id'],c['timeline']) for r in rows):
            raise ValueError('cluster identity or timeline changed; manual chain review required')
        floor=segno(c['start_segment'],c['segment_size'])
        available=set()
        for key in objects:
            if not key.startswith(prefix+'wal/'+label+'/'):continue
            filename=key.rsplit('/',1)[1]
            match=re.fullmatch(r'([0-9A-F]{24})\.gz\.enc',filename)
            if not match:continue  # all history, backup history and unknown names retained
            name=match.group(1)
            if int(name[:8],16)!=c['timeline']:raise ValueError('foreign WAL timeline; preserve all')
            n=segno(name,c['segment_size'])
            if n<floor:delete.add(key)
            else:available.add(n)
        if not available or min(available)!=floor or len(available)!=max(available)-floor+1:
            raise ValueError('WAL gap; no deletion allowed')
        for row in keep:
            if segno(row['clusters'][label]['start_segment'],c['segment_size']) not in available:
                raise ValueError('newer base WAL missing')
    # Logical dumps do not participate in PITR. Preserve at least two per cluster;
    # server upload time is deliberately more conservative than filename age.
    for label in ['facts','identity']:
        logical=sorted([(v['uploaded_at'],k) for k,v in objects.items()
                        if k.startswith(prefix+'logical/'+label+'/') and 'uploaded_at' in v])
        for uploaded,key in logical[:-2]:
            if uploaded<cutoff:delete.add(key)
    if delete & protected:raise ValueError('protected object selected')
    return {'status':'ready','cutoff':cutoff,'anchor':anchor['key'],'delete':sorted(delete),
            'protected':sorted(protected),'delete_bytes':sum(objects[k]['bytes'] for k in delete)}


def authenticated(key):
    body,headers=ops.request('GET',key)
    h={k.lower():v for k,v in headers.items()}
    ops.verify(body,h['x-oss-meta-hmac'])
    if hashlib.sha256(body).hexdigest()!=h['x-oss-meta-sha256']:raise ValueError('remote digest mismatch')
    return body,h


def decrypt(body):
    return ops.command(['openssl','enc','-d','-aes-256-cbc','-pbkdf2','-iter','200000','-pass','file:'+str(ops.KEY)],body)


def inventory(prefix):
    keys=ops.remote_keys(prefix)
    objects={}
    catalogs=[]
    # Authenticate every scoped object, not just its untrusted timestamp/name.
    clear_bases={}
    raw_catalogs=[]
    total=0
    for key in keys:
        _,h=ops.request('HEAD',key)
        h={k.lower():v for k,v in h.items()}
        total+=int(h['content-length'])
    if total>128*1024**2:raise ValueError('retention readback exceeds 128MiB cost guard; review monthly budget')
    for key in keys:
        body,h=authenticated(key)
        objects[key]={'bytes':len(body),'etag':h['etag'],'sha256':h['x-oss-meta-sha256'],
                      'uploaded_at':email.utils.parsedate_to_datetime(h['last-modified']).timestamp()}
        if key.startswith(prefix+'base/'):
            with tarfile.open(fileobj=io.BytesIO(decrypt(body)),mode='r:gz') as tar:
                manifest=json.load(tar.extractfile('data/backup_manifest'))
                label=tar.extractfile('data/backup_label').read().decode()
                ranges=manifest['WAL-Ranges']
                if len(ranges)!=1:raise ValueError('multi-timeline base unsupported')
                start=re.search(r'START WAL LOCATION: .*\(file ([0-9A-F]{24})\)',label).group(1)
                clear_bases[key]={'key':key,'system_id':str(manifest['System-Identifier']),
                                 'timeline':ranges[0]['Timeline'],'segment_size':16777216,'start_segment':start}
        elif key.startswith(prefix+'catalog/'):
            raw_catalogs.append((key,json.loads(decrypt(body).decode())))
        elif re.fullmatch(re.escape(prefix)+r'wal/(facts|identity)/[0-9A-F]{24}\.gz\.enc',key):
            if len(gzip.decompress(decrypt(body)))!=16777216:raise ValueError('invalid archived WAL size')
    for key,raw in raw_catalogs:
        if raw['status']!='verified':raise ValueError('unverified catalog')
        if not 0<raw['verified_at']<=time.time()+300:raise ValueError('invalid catalog time')
        clusters={}
        for label,info in raw['clusters'].items():
            basekey=info['key']
            if objects[basekey]['sha256']!=info['receipt']['sha256']:raise ValueError('catalog base binding mismatch')
            clusters[label]=clear_bases[basekey]
        catalogs.append({'key':key,'completed_at':raw['verified_at'],'clusters':clusters})
    return catalogs,objects


def apply_deletes(decision,objects,prefix):
    # Must only be invoked after actual anchor recovery succeeds under ops.lock.
    if decision['status']!='ready':return []
    deleted=[]
    ordered=sorted(decision['delete'],key=lambda k:(0 if k.startswith(prefix+'catalog/') else 1,k))
    for key in ordered:
        if not key.startswith(prefix) or key in decision['protected']:raise ValueError('delete scope')
        body,h=authenticated(key)
        if h['etag']!=objects[key]['etag'] or hashlib.sha256(body).hexdigest()!=objects[key]['sha256']:
            raise ValueError('object changed after plan')
        # OSS DeleteObject has no documented If-Match guarantee. Safety requires
        # the exclusive writer lock plus immutable object names, not a fake CAS.
        ops.request('DELETE',key)
        try:
            ops.request('HEAD',key)
        except RuntimeError as exc:
            if str(exc)!='OSS HTTP 404':raise
        else:raise ValueError('deleted object still present; preserve ledger')
        # A deleted object must not remain in the active-capacity ledger.
        ledger_path=ops.ROOT/'uploads.json'
        ledger=json.loads(ledger_path.read_text())
        ledger.pop(key,None)
        ops.atomic(ledger_path,ledger)
        deleted.append(key)
        with (ops.ROOT/'retention-deletions.jsonl').open('a') as f:
            f.write(json.dumps({'at':time.time(),'key':key,'sha256':objects[key]['sha256'],'bytes':objects[key]['bytes']})+'\n')
            f.flush();os.fsync(f.fileno())
    return deleted


def run(apply=False):
    now=time.time()
    # Never accept caller-selected cutoff or prefix for the production entry point.
    prefix=ops.PREFIX
    catalogs,objects=inventory(prefix)
    decision=plan(catalogs,objects,now-DAYS*86400,prefix)
    decision.update(checked_at=now,policy_days=DAYS,remote_bytes=sum(v['bytes'] for v in objects.values()))
    ops.atomic(ops.ROOT/'retention-plan.json',decision)
    if apply and decision['delete']:
        proof=json.loads((ops.ROOT/'retention-acceptance.json').read_text())
        if proof.get('result')!='PASS' or proof.get('policy_days')!=DAYS or proof.get('code_sha256')!=hashlib.sha256(Path(__file__).read_bytes()).hexdigest():
            raise ValueError('cloud isolated retention acceptance missing for this code')
        import restore_offsite
        restore_offsite.run(catalog_key=decision['anchor'],sync_now=True)
        # Refresh after the restore's explicit WAL delivery before deletion.
        latest_catalogs,latest_objects=inventory(prefix)
        refreshed=plan(latest_catalogs,latest_objects,now-DAYS*86400,prefix)
        if refreshed['delete']!=decision['delete']:raise ValueError('inventory changed; replan next run')
        deleted=apply_deletes(decision,latest_objects,prefix)
        decision['deleted']=deleted
        if any(k in ops.remote_keys(prefix) for k in deleted):raise ValueError('delete readback failure')
    decision['completed_at']=time.time()
    ops.atomic(ops.ROOT/'retention-status.json',decision)
    print(json.dumps(decision))


if __name__=='__main__':
    import fcntl
    import sys
    os.umask(0o077)
    lock=(ops.ROOT/'ops.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX)
    try:
        if sys.argv[1:] not in ([],['--apply']):raise ValueError('unsupported retention arguments')
        run(apply=sys.argv[1:] == ['--apply'])
    except Exception as exc:
        ops.atomic(ops.ROOT/'retention-status.json',{'status':'failed','at':time.time(),'error':type(exc).__name__+': '+str(exc)[:150]})
        raise
