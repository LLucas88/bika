"""Test production export mount contract with an isolated Docker volume, no application data."""
import argparse
from pathlib import Path
import subprocess
from uuid import uuid4

import yaml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python-image', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    services = yaml.safe_load((root / 'infra/compose/compose.production.yaml').read_text())['services']
    mounts = {}
    for service in ('api', 'export-worker'):
        mounts[service] = next(v for v in services[service]['volumes']
                               if isinstance(v, dict) and v.get('target') == '/var/lib/bi-exports')
    assert mounts['api']['source'] == mounts['export-worker']['source']
    assert mounts['api']['read_only'] and not mounts['export-worker']['read_only']
    volume = 'bi-p6-export-mount-' + uuid4().hex
    names = []

    def docker(*command):
        return subprocess.check_output(['docker', *command], text=True, timeout=60).strip()

    def run(suffix, code, *, readonly=False, user='10001:10001'):
        name = volume + '-' + suffix
        names.append(name)
        mount = f'type=volume,src={volume},dst=/var/lib/bi-exports' + (',readonly' if readonly else '')
        return docker('run', '--rm', '--pull=never', '--name', name, '--network', 'none',
                      '--user', user, '--read-only', '--mount', mount,
                      args.python_image, 'python', '-c', code)

    try:
        docker('volume', 'create', volume)
        run('init', "import os; os.chown('/var/lib/bi-exports',10001,10001)", user='0:0')
        run('worker', "from pathlib import Path; Path('/var/lib/bi-exports/synthetic.csv').write_text('fixture,value\\nA,1\\n')",
            readonly=mounts['export-worker']['read_only'])
        print(run('api', '''from pathlib import Path
import errno
p=Path('/var/lib/bi-exports/synthetic.csv')
assert p.read_text() == 'fixture,value\\nA,1\\n'
try:
    p.write_text('unauthorized-write')
except OSError as error:
    assert error.errno == errno.EROFS
else:
    raise AssertionError('API mount allowed writes')
print('PASS: worker write, API shared read, API write rejected EROFS (UID 10001)')
''', readonly=mounts['api']['read_only']))
    finally:
        for name in reversed(names):
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=30)
        subprocess.run(['docker', 'volume', 'rm', volume], check=True, capture_output=True, timeout=30)


if __name__ == '__main__':
    main()
