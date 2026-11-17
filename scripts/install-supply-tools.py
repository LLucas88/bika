"""Pinned official release assets, SHA256 verified before execution (Linux AMD64)."""
import hashlib
import io
import os
from pathlib import Path
import tarfile
from urllib.request import urlopen

TOOLS = {
    'cosign': ('https://github.com/sigstore/cosign/releases/download/v3.1.4/cosign-linux-amd64',
               '424e2c97d0b45fd7a6b608a87f090f35633f4c23ece5f092d48bba11aaf4bbfa'),
    'trivy': ('https://github.com/aquasecurity/trivy/releases/download/v0.76.1/trivy_0.76.1_Linux-64bit.tar.gz',
              'c7cbe3137fb8a48a17574bede3dd6beb16742d1e9772929940fc90082c39d9c0'),
}
target = Path('.local/supply-tools').resolve()
target.mkdir(parents=True, exist_ok=True)
for name, (url, digest) in TOOLS.items():
    with urlopen(url, timeout=120) as response:
        data = response.read()
    assert hashlib.sha256(data).hexdigest() == digest, 'TOOL_DIGEST_MISMATCH'
    if name == 'trivy':
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
            data = archive.extractfile('trivy').read()
    (target / name).write_bytes(data)
    (target / name).chmod(0o755)
with open(os.environ['GITHUB_PATH'], 'a') as output:
    output.write(str(target) + '\n')
print('Pinned Cosign v3.1.4 / Trivy v0.76.1 verified')
