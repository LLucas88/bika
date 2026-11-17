"""No plaintext auth processing; CAS over encrypted bytes, matching Node lock."""
import hashlib, json, os, time, uuid
from pathlib import Path

def fingerprint(file):
    try: return hashlib.sha256(Path(file).read_bytes()).hexdigest()
    except FileNotFoundError: return None

def login_blocked(marker, generation):
    return bool(generation and marker.get('reason') == 'LOGIN_REQUIRED' and marker.get('generation') == generation)

def publish_auth(candidate, target, expected):
    target=Path(target);lock=Path(str(target)+'.lock');until=time.monotonic()+10
    while True:
        try:
            lock.mkdir(mode=0o700)
            break
        except FileExistsError:
            if time.monotonic()>until: raise RuntimeError('AUTH_STATE_LOCK_BUSY')
            time.sleep(.03)
    temp=Path(str(target)+'.'+uuid.uuid4().hex+'.partial')
    try:
        if expected is not None and fingerprint(target)!=expected:return False
        temp.write_bytes(Path(candidate).read_bytes());temp.chmod(0o600)
        if os.name=='posix' and os.geteuid()==0:os.chown(temp,10001,10001)
        temp.replace(target);return True
    finally:
        if temp.exists():temp.unlink()
        lock.rmdir()

def atomic_json(file, value):
    file=Path(file);temp=Path(str(file)+'.'+uuid.uuid4().hex+'.partial')
    temp.write_text(json.dumps(value));temp.chmod(0o600)
    if os.name=='posix' and os.geteuid()==0:os.chown(temp,10001,10001)
    temp.replace(file)
