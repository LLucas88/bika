"""Fail-closed aggregation of independent real-engine acceptance results."""
import csv
import io
import zipfile
from xml.etree import ElementTree

REQUIRED = ('published_write', 'source_update', 'checkpoint_advanced', 'idempotent',
            'export_download', 'xlsx_download', 'export_revoked', 'cross_tenant', 'browser_value', 'freshness')


def validate_data_evidence(evidence):
    if set(evidence) != {'pg', 'mysql'} or any(
        evidence[engine].get(key) is not True for engine in ('pg', 'mysql') for key in REQUIRED
    ):
        raise RuntimeError('INCOMPLETE_REAL_DATA_EVIDENCE')


def validate_export_payload(kind, data, total):
    expected = [['图表', '维度', '值'], ['Synthetic source sum', 'currency=CNY', total]]
    if kind == 'csv':
        rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
    elif kind == 'xlsx':
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo('xl/worksheets/sheet1.xml').file_size > 100000:
                raise ValueError('EXPORT_TOO_LARGE_FOR_SYNTHETIC_FIXTURE')
            xml = ElementTree.fromstring(archive.read('xl/worksheets/sheet1.xml'))
        ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
        rows = [[cell.find(f'{ns}is/{ns}t').text for cell in row] for row in xml.find(f'{ns}sheetData')]
    else:
        raise ValueError('UNKNOWN_EXPORT_FORMAT')
    if rows != expected:
        raise ValueError('EXPORT_VALUES_OR_ROW_SCOPE_DIFFER')
