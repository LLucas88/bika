"""No production promotion in an isolated acceptance tool."""
import json
from ops_monitor import ROOT, release_gate

if __name__=='__main__':
    backup=ROOT/'backup-status.json'
    evidence={'isolated_restore':backup.exists() and json.loads(backup.read_text()).get('status')=='verified'}
    print(json.dumps(release_gate(evidence)))
    raise SystemExit(2)
