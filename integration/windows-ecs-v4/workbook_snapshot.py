"""Lossless positional workbook snapshots; no inferred business keys or aggregates."""
import io
import json
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from crm_parser import N, REL, Reject, parse, xml


def column(ref):
    match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]*)', ref)
    if not match:
        raise Reject('invalid_cell_reference')
    n = 0
    for ch in match[1]:
        n = n * 26 + ord(ch) - 64
    if n > 512 or int(match[2]) > 100001:
        raise Reject('workbook_dimensions_exceeded')
    return n, int(match[2])


def parse_workbook(blob, brand_id, brand_name):
    # The approved CRM anchor verifies owning brand; competitor names are only cell data.
    parse(blob, brand_id, brand_name)
    try:
        return _parse(blob)
    except Reject:
        raise
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, ET.ParseError, zipfile.BadZipFile):
        raise Reject('invalid_workbook_snapshot') from None


def _parse(blob):
    contract = json.loads(Path(__file__).with_name('workbook-contract.json').read_text(encoding='utf-8'))['sheets']
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        strings = []
        if 'xl/sharedStrings.xml' in z.namelist():
            strings = [''.join(t.text or '' for t in x.findall('.//m:t', N)) for x in xml(z, 'xl/sharedStrings.xml')]
        links = {r.attrib['Id']: r.attrib['Target'] for r in xml(z, 'xl/_rels/workbook.xml.rels')
                 if r.attrib.get('TargetMode') != 'External'}
        sheets = list(xml(z, 'xl/workbook.xml').find('m:sheets', N))
        names = [s.attrib['name'] for s in sheets]
        if len(names) != len(set(names)) or set(names) != set(contract) | {'采集总览'}:
            raise Reject('workbook_sheet_inventory_changed')
        output, total_cells = [], 0
        for sheet in sheets:
            name = sheet.attrib['name']
            target = links[sheet.attrib['{' + REL + '}id']]
            target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/' + target)
            if not target.startswith('xl/') or target not in z.namelist():
                raise Reject('unsafe_relationship')
            root = xml(z, target)
            rows, width = {}, 0
            for row in root.find('m:sheetData', N):
                number = int(row.attrib['r'])
                if number in rows or not 1 <= number <= 100001:
                    raise Reject('invalid_row_reference')
                cells = {}
                for cell in row:
                    col, rn = column(cell.attrib['r'])
                    if rn != number or col in cells:
                        raise Reject('duplicate_cell')
                    kind = cell.attrib.get('t', 'n')
                    v = cell.find('m:v', N)
                    value = None if v is None else v.text
                    if kind == 's':
                        value = strings[int(value)]
                    elif kind == 'inlineStr':
                        value = ''.join(t.text or '' for t in cell.findall('.//m:t', N))
                    elif kind not in ('n', 'b', 'e', 'str', 'd'):
                        raise Reject('unsupported_cell_type')
                    item = {'column': col, 'type': kind, 'value': value, 'style': cell.attrib.get('s', '0')}
                    formula = cell.find('m:f', N)
                    if formula is not None:
                        item['formula'] = formula.text or ''
                        item['formula_attributes'] = dict(formula.attrib)
                    cells[col] = item
                    width = max(width, col)
                    total_cells += 1
                    if total_cells > 2000000:
                        raise Reject('workbook_cells_exceeded')
                rows[number] = cells
            headers = [rows.get(1, {}).get(i, {}).get('value') for i in range(1, width + 1)]
            if name in contract and headers != contract[name]:
                raise Reject('workbook_headers_changed')
            records = [{'row_number': i, 'cells': [rows.get(i, {}).get(c, {'column': c, 'type': 'empty', 'value': None})
                        for c in range(1, width + 1)]} for i in range(2, max(rows, default=1) + 1)]
            output.append({'name': name, 'headers': headers, 'rows': records,
                           'metadata': name == '采集总览',
                           'merges': [x.attrib['ref'] for x in root.findall('m:mergeCells/m:mergeCell', N)]})
        return output
