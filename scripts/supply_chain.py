"""Candidate-only publication and fail-closed security evidence; never deploys."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO = 'OWNER/bika'
ISSUER = 'https://token.actions.githubusercontent.com'
IDENTITY = 'https://github.com/OWNER/bika/.github/workflows/image-candidates.yml@refs/heads/codex/p6-ci-validation'
ORIGINAL_MANIFEST = {'previous': 'sha256:efa3cb44739465be594a3e14c5e00e748ed410e3de6af53e6219e0610ae085b3',
                     'incompatible': 'sha256:3fca1dd8bcdd850256ad07f8fd5b17e8ca4ce9766551d241bab2e3912ceaefb3'}
# Config hashes independently verified from the SHA256-bound docker-save archive.
# Classic Docker reports config ID; Desktop containerd reports manifest ID.
OLD = {'previous': 'sha256:6c04fae3bad769232ab9fcc113e86da096b37af870c1f03bd062b64ba0dbcdc8',
       'incompatible': 'sha256:257136e7d35763ef0f1fc393db28f14a40714f983bacf87332674b09242cf5f1'}
OUT = Path('supply-evidence')
ORIGINAL_V3014_REF = 'ghcr.io/OWNER/bika-runtime@sha256:70d324b32d4cecadf9751c4ffd3fe170e9620e2ca8783a11f3a88ecff1fc9d73'
TREE_PROBE = """import hashlib,pathlib
root=pathlib.Path('/workspace'); h=hashlib.sha256()
for p in sorted(root.rglob('*')):
 if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
  h.update(str(p.relative_to(root)).encode()+b'\\0'+p.read_bytes()+b'\\0')
print(h.hexdigest())
"""


def application_hash(ref):
    return output(['docker', 'run', '--rm', '--network', 'none', '--read-only', ref, 'python', '-c', TREE_PROBE])


def validate_repair(original, repaired):
    if not re.fullmatch('[a-f0-9]{64}', original) or original != repaired:
        raise ValueError('ORIGINAL_APPLICATION_TREE_MUST_MATCH')


def release_eligible(images):
    return all(images.get(r, {}).get('scan_clean') is True and images.get(r, {}).get('signature_verified') is True
               for r in ('current', 'web', 'repaired'))


def validate_ref(ref):
    if not re.fullmatch(r'ghcr.io/OWNER/bika-(runtime|web)@sha256:[a-f0-9]{64}', ref):
        raise ValueError('APPROVED_IMMUTABLE_IMAGE_REQUIRED')


def validate_negative(code, report):
    if (not code or report.get('status') != 'BLOCKED' or report.get('reason') != 'MIGRATION_NOT_READY'
            or report.get('schema_before') != 'v3014' or report.get('schema_after') != 'v3014'):
        raise ValueError('EXPECTED_INCOMPATIBILITY_NOT_PROVEN')


def scan_gate(scan, image_id):
    if scan.get('Metadata', {}).get('ImageID') != image_id or not scan.get('Results'):
        raise ValueError('INCOMPLETE_OR_WRONG_IMAGE_SCAN')
    clean = True
    for result in scan['Results']:
        if not result.get('Target') or result.get('Class') not in ('os-pkgs', 'lang-pkgs'):
            raise ValueError('INVALID_SCAN_RESULT')
        for vuln in result.get('Vulnerabilities') or []:
            if not vuln.get('VulnerabilityID') or vuln.get('Severity') not in ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'UNKNOWN'):
                raise ValueError('INVALID_VULNERABILITY')
            clean &= vuln['Severity'] not in ('HIGH', 'CRITICAL', 'UNKNOWN')
    return clean


def run(args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def output(args):
    return run(args, capture_output=True).stdout.strip()


def image_id(ref):
    return output(['docker', 'image', 'inspect', ref, '--format', '{{.Id}}'])


def scan(ref, role):
    path = OUT / (role + '-scan.json')
    run(['trivy', 'image', '--scanners', 'vuln', '--list-all-pkgs', '--timeout', '10m',
         '--format', 'json', '--output', str(path), ref])
    run(['trivy', 'image', '--format', 'cyclonedx', '--output', str(OUT / (role + '-sbom.json')), ref])
    return scan_gate(json.loads(path.read_text()), image_id(ref))


def build():
    sha = os.environ['SOURCE_SHA']
    assert re.fullmatch('[a-f0-9]{40}', sha)
    runs = json.loads(output(['gh', 'api', f'repos/{REPO}/actions/workflows/p0.yml/runs?head_sha={sha}&status=success']))
    assert any(r['head_sha'] == sha and r['conclusion'] == 'success' for r in runs['workflow_runs']), 'SUCCESSFUL_SOURCE_CI_REQUIRED'
    run(['git', 'clone', '--no-checkout', '--shared', '.', '.local/publish-source'])
    run(['git', '-C', '.local/publish-source', 'checkout', '--detach', sha])
    archive = Path('import-input/old-images.tar.gz')
    expected = os.environ['IMPORT_SHA256']
    assert re.fullmatch('[a-f0-9]{64}', expected)
    with archive.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == expected, 'IMPORT_DIGEST_MISMATCH'
    run(['docker', 'load', '-i', str(archive)])
    for ref in OLD.values():
        assert image_id(ref) == ref
    manifest = {'source_sha': sha, 'import_archive_sha256': expected, 'release_ready': False, 'images': {}}
    for role in ('current', 'web', 'previous', 'incompatible', 'repaired'):
        package = 'web' if role == 'web' else 'runtime'
        tag = f'ghcr.io/OWNER/bika-{package}:candidate-{os.environ["GITHUB_RUN_ID"]}-{role}'
        if role == 'repaired':
            run(['docker', 'build', '-f', '.local/publish-source/infra/repaired-v3014.Dockerfile',
                 '--build-arg', 'ORIGINAL_IMAGE=' + manifest['images']['previous']['ref'],
                 '--build-arg', 'PATCHED_RUNTIME_IMAGE=' + manifest['images']['current']['ref'],
                 '--label', 'org.opencontainers.image.source=https://github.com/' + REPO,
                 '-t', tag, '.local/publish-source'])
            original_hash, repaired_hash = application_hash(OLD['previous']), application_hash(tag)
            validate_repair(original_hash, repaired_hash)
            manifest['repair_evidence'] = {'original_config': OLD['previous'],
                'original_application_sha256': original_hash, 'repaired_application_sha256': repaired_hash,
                'repair_recipe_sha': sha, 'not_original_artifact': True}
        elif role in OLD:
            run(['docker', 'tag', OLD[role], tag])
        else:
            dockerfile = 'apps/web/Dockerfile' if role == 'web' else 'infra/python.Dockerfile'
            args = ['docker', 'build', '--pull', '-f', f'.local/publish-source/{dockerfile}', '-t', tag,
                    '--label', 'org.opencontainers.image.source=https://github.com/' + REPO,
                    '--label', 'org.opencontainers.image.revision=' + sha]
            if role == 'current':
                args += ['--target', 'runtime']
            run(args + ['.local/publish-source'])
        local_id = image_id(tag)
        clean = scan(tag, role)
        # This is a private quarantine candidate, never a production/latest tag.
        run(['docker', 'push', tag])
        visibility = output(['gh', 'api', f'/users/LLucas88/packages/container/bi-saas-{package}', '--jq', '.visibility'])
        assert visibility == 'private', 'PRIVATE_PACKAGE_REQUIRED'
        refs = json.loads(output(['docker', 'image', 'inspect', tag, '--format', '{{json .RepoDigests}}']))
        ref = next(r for r in refs if r.startswith(tag.split(':')[0] + '@'))
        validate_ref(ref)
        manifest['images'][role] = {'ref': ref, 'image_id': local_id, 'scan_clean': clean,
            'origin': ('security-rebuild-of-original-v3014' if role == 'repaired' else
                       'original-local-import-no-source-provenance' if role in OLD else 'ci-verified-source-build'),
            'source_sha': None if role in OLD or role == 'repaired' else sha,
            'original_manifest': ORIGINAL_MANIFEST.get(role)}
        (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    print('Private candidates published; NOT production release approval')


def sign():
    manifest = json.loads((OUT / 'manifest.json').read_text())
    for role, entry in manifest['images'].items():
        ref = entry['ref']
        validate_ref(ref)
        run(['cosign', 'sign', '--yes', '-a', 'origin=' + entry['origin'], ref])
        result = output(['cosign', 'verify', '--certificate-identity', IDENTITY,
                         '--certificate-oidc-issuer', ISSUER, ref])
        (OUT / (role + '-signature.json')).write_text(result)
        entry['signature_verified'] = True
    # Real verification counterexamples must fail for identity/issuer, not connectivity.
    ref = manifest['images']['current']['ref']
    for label, identity, issuer in [('wrong-identity', IDENTITY + '-wrong', ISSUER),
                                    ('wrong-issuer', IDENTITY, ISSUER + '/wrong')]:
        result = subprocess.run(['cosign', 'verify', '--certificate-identity', identity,
                                 '--certificate-oidc-issuer', issuer, ref], capture_output=True, text=True)
        (OUT / (label + '.txt')).write_text(result.stdout + result.stderr)
        assert result.returncode != 0 and ('expected' in result.stderr.lower() or 'match' in result.stderr.lower()), 'NEGATIVE_VERIFICATION_NOT_PROVEN'
    manifest['release_ready'] = release_eligible(manifest['images'])
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2))


def security_gate():
    manifest = json.loads((OUT / 'manifest.json').read_text())
    assert all(e.get('signature_verified') for e in manifest['images'].values()), 'SIGNATURE_REQUIRED'
    assert release_eligible(manifest['images']), 'HIGH_CRITICAL_OR_UNKNOWN_VULNERABILITIES_BLOCK_RELEASE'


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    {'build': build, 'sign': sign, 'gate': security_gate}[sys.argv[1]]()
