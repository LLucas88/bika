"""Pass only public OIDC identifiers to the restricted provisioning container."""
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
accounts = json.loads((root / '.local/p1-accounts.json').read_text('utf-8'))
public = {name: {'email': value['email'], 'subject': value['subject']} for name, value in accounts.items()}
result = subprocess.run(['docker', 'compose', 'run', '--rm', '-T', 'provision', 'python', 'scripts/provision.py', 'local-fixtures'],
                        cwd=root, input=json.dumps(public), text=True, capture_output=True)
if result.returncode:
    raise RuntimeError('Provisioning failed; inspect the local container log without exposing credentials')
value = json.loads(result.stdout)
(root / '.local/p1-workspaces.json').write_text(json.dumps(value), 'utf-8')
print('PASS: synthetic A/B tenants, scoped viewer and platform admin provisioned; identifiers saved privately')
