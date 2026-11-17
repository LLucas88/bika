from pathlib import Path
import runpy

import pytest


@pytest.mark.parametrize('cidr', ['127.0.0.0/8', '192.0.2.0/24', '::1/128'])
def test_platform_allowlist_rejects_non_rfc1918_ranges(cidr):
    guard = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-production-config.py'))
    errors = guard['validate_release_environment']({'BI_PLATFORM_ALLOWED_CIDRS': cidr})
    assert any('BI_PLATFORM_ALLOWED_CIDRS' in error for error in errors)
