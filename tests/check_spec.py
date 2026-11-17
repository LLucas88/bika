#!/usr/bin/env python3
"""静态规格交叉验证：不代替 PostgreSQL、源库集成或生产部署测试。"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
CORE = (ROOT/'schema/001_core.sql').read_text('utf-8')
PLATFORM = (ROOT/'schema/004_platform_control.sql').read_text('utf-8')
RLS = (ROOT/'schema/002_rls_grants.sql').read_text('utf-8')
DOC = (ROOT/'docs/00-FINAL-ARCHITECTURE.md').read_text('utf-8')
README = (ROOT/'README.md').read_text('utf-8')

def find_tables(s):
    return re.findall(r'\bCREATE\s+TABLE\s+([\w.]+)\s*\(', s, re.IGNORECASE)
core_tables, platform_tables = find_tables(CORE), find_tables(PLATFORM)
all_tables = core_tables + platform_tables
assert len(core_tables) == 28, f'Core schema expected 28 tables, got {len(core_tables)}'
assert len(platform_tables) == 3, f'Platform overlay expected 3 tables, got {len(platform_tables)}'
assert len(all_tables) == len(set(all_tables)), 'Duplicate SQL table name'
assert len(all_tables) == 31, 'Expected total 31 reference tables'
for fk in re.findall(r'\bREFERENCES\s+([\w.]+)\s*\(',CORE+PLATFORM,re.IGNORECASE):
    assert fk in all_tables, f'Foreign key references untracked table: {fk}'

# 由 v2 核心 RLS 显式声明的 tenant-owned 表必须覆盖。
protected_block = RLS.split('FOREACH table_name IN ARRAY ARRAY[',1)[1].split('] LOOP',1)[0]
rls_tables = set(re.findall(r"'([a-z_]+)'",protected_block))
tenant_tables = {t.split('.')[1] for t in core_tables if t.startswith('bi.') and t not in ('bi.tenants','bi.user_accounts')}
assert tenant_tables == rls_tables, f'RLS tenant table mismatch: {tenant_tables ^ rls_tables}'
assert 'ALTER TABLE bi.tenants ENABLE ROW LEVEL SECURITY' in RLS
assert 'ALTER TABLE bi.tenants FORCE ROW LEVEL SECURITY' in RLS
assert 'CREATE POLICY tenant_scope_guard ON bi.tenants' in RLS
assert "'bi_api','bi_sync_worker','bi_export_worker','bi_connector_admin'" in RLS
assert 'NOBYPASSRLS' in PLATFORM and 'NOBYPASSRLS' in RLS
assert 'CREATE POLICY provisioner_tenants_scope' in PLATFORM
assert 'CREATE POLICY provisioner_scope' in PLATFORM
assert 'GRANT SELECT ON bi_platform.platform_admins TO bi_platform_admin' in PLATFORM
assert 'CREATE TABLE bi_platform.tenant_storage_placements' in PLATFORM

# README 中引述的文件路径都存在；路径仅限可查证的相对文件路径。
paths = set(re.findall(r'`((?:docs|schema|tests|codex|infra)/[\w.\-/]+\.(?:md|sql|py|yaml|template|example))`',README))
for fp in paths:
    assert (ROOT/fp).is_file(), f'Missing README reference: {fp}'
required = [
  'docs/00-FINAL-ARCHITECTURE.md','docs/09-ENGINEERING-CONTRACTS.md',
  'docs/10-METRIC-SEMANTICS.md','docs/11-SECURITY-RELEASE-GATES.md',
  'docs/12-DEPLOYMENT-OPS.md','docs/13-EXTENSION-DECISIONS.md',
  'docs/14-PRODUCT-SCREENS.md','AGENTS.md','VALIDATION.md',
  'infra/compose/compose.template.yaml','infra/caddy/Caddyfile.template',
  'infra/compose/.env.example',
]
for fp in required:
    assert (ROOT/fp).is_file(), f'Missing required file: {fp}'
for stage in range(8):
    prompts = list((ROOT/'codex/prompts').glob(f'{stage:02d}-*.md'))
    assert len(prompts)==1, f'One and only one prompt required for stage {stage}: {prompts}'
assert 'PostgreSQL' in DOC and 'ClickHouse' in DOC and 'tenant_id' in DOC
assert '商户上传' in DOC and 'OIDC' in DOC
assert 'POST /uploads' not in (ROOT/'docs/04-API-CONTRACT.md').read_text('utf-8')
# Validate specification files, not .git, virtualenv, caches or preserved legacy artifacts.
assert all((ROOT/fp).stat().st_size > 0 for fp in required)

try:
    import yaml
    parsed = yaml.safe_load((ROOT/'infra/compose/compose.template.yaml').read_text('utf-8'))
    expected = {'caddy','web','api','platform-api','scheduler','sync-worker','export-worker'}
    assert set(parsed['services']) == expected
    yaml_status='PARSED'
except ModuleNotFoundError:
    yaml_status='NOT_CHECKED(PyYAML not installed)'

print('PASS: 28 core tables + 3 platform tables (31 unique table declarations)')
print(f'PASS: {len(tenant_tables)} tenant-owned RLS table names match core DDL reference')
print(f'PASS: {len(paths)} README reference links and all 8 Codex prompts present')
print(f'Compose YAML syntax: {yaml_status}')
print('NOT VERIFIED BY THIS STATIC CHECK: PostgreSQL execution, RLS runtime, OIDC, sync or production. See execution report.')
