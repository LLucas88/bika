"""Release commands must fail closed without prerequisites or credible evidence."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='Host release gate: CI runs this mandatorily after npm ci; Python-only containers have no browser runtime')


@pytest.mark.parametrize('missing', ['BI_P5_EMAIL', 'BI_P5_PASSWORD'])
def test_browser_missing_credentials_is_failure(missing):
    env = {**os.environ, 'BI_P5_EMAIL': 'synthetic@example.invalid', 'BI_P5_PASSWORD': 'synthetic'}
    env.pop(missing)
    result = subprocess.run([shutil.which('node'), 'scripts/p5-browser.e2e.cjs'], cwd=ROOT,
                            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    assert result.returncode != 0
    assert 'PASS:' not in result.stdout
    assert 'Required browser acceptance credentials missing' in result.stderr


def test_ci_requires_isolated_authenticated_browser_gate():
    workflow = yaml.safe_load((ROOT / '.github/workflows/p0.yml').read_text())
    steps = workflow['jobs']['bootstrap']['steps']
    gate = [s for s in steps if 'scripts/verify-p6-browser.py' in s.get('run', '')]
    assert len(gate) == 1
    assert not gate[0].get('continue-on-error', False)
    assert 'if' not in gate[0]


def test_browser_missing_executable_is_failure():
    env = {**os.environ, 'BI_P5_EMAIL': 'synthetic@example.invalid', 'BI_P5_PASSWORD': 'synthetic',
           'PLAYWRIGHT_EXECUTABLE_PATH': str(ROOT / '.local/absent-browser-executable')}
    result = subprocess.run([shutil.which('node'), 'scripts/p5-browser.e2e.cjs'], cwd=ROOT,
                            env=env, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode != 0
    assert 'PASS:' not in result.stdout
    assert 'executable' in result.stderr.lower()


@pytest.mark.parametrize('current,previous,code', [('sha256:a', 'sha256:a', 0),
                                                ('sha256:a', 'sha256:b', 1)])
def test_rollback_rejects_same_artifact_or_failed_probe(current, previous, code):
    gate = runpy.run_path(str(ROOT / 'scripts/verify-p6-rollback.py'))
    with pytest.raises(RuntimeError):
        gate['validate_evidence'](current, previous, code, 'v3014', 'v3014')


def test_rollback_rejects_database_revision_change():
    gate = runpy.run_path(str(ROOT / 'scripts/verify-p6-rollback.py'))
    with pytest.raises(RuntimeError):
        gate['validate_evidence']('sha256:a', 'sha256:b', 0, 'v3014', 'v3013')


def test_rollback_accepts_distinct_successful_unchanged_schema_probe():
    gate = runpy.run_path(str(ROOT / 'scripts/verify-p6-rollback.py'))
    gate['validate_evidence']('sha256:a', 'sha256:b', 0, 'v3014', 'v3014')


def test_manual_rollback_workflow_requires_two_immutable_artifacts():
    workflow = yaml.safe_load((ROOT / '.github/workflows/rollback-compatibility.yml').read_text())
    trigger = workflow.get('on', workflow.get(True))['workflow_dispatch']['inputs']
    assert trigger['current_image']['required'] is True
    assert trigger['previous_image']['required'] is True
    assert trigger['web_image']['required'] is True
    gate = [s for s in workflow['jobs']['compatibility']['steps'] if 'verify-p6-rollback.py' in s.get('run', '')]
    assert len(gate) == 1 and 'if' not in gate[0] and not gate[0].get('continue-on-error')
    assert '@sha256:' in gate[0]['run']


def test_ci_releases_its_main_fixture_before_independent_browser_stack():
    steps = yaml.safe_load((ROOT / '.github/workflows/p0.yml').read_text())['jobs']['bootstrap']['steps']
    commands = [s.get('run', '') for s in steps]
    smoke = next(i for i, c in enumerate(commands) if 'node scripts/smoke-p1.cjs' in c)
    session = next(i for i, c in enumerate(commands) if 'python scripts/check-session-isolation.py' in c)
    cleanup = commands.index('docker compose down -v --remove-orphans')
    isolated = next(i for i, c in enumerate(commands) if 'scripts/verify-p6-browser.py' in c)
    assert smoke < cleanup < isolated and session < cleanup
