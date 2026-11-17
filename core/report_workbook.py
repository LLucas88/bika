"""Operator-imported report snapshots. Preserve grain and decimal text; never infer orders."""
import io
import posixpath
import re
import zipfile
from decimal import Decimal
from xml.etree import ElementTree as ET

NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def source_status(headers, rows):
    if any(marker in str(v) for v in headers for marker in ('采集失败', '导出失败', '查询失败')):
        return 'source_failed'
    return 'empty' if rows < 2 else 'available'


def parse(blob):
    if len(blob) > 50 * 1024 * 1024:
        raise ValueError('FILE_TOO_LARGE')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or len(names) > 20000 or sum(i.file_size for i in z.infolist()) > 250*1024*1024:
            raise ValueError('ARCHIVE_LIMIT')

        def xml(path):
            data = z.read(path)
            if len(data) > 40*1024*1024 or b'<!DOCTYPE' in data or b'<!ENTITY' in data:
                raise ValueError('UNSAFE_XML')
            return ET.fromstring(data)

        strings = [''.join(t.text or '' for t in x.findall('.//m:t', NS))
                   for x in xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in names else []
        links = {r.attrib['Id']: r.attrib['Target'] for r in xml('xl/_rels/workbook.xml.rels')
                 if r.attrib.get('TargetMode') != 'External'}
        output, seen, total = [], set(), 0
        for sheet in xml('xl/workbook.xml').find('m:sheets', NS):
            name = sheet.attrib['name']
            if name in seen:
                raise ValueError('DUPLICATE_SHEET')
            seen.add(name)
            target = links[sheet.attrib['{'+REL+'}id']]
            target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
            if not target.startswith('xl/'):
                raise ValueError('UNSAFE_RELATIONSHIP')
            root = xml(target)
            rows, width = {}, 0
            for row in root.findall('m:sheetData/m:row', NS):
                rn = int(row.attrib['r'])
                if rn in rows or not 1 <= rn <= 100000:
                    raise ValueError('ROW_LIMIT')
                cells = {}
                for c in row:
                    match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]*)', c.attrib['r'])
                    if not match or int(match[2]) != rn:
                        raise ValueError('CELL_REFERENCE')
                    col = 0
                    for ch in match[1]:
                        col = col*26+ord(ch)-64
                    if col > 512 or col in cells:
                        raise ValueError('COLUMN_LIMIT')
                    kind = c.attrib.get('t', 'n')
                    v = c.find('m:v', NS)
                    value = v.text if v is not None else None
                    if kind == 's':
                        value = strings[int(value)]
                    elif kind == 'inlineStr':
                        value = ''.join(t.text or '' for t in c.findall('.//m:t', NS))
                    elif kind not in {'n', 'b', 'e', 'str', 'd'}:
                        raise ValueError('CELL_TYPE')
                    if kind == 'n' and value is not None and not Decimal(value).is_finite():
                        raise ValueError('NONFINITE_NUMBER')
                    formula = c.find('m:f', NS)
                    cells[col] = {'value': value, 'type': kind, 'style': c.attrib.get('s', '0'),
                                  'formula': formula.text if formula is not None else None}
                    width = max(width, col)
                    total += 1
                    if total > 2000000:
                        raise ValueError('CELL_LIMIT')
                rows[rn] = cells
            records = [{'row_number': rn, 'cells': [rows.get(rn, {}).get(c, {'value': None, 'type': 'empty', 'style': '0', 'formula': None})
                        for c in range(1, width+1)]} for rn in range(1, max(rows, default=0)+1)]
            headers = [c['value'] for c in records[0]['cells']] if records else []
            output.append({'name': name, 'headers': headers, 'rows': records,
                           'status': source_status(headers, len(records)),
                           'merges': [m.attrib['ref'] for m in root.findall('m:mergeCells/m:mergeCell', NS)]})
        return output


def contract(sheet, number):
    """Columns retain positional identity, including repeated/multilevel headers."""
    return {'relation': f'report_source.sheet_{number:03}', 'sheet_name': sheet['name'],
            'grain': 'source_snapshot_row', 'primary_key': ['snapshot_id', 'row_number'],
            'sync_mode': 'complete_immutable_snapshot', 'automatic_aggregation': False,
            'missing_value': None, 'columns': [
                {'name': f'c{i:03}', 'label': label, 'storage_type': 'text',
                 'source_cell_types': sorted({r['cells'][i-1]['type'] for r in sheet['rows']})}
                for i, label in enumerate(sheet['headers'], 1)]}
