"""Bounded real isolated-service interruptions, always restart in finally."""
import json
import tempfile
import time
from pathlib import Path
from ops_monitor import ROOT, collect, command, query
from ops_backup import verify_envelope


if __name__=='__main__':
    for container,code in [('bi-v4-cloud-isolated-worker-1','worker_missing'),
                           ('bi-v4-cloud-isolated-postgres-1','database_down'),
                           ('bi-v4-cloud-isolated-metrics-1','metrics_down')]:
        command(['docker','stop','-t','5',container])
        try:
            assert collect()[code]
            before=len(json.loads((ROOT/'state.json').read_text())['journal'])
            assert collect()[code]
            assert len(json.loads((ROOT/'state.json').read_text())['journal'])==before
        finally:
            command(['docker','start',container])
        for _ in range(20):
            if not collect().get(code,True):
                break
            time.sleep(1)
        else:
            raise RuntimeError('Recovery did not complete: '+code)
        print('REAL_FAULT_RECOVERED='+code,flush=True)
    status=json.loads((ROOT/'backup-status.json').read_text())
    original=ROOT/'backups'/status['archive']
    tag=original.with_name(original.name.replace('.tar.enc','.hmac')).read_text()
    key=bytes.fromhex((ROOT/'backup.key').read_text().strip())
    with tempfile.TemporaryDirectory(prefix='corrupt-test-',dir=ROOT) as folder:
        corrupted=Path(folder)/'backup.enc'
        data=bytearray(original.read_bytes())
        data[len(data)//2]^=1
        corrupted.write_bytes(data)
        try:
            verify_envelope(corrupted,key,tag)
        except ValueError:
            print('REAL_BACKUP_TAMPER_REJECTED=PASS')
        else:
            raise RuntimeError('Tamper not detected')
    assert query('SELECT count(*) FROM ingest.crm_current')=='90'
    assert query('SELECT count(*) FROM ingest.crm_history')=='90'
    print('P5_FAULT_ACCEPTANCE=PASS')
