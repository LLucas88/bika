"""CI data must be synthetic, exact and cover the original 90-day schema."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integration/windows-ecs-v4'))
import crm_parser  # noqa: E402


def test_synthetic_workbook_preserves_contract_and_scope():
    from crm_fixture import workbook
    records = crm_parser.parse(workbook(), '999991', 'Synthetic CI')
    assert len(records) == 90
    assert records[0]['day'] == '2026-07-15'
    assert records[-1]['day'] == '2026-10-12'
    assert all(json.loads(row['metrics'])['净G'] == 12.34 for row in records)
    assert all(set(json.loads(row['metrics'])) == set(crm_parser.HEADERS[3:]) for row in records)
