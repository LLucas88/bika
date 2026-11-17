"""Release input validation never contacts services or echoes secrets."""
from pathlib import Path
import runpy

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def guard():
    return runpy.run_path(str(ROOT / 'scripts/check-production-config.py'))


def inputs():
    env = {}
    roles = {
        'API': 'api', 'PLATFORM': 'platform_admin', 'IDENTITY': 'identity',
        'CONNECTOR': 'connector_admin', 'SCHEDULER': 'scheduler',
        'SYNC_WORKER': 'sync_worker', 'EXPORT_WORKER': 'export_worker',
    }
    for key, role in roles.items():
        env[f'BI_{key}_DATABASE_URL'] = f'postgresql+psycopg://bi_{role}_login:synthetic-{role}@pg.example.invalid/bi?sslmode=verify-full&sslrootcert=system'
    env['BI_MIGRATION_DATABASE_URL'] = 'postgresql+psycopg://bi_migrator:synthetic-migration@pg.example.invalid/bi?sslmode=verify-full&sslrootcert=system'
    env['BI_MIGRATION_ADMIN_DSN'] = 'postgresql://managed_admin:synthetic-admin@pg.example.invalid/bi?sslmode=verify-full&sslrootcert=system'
    for key, user in [('REDIS', 'broker'), ('TENANT_SESSION_REDIS', 'tenant'), ('PLATFORM_SESSION_REDIS', 'platform')]:
        env[f'BI_{key}_URL'] = f'rediss://{user}:synthetic-{user}@redis.example.invalid:6379/0?ssl_cert_reqs=required&ssl_check_hostname=true'
    for plane in ('TENANT', 'PLATFORM'):
        env[f'BI_{plane}_OIDC_ISSUER'] = f'https://id.example.invalid/realms/{plane.lower()}'
        env[f'BI_{plane}_OIDC_INTERNAL_URL'] = env[f'BI_{plane}_OIDC_ISSUER']
        env[f'BI_{plane}_OIDC_CLIENT_ID'] = plane.lower()
        env[f'BI_{plane}_OIDC_CLIENT_SECRET'] = 'synthetic-' + plane
    return env


def test_complete_synthetic_shapes_are_only_configuration_validation():
    assert guard()['validate_dependency_environment'](inputs()) == []


def test_missing_dependencies_fail_closed_without_secret_output():
    errors = guard()['validate_dependency_environment']({})
    assert any('BI_API_DATABASE_URL' in item for item in errors)
    assert any('BI_PLATFORM_OIDC_ISSUER' in item for item in errors)


@pytest.mark.parametrize('key,value', [
    ('BI_API_DATABASE_URL', 'postgresql://postgres:PRIVATE_SECRET@host/db?sslmode=disable'),
    ('BI_API_DATABASE_URL', 'postgresql://bi_api_login:PRIVATE_SECRET@host/db?sslmode=verify-full&sslmode=disable'),
    ('BI_API_DATABASE_URL', 'postgresql://bi_api_login:PRIVATE_SECRET@host/db?sslmode=require'),
    ('BI_API_DATABASE_URL', 'postgresql://bi_sync_worker_login:PRIVATE_SECRET@host/db?sslmode=verify-full'),
    ('BI_REDIS_URL', 'redis://broker:PRIVATE_SECRET@host/0'),
    ('BI_REDIS_URL', 'rediss://broker:PRIVATE_SECRET@host/0?ssl_cert_reqs=none'),
    ('BI_PLATFORM_OIDC_ISSUER', 'http://id.example.invalid/realm'),
    ('BI_PLATFORM_OIDC_INTERNAL_URL', 'https://user:PRIVATE_SECRET@id.example.invalid/realm'),
    ('BI_PLATFORM_OIDC_CLIENT_SECRET', '<replace-me>'),
])
def test_insecure_inputs_rejected_and_values_not_echoed(key, value):
    env = inputs() | {key: value}
    errors = guard()['validate_dependency_environment'](env)
    assert errors and any(key in item for item in errors)
    assert 'PRIVATE_SECRET' not in str(errors)
    assert value not in errors


def test_session_and_oidc_identity_separation():
    env = inputs()
    env['BI_PLATFORM_SESSION_REDIS_URL'] = env['BI_TENANT_SESSION_REDIS_URL']
    env['BI_PLATFORM_OIDC_CLIENT_ID'] = env['BI_TENANT_OIDC_CLIENT_ID']
    errors = guard()['validate_dependency_environment'](env)
    assert any('session' in item for item in errors)
    assert any('client' in item for item in errors)


@pytest.mark.parametrize('address', ['192.0.2.10', '198.51.100.10', '192.0.2.26'])
def test_ecs_private_address_requires_rfc1918(address):
    errors = guard()['validate_release_environment']({
        'BI_PRIVATE_BIND_IP': address, 'BI_UPSTREAM_PRIVATE_ADDR': address})
    assert 'BI_PRIVATE_BIND_IP must be a private IPv4 address' in errors


def test_api_can_read_worker_exports_but_cannot_write_them():
    services = yaml.safe_load((ROOT / 'infra/compose/compose.production.yaml').read_text())['services']
    api = services['api']
    worker = services['export-worker']
    a = next(v for v in api.get('volumes', []) if isinstance(v, dict) and v.get('target') == '/var/lib/bi-exports')
    w = next(v for v in worker['volumes'] if isinstance(v, dict) and v.get('target') == '/var/lib/bi-exports')
    assert a['source'] == w['source'] and a['read_only'] is True and w['read_only'] is False
    assert a['bind']['create_host_path'] is False and w['bind']['create_host_path'] is False
