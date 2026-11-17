"""BI-only root operations: encrypted OSS copies and continuous WAL delivery.

No static cloud credentials. Completed objects are immutable; no remote deletions.
"""
import base64
import email.utils
import gzip
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path('/opt/bi-resilience')
KEY=Path('/opt/bi-v4-ops/backup.key')
BUCKET='bi-isolated-dr-bp1et31v0kx8-20261026'
ROLE='bi-isolated-backup-20261026'
CLUSTERS={'facts':('bi-v4-cloud-isolated-postgres-1','bi-v4-cloud-isolated_postgres_data'),
          'identity':('bi-identity-isolated-postgres-1','bi-identity-isolated_identity_pg')}
PREFIX='bi-isolated/'


def command(args, data=None, timeout=180):
    p=subprocess.run(args,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    if p.returncode:
        raise RuntimeError('operation failed: '+args[0])
    return p.stdout


def atomic(path,data):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w') as stream:
        json.dump(data,stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(tmp),str(path))


def key_path(key):
    if not key.startswith(PREFIX) or not re.fullmatch(r'[A-Za-z0-9_./-]+',key) or '..' in key:
        raise ValueError('unapproved object key')
    return key


def credentials():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req=urllib.request.Request('http://192.0.2.18/latest/api/token',data=b'',method='PUT',
                              headers={'X-aliyun-ecs-metadata-token-ttl-seconds':'60'})
    token=opener.open(req,timeout=5).read().decode()
    req=urllib.request.Request('http://192.0.2.18/latest/meta-data/ram/security-credentials/'+ROLE,
                              headers={'X-aliyun-ecs-metadata-token':token})
    value=json.load(opener.open(req,timeout=5))
    if value.get('Code')!='Success':
        raise RuntimeError('instance credentials unavailable')
    return value


def request(method,key,body=None,extra=None,list_prefix=None,marker=''):
    if list_prefix is None:
        key=key_path(key)
    else:
        key_path(list_prefix)
        if method!='GET' or key!='':raise ValueError('invalid list operation')
    c=credentials()
    date=email.utils.formatdate(usegmt=True)
    headers={'Date':date,'Content-Type':'application/octet-stream','x-oss-security-token':c['SecurityToken']}
    headers.update(extra or {})
    canonical=''.join(k+':'+headers[k]+'\n' for k in sorted(headers) if k.startswith('x-oss-'))
    signing=method+'\n\napplication/octet-stream\n'+date+'\n'+canonical+'/'+BUCKET+'/'+key
    signature=base64.b64encode(hmac.new(c['AccessKeySecret'].encode(),signing.encode(),hashlib.sha1).digest()).decode()
    headers['Authorization']='OSS '+c['AccessKeyId']+':'+signature
    suffix=('?'+urllib.parse.urlencode({'prefix':list_prefix,'marker':marker,'max-keys':'1000'})) if list_prefix is not None else ''
    req=urllib.request.Request('https://'+BUCKET+'.oss-cn-shanghai.aliyuncs.com/'+key+suffix,headers=headers,data=body,method=method)
    try:
        with urllib.request.urlopen(req,timeout=90) as response:
            return response.read(),dict(response.headers)
    except urllib.error.HTTPError as exc:
        # Keep credentials/signatures out of logs; retain provider code for diagnosis.
        try:
            error=ET.fromstring(exc.read())
            atomic(ROOT/'oss-last-error.json',{'status':exc.code,'code':error.findtext('Code'),
                                               'request_id':error.findtext('RequestId')})
        except Exception:pass
        raise RuntimeError('OSS HTTP '+str(exc.code)) from None


def remote_keys(prefix):
    result=[]
    marker=''
    while True:
        body,_=request('GET','',list_prefix=prefix,marker=marker)
        root=ET.fromstring(body)
        for node in root.iter():node.tag=node.tag.rsplit('}',1)[-1]
        page=[key_path(node.findtext('Key')) for node in root.findall('Contents')]
        if not all(key.startswith(prefix) for key in page):raise ValueError('unexpected list prefix')
        result.extend(page)
        if root.findtext('IsTruncated')!='true':return result
        next_marker=root.findtext('NextMarker')
        if not next_marker or next_marker==marker:raise ValueError('invalid list pagination')
        marker=next_marker


def seal(path):
    return command(['openssl','enc','-aes-256-cbc','-pbkdf2','-iter','200000','-salt','-in',str(path),'-pass','file:'+str(KEY)])


def verify(body,tag):
    actual=hmac.new(bytes.fromhex(KEY.read_text().strip()),body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(actual,tag):
        raise ValueError('ciphertext authentication failed')


def upload(key,body):
    key_path(key)
    if len(body)>128*1024*1024:
        raise ValueError('single object exceeds isolated budget guard')
    ledger_path=ROOT/'uploads.json'
    ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    digest=hashlib.sha256(body).hexdigest()
    if key in ledger:
        if ledger[key]['sha256']!=digest:
            raise ValueError('immutable object conflict')
        return ledger[key]
    # Active object ledger limit; retired receipts are journaled by retention.
    if sum(v['bytes'] for v in ledger.values())+len(body)>5*1024**3:
        raise ValueError('5GiB budget guard reached; review cost before expansion')
    tag=hmac.new(bytes.fromhex(KEY.read_text().strip()),body,hashlib.sha256).hexdigest()
    try:
        request('PUT',key,body,{'x-oss-forbid-overwrite':'true','x-oss-meta-sha256':digest,'x-oss-meta-hmac':tag})
    except RuntimeError as exc:
        if str(exc)!='OSS HTTP 409':
            raise
    downloaded,headers=request('GET',key)
    if hashlib.sha256(downloaded).hexdigest()!=digest:
        raise ValueError('download digest mismatch')
    verify(downloaded,tag)
    receipt={'sha256':digest,'hmac':tag,'bytes':len(body),'verified_at':time.time()}
    ledger[key]=receipt
    atomic(ledger_path,ledger)
    return receipt


def sync():
    sent=0
    logical_errors=[]
    for label,root in [('facts',Path('/opt/bi-v4-ops')),('identity',Path('/opt/bi-identity-ops'))]:
        status=json.loads((root/'backup-status.json').read_text())
        if status.get('status')!='verified':
            if status.get('status')!='running' or time.time()-status.get('verified_at',0)>26*3600:
                logical_errors.append(label)
            continue
        path=root/'backups'/status['archive']
        if path.parent!=root/'backups' or path.suffix!='.enc':
            raise ValueError('invalid archive path')
        body=path.read_bytes()
        if hashlib.sha256(body).hexdigest()!=status['ciphertext_sha256']:
            raise ValueError('logical backup changed')
        tagpath=path.with_suffix('.hmac')
        if not tagpath.exists():
            tagpath=path.with_name(path.name.replace('.tar.enc','.hmac'))
        verify(body,tagpath.read_text().strip())
        upload(PREFIX+'logical/'+label+'/'+path.name,body)
        sent+=1
    for label,(container,_) in CLUSTERS.items():
        volume=json.loads(command(['docker','inspect',container]))[0]['Mounts']
        host=next(Path(v['Source']) for v in volume if v['Destination']=='/var/lib/postgresql/data')
        spool=host/'bi_archive'
        if not spool.exists():
            continue
        for path in sorted(spool.glob('*.gz')):
            if not re.fullmatch(r'[A-F0-9]{24}(?:\.[A-F0-9]{8}\.backup)?\.gz|[A-F0-9]{8}\.history\.gz',path.name):
                raise ValueError('unexpected WAL name')
            receipt=path.with_suffix('.uploaded')
            if receipt.exists():
                # Only authenticated delivered spool files older than seven days.
                if time.time()-receipt.stat().st_mtime>7*86400:
                    path.unlink()
                    receipt.unlink()
                continue
            # Cache ciphertext across retries so object identity remains stable.
            encrypted=ROOT/(label+'-'+path.name+'.enc')
            if not encrypted.exists():
                encrypted.write_bytes(seal(path))
            info=upload(PREFIX+'wal/'+label+'/'+path.name+'.enc',encrypted.read_bytes())
            atomic(receipt,info)
            receipt.chmod(0o644)  # pg_basebackup must read non-secret receipts in PGDATA.
            encrypted.unlink()
            sent+=1
    if logical_errors:raise RuntimeError('logical backups not verified: '+','.join(logical_errors))
    atomic(ROOT/'sync-status.json',{'status':'verified','verified_at':time.time(),'objects_checked':sent})


def basebackup():
    stamp=time.strftime('%Y%m%d_%H%M%S',time.gmtime())
    result={}
    for label,(container,_) in CLUSTERS.items():
        remote='/tmp/bi-base-'+stamp+'-'+label
        with tempfile.TemporaryDirectory(prefix='base-'+label+'-',dir=str(ROOT)) as directory:
            work=Path(directory)
            try:
                command(['docker','exec','-u','postgres',container,'pg_basebackup','--no-password','-U','postgres','-D',remote,'-X','stream','-c','fast','--max-rate=16384'])
                command(['docker','cp',container+':'+remote,str(work/'data')])
                command(['docker','exec','-u','postgres',container,'pg_verifybackup',remote])
                bundle=work/'base.tar.gz'
                with tarfile.open(str(bundle),'w:gz',compresslevel=6) as archive:
                    archive.add(str(work/'data'),arcname='data')
                object_key=PREFIX+'base/'+label+'/'+stamp+'.tar.gz.enc'
                result[label]={'key':object_key,'receipt':upload(object_key,seal(bundle))}
            finally:
                command(['docker','exec',container,'rm','-rf',remote])
    status={'status':'verified','verified_at':time.time(),'clusters':result}
    atomic(ROOT/'base-status.json',status)
    upload(PREFIX+'catalog/'+stamp+'.json.enc',seal(ROOT/'base-status.json'))


def monitor():
    sys.path.insert(0,'/opt/bi-identity-ops')
    from identity_ops import notify
    from ops_monitor import transition
    now=time.time()
    checks={}
    if (ROOT/'retention-enabled').exists():
        try:
            status=json.loads((ROOT/'retention-status.json').read_text())
            checks['resilience_retention_failed']=status.get('status') not in ('ready','warming_up') or not 0<=now-status.get('completed_at',0)<26*3600
        except Exception:checks['resilience_retention_failed']=True
    for kind,limit in [('sync',300),('base',26*3600)]:
        try:
            status=json.loads((ROOT/(kind+'-status.json')).read_text())
            checks['resilience_'+kind+'_stale']=not(status.get('status')=='verified' and 0<=now-status.get('verified_at',0)<limit)
        except Exception:checks['resilience_'+kind+'_stale']=True
    total=0
    try:
        total=sum(v['bytes'] for v in json.loads((ROOT/'uploads.json').read_text()).values())
        checks['resilience_budget_review_needed']=total>4*1024**3
    except Exception:checks['resilience_upload_ledger_invalid']=True
    usage=shutil.disk_usage(str(ROOT))
    checks['resilience_disk_low']=usage.free/usage.total<0.25
    for label,(container,_) in CLUSTERS.items():
        try:
            mounts=json.loads(command(['docker','inspect',container]))[0]['Mounts']
            host=next(Path(v['Source']) for v in mounts if v['Destination']=='/var/lib/postgresql/data')
            pending=[p for p in (host/'bi_archive').glob('*.gz') if not p.with_suffix('.uploaded').exists()]
            checks['resilience_'+label+'_remote_wal_lag']=any(now-p.stat().st_mtime>600 for p in pending)
            mode=command(['docker','exec',container,'psql','-U','postgres','-At','-c','SHOW archive_mode']).strip()
            checks['resilience_'+label+'_archiving_disabled']=mode!=b'on'
        except Exception:checks['resilience_'+label+'_inspect_failed']=True
    transition(ROOT/'monitor',checks)
    notify(ROOT/'monitor')
    atomic(ROOT/'monitor-status.json',{'checked_at':now,'checks':checks,'active':[k for k,v in checks.items() if v],
                                     'uploaded_bytes':total,'lifetime_upload_limit_bytes':5*1024**3})


if __name__=='__main__':
    os.umask(0o077)
    ROOT.mkdir(mode=0o700,exist_ok=True)
    try:
        {'sync':sync,'base':basebackup,'monitor':monitor}[sys.argv[1]]()
    except Exception as exc:
        atomic(ROOT/(sys.argv[1]+'-failure.json'),{'at':time.time(),'type':type(exc).__name__,'message':str(exc)[:150]})
        raise SystemExit(type(exc).__name__+': '+str(exc)[:150])
