"""Manual walkthrough may retain only a successful isolated environment."""
from pathlib import Path
import runpy

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/verify-p6-browser.py'


@pytest.mark.parametrize('keep', [False, True])
def test_retained_source_databases_survive_container_stop(keep):
    compose = yaml.safe_load((SCRIPT.parents[1] / 'compose.sources-test.yaml').read_text())
    before = yaml.safe_dump(compose)
    gate = runpy.run_path(str(SCRIPT))
    gate['configure_source_storage'](compose, keep)
    if not keep:
        assert yaml.safe_dump(compose) == before
        return
    for name, target in [('source-pg', '/var/lib/postgresql/data'), ('source-mysql', '/var/lib/mysql')]:
        service = compose['services'][name]
        assert target not in service.get('tmpfs', [])
        assert f'{name}-data:{target}' in service['volumes']
        assert compose['volumes'][f'{name}-data'] == {}
    gate['configure_source_storage'](compose, keep)
    assert len(compose['services']['source-pg']['volumes']) == 3


@pytest.fixture(autouse=True)
def script_imports(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))


@pytest.mark.parametrize('keep,status,clean', [(False, 'PASS', True), (True, 'PASS', False),
                                             (True, 'BLOCKED', True), (False, 'BLOCKED', True)])
def test_manual_retention_never_changes_ci_cleanup(keep, status, clean):
    gate = runpy.run_path(str(SCRIPT))
    calls = []
    gate['finish_environment'](calls.append, ['docker', 'compose', '-p', 'isolated'], keep, status)
    assert calls == ([['docker', 'compose', '-p', 'isolated', 'down', '-v', '--remove-orphans']] if clean else [])


def test_manual_directory_is_unique_and_ci_directory_is_removed(tmp_path):
    gate = runpy.run_path(str(SCRIPT))
    with gate['walkthrough_workspace'](tmp_path, 'sample-', False) as value:
        transient = Path(value)
        assert transient.is_dir()
    assert not transient.exists()
    with gate['walkthrough_workspace'](tmp_path, 'sample-', True) as value:
        retained = Path(value)
    assert retained.is_dir()
    with gate['walkthrough_workspace'](tmp_path, 'sample-', True) as value:
        assert Path(value) != retained
