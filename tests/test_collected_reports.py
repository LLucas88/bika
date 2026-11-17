"""Collected report projection/HTTP boundary. Real PostgreSQL acceptance is separate."""
import sys
from pathlib import Path
from uuid import UUID, uuid4
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for folder in ['integration/windows-ecs-v4', 'integration/cloud-reader', 'integration/report-lab']:
    sys.path.insert(0, str(ROOT / folder))

def source(name='经营-生意-月度生意', missing=False):
    return {'sheet_name': name, 'headers': {'names': ['品牌名', '统计月份', '日均净GMV', 'p1'],
            'display_names': ['品牌名', '统计月份', '日均净GMV', 'p1'],
            **({'collection_status': 'unavailable', 'reason_code': 'SOURCE_QUERY_FAILED'} if missing else {})},
            'row_count': 0 if missing else 1}

def rows():
    return [{'row_number': 2, 'cells': [{'v': '合成甲'}, {'v': '202611'}, {'v': '1234567890.123456789'}, {'v': None}]}]

def test_flat_source_header_preserves_every_row_precision_and_null():
    from collected_reports import adapt_document
    from analysis import catalog
    raw = source('T2-经营概览-品类环比TOP30')
    doc = adapt_document(raw, rows(), str(uuid4()), '2026-11-16T00:00:00Z')
    assert catalog(doc)['header_rows'] == 1
    assert len(doc['rows']) == 2
    assert doc['rows'][1]['cells'][2]['value'] == '1234567890.123456789'
    assert doc['rows'][1]['cells'][3]['value'] is None

def test_source_unavailable_and_verified_empty_are_different():
    from collected_reports import adapt_document
    missing = adapt_document(source(missing=True), [], 'batch', 'date')
    empty = source(); empty['row_count'] = 0; empty['headers']['source_empty'] = True
    empty = adapt_document(empty, [], 'batch', 'date')
    assert missing['status'] == 'source_failed' and missing['reason'] == 'SOURCE_QUERY_FAILED'
    assert empty['status'] == 'available' and empty['source_empty'] is True
    assert len(empty['rows']) == 1

def test_catalog_names_retain_source_order_and_reject_malformed_width():
    from collected_reports import adapt_document
    with pytest.raises(ValueError): adapt_document(source(), [{'row_number': 2, 'cells': [{'v': 'bad'}]}], 'batch', 'date')

def test_presentation_maps_verified_same_meaning_fields_without_recalculating():
    from collected_reports import adapt_document, present_collected
    doc = adapt_document(source(), rows(), 'batch', '2026-12-01T00:00:00Z')
    result = present_collected([doc], '合成甲', None)
    assert result['overview']['日均净GMV']['value'] == '1234567890.123456789'
    assert result['overview']['日均净GMV']['source'] == '经营-生意-月度生意'
    assert result['overview']['日均净GMV']['snapshot_id'] == 'batch'
    assert result['members'] == {} and result['comparison']['status'] == 'unavailable'

def test_missing_monthly_data_does_not_fall_back_to_an_excel_snapshot():
    from collected_reports import present_collected
    assert present_collected([], '合成甲', None)['overview'] == {}

def test_collected_timestamp_month_is_parsed_without_changing_detail_text():
    from collected_reports import adapt_document, present_collected
    from analysis import analyze
    raw = rows(); raw[0]['cells'][1]['v'] = '2026-11-01 00:00:00'
    doc = adapt_document(source(), raw, 'batch', '2026-12-01T00:00:00Z')
    assert doc['rows'][1]['cells'][1]['value'] == '2026-11-01 00:00:00'
    result = present_collected([doc], '合成甲', None)
    assert result['period'] == '202611'
    assert result['overview']['日均净GMV']['value'] == '1234567890.123456789'
    assert analyze(doc,1,2,date_from='2026-11-01',date_to='2026-11-01')['total']==1

def test_invalid_calendar_dates_are_never_inferred():
    from presentation import period_of
    assert period_of({'统计月份':'2026-02-30 00:00:00'}) is None
    assert period_of({'统计月份':'202613'}) is None

def test_http_requires_identity_and_rejects_unknown_or_duplicate_filters(monkeypatch):
    import collected_reports as m
    from core.authz.identity import authenticated_identity
    calls = []
    tenant, brand, batch = uuid4(), uuid4(), uuid4()
    # Only supply configuration, never replace the anonymous identity check.
    from core.config import settings
    monkeypatch.setattr(settings(), 'oidc_issuer', 'https://identity.example.invalid/realms/test')
    monkeypatch.setattr(settings(), 'oidc_client_id', 'test-client')
    with TestClient(m.app) as client:
        assert client.get('/api/v1/reports/collected/brands').status_code == 401
        m.app.dependency_overrides[authenticated_identity] = lambda: object()
        monkeypatch.setattr(m.reader, 'bound', lambda *args: 'approved-source')
        monkeypatch.setattr(m, 'read_document', lambda *args: calls.append(args) or m.adapt_document(source(), rows(), str(batch), 'date'))
        root = f'/api/v1/reports/collected/{tenant}/{brand}/{batch}/sheets/1'
        assert client.get(root + '?sql=SELECT%201').status_code == 422
        assert client.get(root + '?limit=1&limit=2').status_code == 422
        assert client.get(root + '?limit=501').status_code == 422
        assert client.get(root + '?offset=-1').status_code == 422
        presentation_root=f'/api/v1/reports/collected/{tenant}/{brand}/{batch}/presentation'
        for invalid in ('202613','202600','2026-1','1 OR 1'):
            assert client.get(presentation_root,params={'period':invalid}).status_code==422
        assert calls == []
        assert client.get(root + '?offset=0&limit=1').status_code == 200
        assert calls[0][0:3] == (tenant, 'approved-source', batch)
        assert client.get(root + '/analysis?dimension=0&metric=99').status_code == 422
        m.app.dependency_overrides.clear()
